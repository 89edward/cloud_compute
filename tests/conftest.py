"""Test fixtures: in-memory stand-ins for DynamoDB, S3, Secrets Manager and the model.

The fakes implement only the calls the handlers make, including the conditional
writes, so idempotency, version recovery and the daily limit are exercised for
real rather than mocked away.
"""

from __future__ import annotations

import base64
import io
import json
import os
import re
import sys
import time
import uuid
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
LAYER = ROOT / "src" / "layers" / "common"
if str(LAYER) not in sys.path:
    sys.path.insert(0, str(LAYER))


def load_handler(module_name: str, relative_path: str):
    """Load a handler by path.

    Both functions have a file called `app.py`, exactly as they do in their own
    Lambda packages, so they are loaded under distinct module names instead of
    being put on `sys.path`.
    """
    import importlib.util

    spec = importlib.util.spec_from_file_location(module_name, ROOT / relative_path)
    module = importlib.util.module_from_spec(spec)
    assert spec is not None and spec.loader is not None
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module

ENV = {
    "DATA_BUCKET": "test-data-bucket",
    "TABLE_NAME": "test-table",
    "SECRET_ARN": "arn:aws:secretsmanager:ap-northeast-2:123456789012:secret:test-abc123",
    "SECRET_JSON_KEY": "ANTHROPIC_API_KEY",
    "MODEL_ID": "claude-haiku-5-5",
    "PROMPT_VERSION": "p1",
    "RETENTION_DAYS": "30",
    "DOWNLOAD_URL_TTL": "900",
    "DAILY_GENERATION_LIMIT": "200",
    "MAX_INPUT_TOKENS": "6000",
    "MAX_OUTPUT_TOKENS": "2000",
    "SAVE_RESERVE_MS": "8000",
    "STUCK_AFTER_SECONDS": "120",
    "ALLOWED_ORIGINS": "https://example.cloudfront.net",
    "METRIC_NAMESPACE": "test",
    "AWS_DEFAULT_REGION": "ap-northeast-2",
    "AWS_ACCESS_KEY_ID": "testing",
    "AWS_SECRET_ACCESS_KEY": "testing",
    "AWS_SESSION_TOKEN": "testing",
    "FORCE_MODEL_ERROR": "",
    "BUILD_QUEUE_URL": "https://sqs.test/queue/build",
}


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key, value in ENV.items():
        monkeypatch.setenv(key, value)


@pytest.fixture(autouse=True)
def _no_real_sleep(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """재시도 전 대기를 시험에서는 재지 않는다. 기다린 시간만 기록한다."""
    from agentfolder import ai

    waited: list[float] = []
    monkeypatch.setattr(ai.ModelClient, "_sleep", staticmethod(waited.append))
    return waited


# --------------------------------------------------------------- DynamoDB fake


class ConditionalCheckFailed(Exception):
    """Raised as botocore would, so the handler's except branches are real."""


class FakeTable:
    """Enough of boto3's Table resource for this service's access patterns."""

    def __init__(self) -> None:
        self.items: dict[tuple[str, str], dict[str, Any]] = {}
        self.calls: list[str] = []

    # -- helpers

    @staticmethod
    def _key(key: dict[str, Any]) -> tuple[str, str]:
        return (key["pk"], key["sk"])

    def _check(self, expression: str, item: dict[str, Any] | None, values: dict[str, Any], names: dict[str, str]) -> bool:
        """Evaluate the small set of condition expressions this code uses."""
        if not expression:
            return True
        resolved = expression
        for alias, real in (names or {}).items():
            resolved = resolved.replace(alias, real)

        def attr(name: str) -> Any:
            return (item or {}).get(name)

        if resolved == "attribute_not_exists(pk)":
            return item is None
        if resolved == "attribute_exists(pk)":
            return item is not None
        if resolved == "attribute_not_exists(pk) OR status <> :completed":
            return item is None or attr("status") != values[":completed"]
        if resolved == "attribute_exists(pk) AND status = :processing":
            return item is not None and attr("status") == values[":processing"]
        if resolved == "attribute_not_exists(count) OR count < :limit":
            return item is None or int(item.get("count", 0)) < int(values[":limit"])
        raise AssertionError(f"unhandled condition expression: {resolved}")

    # -- API surface

    def put_item(self, *, Item: dict[str, Any], ConditionExpression: str = "", **kwargs: Any) -> dict[str, Any]:
        self.calls.append("put_item")
        key = self._key(Item)
        existing = self.items.get(key)
        if not self._check(
            ConditionExpression,
            existing,
            kwargs.get("ExpressionAttributeValues", {}),
            kwargs.get("ExpressionAttributeNames", {}),
        ):
            raise self._conditional()
        self.items[key] = json.loads(json.dumps(Item, default=str))
        return {}

    def get_item(self, *, Key: dict[str, Any], **_: Any) -> dict[str, Any]:
        self.calls.append("get_item")
        item = self.items.get(self._key(Key))
        return {"Item": json.loads(json.dumps(item))} if item else {}

    def update_item(
        self,
        *,
        Key: dict[str, Any],
        UpdateExpression: str,
        ConditionExpression: str = "",
        ExpressionAttributeValues: dict[str, Any] | None = None,
        ExpressionAttributeNames: dict[str, str] | None = None,
        ReturnValues: str = "NONE",
    ) -> dict[str, Any]:
        self.calls.append("update_item")
        values = ExpressionAttributeValues or {}
        names = ExpressionAttributeNames or {}
        key = self._key(Key)
        item = self.items.get(key)
        if not self._check(ConditionExpression, item, values, names):
            raise self._conditional()
        if item is None:
            item = {"pk": key[0], "sk": key[1]}

        updated: dict[str, Any] = {}
        body = UpdateExpression[len("SET ") :] if UpdateExpression.startswith("SET ") else UpdateExpression
        for assignment in _split_assignments(body):
            target, _, raw = assignment.partition("=")
            target = names.get(target.strip(), target.strip())
            raw = raw.strip()
            match = re.match(r"if_not_exists\((?P<name>[^,]+),\s*(?P<default>:[\w]+)\)\s*\+\s*(?P<add>:[\w]+)$", raw)
            if match:
                name = names.get(match.group("name").strip(), match.group("name").strip())
                current = item.get(name, values[match.group("default")])
                new_value = int(current) + int(values[match.group("add")])
            elif raw.startswith(":"):
                new_value = values[raw]
            else:
                raise AssertionError(f"unhandled update fragment: {raw}")
            item[target] = new_value
            updated[target] = new_value

        self.items[key] = json.loads(json.dumps(item, default=str))
        if ReturnValues == "UPDATED_NEW":
            return {"Attributes": updated}
        if ReturnValues == "ALL_NEW":
            return {"Attributes": json.loads(json.dumps(self.items[key]))}
        return {}

    def query(self, *, KeyConditionExpression: Any, ScanIndexForward: bool = True, **_: Any) -> dict[str, Any]:
        self.calls.append("query")
        pk, prefix = _read_key_condition(KeyConditionExpression)
        items = [
            json.loads(json.dumps(item))
            for (item_pk, item_sk), item in self.items.items()
            if item_pk == pk and item_sk.startswith(prefix)
        ]
        items.sort(key=lambda i: i["sk"], reverse=not ScanIndexForward)
        return {"Items": items}

    @staticmethod
    def _conditional() -> Exception:
        from botocore.exceptions import ClientError

        return ClientError(
            {"Error": {"Code": "ConditionalCheckFailedException", "Message": "condition failed"}},
            "PutItem",
        )


def _split_assignments(body: str) -> list[str]:
    """Split a SET body on commas that are not inside parentheses."""
    parts: list[str] = []
    depth = 0
    current = ""
    for char in body:
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        if char == "," and depth == 0:
            parts.append(current)
            current = ""
        else:
            current += char
    if current.strip():
        parts.append(current)
    return [p for p in (part.strip() for part in parts) if p]


def _read_key_condition(condition: Any) -> tuple[str, str]:
    """Pull (pk value, sk prefix) out of a boto3 Key() condition object."""
    text = str(condition)
    pk = re.search(r"Key\('pk'\)[^']*'([^']+)'", text)
    sk = re.search(r"Key\('sk'\)[^']*'([^']+)'", text)
    if pk is None:
        # boto3's repr differs across versions; fall back to the values list.
        values = getattr(condition, "_values", ())
        flat: list[str] = []
        for value in values:
            flat.extend(getattr(value, "_values", (value,)))
        strings = [v for v in flat if isinstance(v, str)]
        return strings[0], strings[1] if len(strings) > 1 else ""
    return pk.group(1), sk.group(1) if sk else ""


# -------------------------------------------------------------------- S3 fake


class FakeNoSuchKey(Exception):
    """boto3 의 NoSuchKey 를 흉내 낸다. 이름으로 구분하기 때문에 이름이 중요하다."""


class FakeS3:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.put_failures: set[str] = set()
        self.signatures = 0
        self.posts = 0

    def put_object(self, *, Bucket: str, Key: str, Body: bytes, **_: Any) -> dict[str, Any]:
        if any(Key.endswith(suffix) for suffix in self.put_failures):
            raise RuntimeError("simulated S3 failure")
        self.objects[Key] = Body if isinstance(Body, bytes) else str(Body).encode("utf-8")
        return {}

    def get_object(self, *, Bucket: str, Key: str, **_: Any) -> dict[str, Any]:
        if Key not in self.objects:
            raise FakeNoSuchKey(f"missing object: {Key}")
        return {"Body": io.BytesIO(self.objects[Key])}

    def generate_presigned_post(
        self, *, Bucket: str, Key: str, Fields: dict[str, Any], Conditions: list[Any], ExpiresIn: int
    ) -> dict[str, Any]:
        """X-5 업로드 주소. 조건을 그대로 돌려줘서 테스트가 확인할 수 있게 한다."""
        self.posts += 1
        return {
            "url": f"https://{Bucket}.s3.amazonaws.com/",
            "fields": {**Fields, "policy": f"fake{self.posts}", "x-amz-signature": "fake"},
            "conditions": Conditions,
            "expiresIn": ExpiresIn,
        }

    def generate_presigned_url(self, operation: str, *, Params: dict[str, Any], ExpiresIn: int) -> str:
        self.signatures += 1
        key = Params["Key"]
        disposition = Params.get("ResponseContentDisposition", "")
        # a real signature differs per call; the fake mimics that so a test can
        # tell a fresh link from a reused one
        return (
            f"https://{Params['Bucket']}.s3.amazonaws.com/{key}"
            f"?X-Amz-Expires={ExpiresIn}&X-Amz-Signature=fake{self.signatures}"
            f"&response-content-disposition={disposition}"
        )


class FakeQueue:
    """제작 대기열. 보낸 메시지를 모아 두고, 시험이 꺼내 제작 핸들러에 넘긴다."""

    def __init__(self) -> None:
        self.messages: list[dict[str, Any]] = []
        self.fail = False

    def send_message(self, *, QueueUrl: str, MessageBody: str) -> dict[str, Any]:
        if self.fail:
            raise RuntimeError("simulated SQS failure")
        self.messages.append(json.loads(MessageBody))
        return {"MessageId": f"m{len(self.messages)}"}

    def pop_all(self) -> list[dict[str, Any]]:
        out, self.messages = self.messages, []
        return out


class FakeSecrets:
    def __init__(self, value: str | None = None) -> None:
        self.value = value if value is not None else json.dumps({"ANTHROPIC_API_KEY": "sk-test-not-a-real-key"})
        self.calls = 0

    def get_secret_value(self, *, SecretId: str) -> dict[str, Any]:
        self.calls += 1
        return {"SecretString": self.value}


# ----------------------------------------------------------------- model fake

GOOD_OUTPUT = {
    "summary": "클라우드컴퓨팅 기말 대비 2주 학습 폴더입니다.",
    "mission": "1~12주차 범위를 7일에 나눠 복습하고 약점 주제를 두 번 더 본다.",
    "workflow": [
        "범위를 7일로 나누고 하루 분량을 적는다.",
        "하루마다 핵심 요약 후 예상 문제를 푼다.",
        "틀린 문제만 모아 다음 날 먼저 복습한다.",
    ],
    "qualityChecks": ["하루 분량이 2시간 안에 끝나는지 확인한다.", "오답이 정리되었는지 확인한다."],
    "guardrails": ["출제 범위를 추측해 단정하지 않는다.", "강의자료에 없는 내용을 사실로 쓰지 않는다."],
    "outputSpec": "일자별 표 형태의 학습 계획으로 작성한다.",
    "firstPrompt": "GUIDE.md 와 SESSION.md 를 읽고 오늘 할 분량부터 시작해 줘.",
}


class FakeBlock:
    def __init__(self, text: str) -> None:
        self.text = text


class FakeUsage:
    def __init__(self) -> None:
        self.input_tokens = 1200
        self.output_tokens = 480


class FakeResponse:
    def __init__(self, text: str, stop_reason: str = "end_turn") -> None:
        self.content = [FakeBlock(text)]
        self.usage = FakeUsage()
        self.stop_reason = stop_reason


class FakeMessages:
    def __init__(self, owner: "FakeAnthropic") -> None:
        self._owner = owner

    def create(self, **kwargs: Any) -> FakeResponse:
        self._owner.calls.append(kwargs)
        behaviour = self._owner.behaviours.pop(0) if self._owner.behaviours else "ok"
        if behaviour == "ok":
            return FakeResponse(json.dumps(GOOD_OUTPUT, ensure_ascii=False))
        if behaviour == "bad_json":
            return FakeResponse("여기 있습니다: {not json")
        if behaviour == "missing_field":
            partial = dict(GOOD_OUTPUT)
            partial.pop("firstPrompt")
            return FakeResponse(json.dumps(partial, ensure_ascii=False))
        if behaviour == "truncated":
            return FakeResponse(json.dumps(GOOD_OUTPUT, ensure_ascii=False)[:80], stop_reason="max_tokens")
        if behaviour == "timeout":
            import anthropic
            import httpx

            raise anthropic.APITimeoutError(request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))
        if behaviour == "overloaded":
            import anthropic
            import httpx

            raise anthropic.APIStatusError(
                "overloaded",
                response=httpx.Response(529, request=httpx.Request("POST", "https://api.anthropic.com/v1/messages")),
                body=None,
            )
        if behaviour == "auth":
            import anthropic
            import httpx

            raise anthropic.APIStatusError(
                "forbidden",
                response=httpx.Response(403, request=httpx.Request("POST", "https://api.anthropic.com/v1/messages")),
                body=None,
            )
        raise AssertionError(f"unknown behaviour {behaviour}")


class FakeAnthropic:
    """Scripted client: `behaviours` is consumed one entry per call."""

    def __init__(self, behaviours: list[str] | None = None) -> None:
        self.behaviours = list(behaviours or [])
        self.calls: list[dict[str, Any]] = []
        self.messages = FakeMessages(self)

    @property
    def call_count(self) -> int:
        return len(self.calls)


# -------------------------------------------------------------- app fixtures


@pytest.fixture
def table() -> FakeTable:
    return FakeTable()


@pytest.fixture
def s3() -> FakeS3:
    return FakeS3()


@pytest.fixture
def secrets() -> FakeSecrets:
    return FakeSecrets()


class FakeContext:
    def __init__(self, remaining_ms: int = 40000) -> None:
        self._remaining = remaining_ms
        self.function_name = "test-generate-folder"

    def get_remaining_time_in_millis(self) -> int:
        return self._remaining


@pytest.fixture
def context() -> FakeContext:
    return FakeContext()


@pytest.fixture
def agentfolder(_env: None):
    """패키지와 하위 모듈을 모두 붙여 돌려준다 (agentfolder.ai 처럼 쓰기 위해)."""
    import agentfolder
    from agentfolder import (  # noqa: F401
        ai,
        config,
        errors,
        http,
        objects,
        obs,
        packaging,
        extract,
        presets,
        prompts,
        references,
        store,
        templates,
        tokens,
        validation,
    )

    return agentfolder


@pytest.fixture
def app(_env: None, table: FakeTable, s3: FakeS3, queue: FakeQueue):
    """GenerateFolder handler wired to the fakes.

    접수만 하므로 AI 클라이언트가 없다. 제작은 build_app 이 맡는다.
    """
    generate_app = load_handler("generate_folder_app", "src/generate_folder/app.py")

    from agentfolder import ai, config, objects, store
    from agentfolder import queue as queue_module

    cfg = config.load()
    deps = generate_app._Deps()
    deps.cfg = cfg
    deps._store = store.RequestStore(cfg, table=table)
    deps._objects = objects.ObjectStore(cfg, client=s3)
    deps._queue = queue_module.BuildQueue(cfg, client=queue)
    generate_app._DEPS = deps
    generate_app.queue = queue  # test handle

    # 같은 가짜들에 묶인 제작 핸들러를 함께 달아 둔다. 시험은 접수 뒤 이것을 돌려
    # "제출하면 폴더가 나온다" 를 예전처럼 한 줄로 확인한다.
    import agentfolder.ai as ai_module

    ai_module._API_KEY_CACHE.clear()
    build_module = load_handler("build_folder_app", "src/build_folder/app.py")
    anthropic_client = FakeAnthropic(["ok"])
    build_deps = build_module._Deps()
    build_deps.cfg = cfg
    build_deps._store = deps._store
    build_deps._objects = deps._objects
    build_deps._model = ai.ModelClient(
        cfg,
        secrets_client=FakeSecrets(),
        client_factory=lambda key, c, timeout: anthropic_client,
    )
    build_module._DEPS = build_deps
    generate_app.build_app = build_module
    generate_app.anthropic_client = anthropic_client  # test handle
    return generate_app


@pytest.fixture
def queue() -> FakeQueue:
    return FakeQueue()


@pytest.fixture
def build_app(_env: None, table: FakeTable, s3: FakeS3, secrets: FakeSecrets):
    """BuildFolder handler wired to the same fakes."""
    import agentfolder.ai as ai_module

    module = load_handler("build_folder_app", "src/build_folder/app.py")
    ai_module._API_KEY_CACHE.clear()

    from agentfolder import ai, config, objects, store

    cfg = config.load()
    anthropic_client = FakeAnthropic(["ok"])

    deps = module._Deps()
    deps.cfg = cfg
    deps._store = store.RequestStore(cfg, table=table)
    deps._objects = objects.ObjectStore(cfg, client=s3)
    deps._model = ai.ModelClient(
        cfg,
        secrets_client=secrets,
        client_factory=lambda key, c, timeout: anthropic_client,
    )
    module._DEPS = deps
    module.anthropic_client = anthropic_client  # test handle
    return module


def settle(app, context, body: dict[str, Any]) -> dict[str, Any]:
    """접수(202) 응답을 받아 제작까지 돌리고, 끝난 버전의 내용을 채워 돌려준다.

    예전 동기 구조에서 한 번에 오던 값(status · mode · preview · download)을 같은
    자리에 넣어 주므로, 시험은 흐름이 바뀐 것과 상관없이 결과를 확인할 수 있다.
    """
    drain(app.build_app, app.queue, context)
    request_id = body.get("requestId")
    version = int(body.get("version") or 0)
    if not request_id or version < 1:
        return body
    item = app._DEPS.store.get_version(request_id, version)
    merged = dict(body)
    merged.update(
        {
            "status": item.get("status"),
            "mode": item.get("mode"),
            "isFallback": bool(item.get("isFallback")),
            "preview": item.get("preview"),
            "expiresAt": int(item.get("expiresAt", 0)),
        }
    )
    if item.get("status") == "COMPLETED":
        merged["download"] = app._DEPS.objects.presign_zip(
            request_id, version, item.get("zipKey", "")
        )
    return merged


def sqs_event(messages: list[dict[str, Any]], *, receive_count: int = 1) -> dict[str, Any]:
    """대기열이 람다에 넘기는 모양."""
    return {
        "Records": [
            {
                "messageId": f"m{i}",
                "body": json.dumps(message, ensure_ascii=False),
                "attributes": {"ApproximateReceiveCount": str(receive_count)},
            }
            for i, message in enumerate(messages)
        ]
    }


def drain(build_app, queue: FakeQueue, context: Any, *, receive_count: int = 1) -> list[Exception]:
    """대기열에 쌓인 것을 제작 핸들러로 처리한다.

    제작이 예외를 올리면 SQS 는 메시지를 지우지 않고 나중에 다시 준다. 여기서도
    예외를 삼키고 돌려주기만 한다. 시험이 그 사실을 확인할 수 있다.
    """
    messages = queue.pop_all()
    raised: list[Exception] = []
    for message in messages:
        try:
            build_app.lambda_handler(sqs_event([message], receive_count=receive_count), context)
        except Exception as exc:  # noqa: BLE001
            raised.append(exc)
    return raised


@pytest.fixture
def get_app(_env: None, table: FakeTable, s3: FakeS3):
    """GetFolder handler wired to the same fake table and bucket."""
    module = load_handler("get_folder_app", "src/get_folder/app.py")

    from agentfolder import config, objects, store

    cfg = config.load()
    deps = module._Deps()
    deps.cfg = cfg
    deps._store = store.RequestStore(cfg, table=table)
    deps._objects = objects.ObjectStore(cfg, client=s3)
    module._DEPS = deps
    return module


# ------------------------------------------------------------------ payloads


def survey_payload(**overrides: Any) -> dict[str, Any]:
    survey = {
        "purpose": "exam_prep",
        "task": "다음 주 금요일 클라우드컴퓨팅 기말고사를 준비한다. 범위는 1~12주차 강의자료이고 하루 2시간 쓸 수 있다.",
        "level": "beginner",
        "outputFormat": "study_plan",
        "tone": {"language": "ko", "style": "concise"},
        "constraints": "강의자료에 없는 내용은 추측하지 않는다.",
        "references": [],
        "tools": ["claude-code", "codex"],
    }
    survey.update(overrides)
    return survey


def reference(
    name: str = "요약.md",
    text: str = "1주차: 클라우드 개요\n2주차: IAM",
    *,
    data: bytes | None = None,
    upload_id: str | None = None,
    s3: "FakeS3 | None" = None,
    size: int | None = None,
) -> dict[str, Any]:
    """설문에 실어 보낼 참고 자료 한 항목 (X-5).

    설문에는 업로드ID 와 이름만 들어간다. `s3` 를 주면 그 가짜 S3 의
    `uploads/<업로드ID>/<안전한 이름>` 에 내용을 미리 넣어 둔다. 제작 단계가
    실제로 읽는 자리다.
    """
    from agentfolder import tokens as _tokens

    body = data if data is not None else text.encode("utf-8")
    upload_id = upload_id or uuid.uuid4().hex
    if s3 is not None:
        s3.objects[f"uploads/{upload_id}/{_tokens.safe_filename(name)}"] = body
    return {"name": name, "uploadId": upload_id, "bytes": size if size is not None else len(body)}


@pytest.fixture
def object_store(_env: None, s3: FakeS3):
    """가짜 S3 를 쓰는 ObjectStore. X-5 참고 자료를 읽고 쓰는 테스트용."""
    from agentfolder import config, objects

    return objects.ObjectStore(config.load(), client=s3)


def filled(agentfolder, object_store, survey: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
    """설문에 참고 자료 내용을 채워 넣은 사본. 제작 단계가 보는 모습이다."""
    return agentfolder.references.with_contents(object_store, survey, **kwargs)


def uploads_event(files: list[dict[str, Any]]) -> dict[str, Any]:
    """POST /uploads 요청 하나."""
    return {
        "version": "2.0",
        "routeKey": "POST /uploads",
        "headers": {"content-type": "application/json", "origin": "https://example.cloudfront.net"},
        "requestContext": {"routeKey": "POST /uploads", "http": {"method": "POST", "path": "/uploads"}},
        "body": json.dumps({"files": files}, ensure_ascii=False),
        "isBase64Encoded": False,
    }


def create_event(survey: dict[str, Any] | None = None, *, idempotency_key: str | None = None) -> dict[str, Any]:
    return {
        "version": "2.0",
        "routeKey": "POST /folders",
        "headers": {"content-type": "application/json", "origin": "https://example.cloudfront.net"},
        "requestContext": {"routeKey": "POST /folders", "http": {"method": "POST", "path": "/folders"}},
        "body": json.dumps(
            {
                "idempotencyKey": idempotency_key or uuid.uuid4().hex,
                "survey": survey if survey is not None else survey_payload(),
            },
            ensure_ascii=False,
        ),
        "isBase64Encoded": False,
    }


def regenerate_event(
    request_id: str,
    token: str,
    survey: dict[str, Any] | None = None,
    *,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    return {
        "version": "2.0",
        "routeKey": "POST /folders/{requestId}/regenerate",
        "headers": {
            "content-type": "application/json",
            "authorization": f"Bearer {token}",
            "origin": "https://example.cloudfront.net",
        },
        "pathParameters": {"requestId": request_id},
        "requestContext": {
            "routeKey": "POST /folders/{requestId}/regenerate",
            "http": {"method": "POST", "path": f"/folders/{request_id}/regenerate"},
        },
        "body": json.dumps(
            {
                "idempotencyKey": idempotency_key or uuid.uuid4().hex,
                "survey": survey if survey is not None else survey_payload(task="재생성한 설문입니다. " + "조건을 더 구체적으로 적었습니다." * 2),
            },
            ensure_ascii=False,
        ),
        "isBase64Encoded": False,
    }


def get_event(request_id: str, token: str | None, *, version: int | None = None) -> dict[str, Any]:
    headers = {"origin": "https://example.cloudfront.net"}
    if token is not None:
        headers["authorization"] = f"Bearer {token}"
    event: dict[str, Any] = {
        "version": "2.0",
        "routeKey": "GET /folders/{requestId}",
        "headers": headers,
        "pathParameters": {"requestId": request_id},
        "requestContext": {
            "routeKey": "GET /folders/{requestId}",
            "http": {"method": "GET", "path": f"/folders/{request_id}"},
        },
    }
    if version is not None:
        event["queryStringParameters"] = {"version": str(version)}
    return event


def body_of(response: dict[str, Any]) -> dict[str, Any]:
    return json.loads(response["body"])


def freeze_version_started(table: FakeTable, request_id: str, version: int, seconds_ago: int) -> None:
    """Make a PROCESSING row look old enough to count as stuck."""
    key = (f"REQ#{request_id}", f"V#{version:05d}")
    table.items[key]["startedAt"] = int(time.time()) - seconds_ago
    table.items[key]["createdAt"] = int(time.time()) - seconds_ago


__all__ = [
    "FakeTable",
    "FakeS3",
    "FakeSecrets",
    "FakeAnthropic",
    "FakeContext",
    "GOOD_OUTPUT",
    "survey_payload",
    "reference",
    "create_event",
    "regenerate_event",
    "get_event",
    "body_of",
    "freeze_version_started",
    "load_handler",
    "ENV",
    "ROOT",
]
