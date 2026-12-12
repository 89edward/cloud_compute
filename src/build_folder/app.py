"""BuildFolder - 제작 대기열(SQS)에서 한 건씩 꺼내 폴더를 만든다.

접수(generate-folder)는 검사와 등록만 하고 바로 202 를 돌려준다. 실제 제작은
여기서 한다. API Gateway 의 30초 제한과 떨어져 있으므로 AI 가 느려도 사용자
요청이 끊기지 않는다.

같은 메시지가 두 번 와도 AI 를 두 번 부르지 않는다. 버전이 이미 COMPLETED 면
아무것도 하지 않고 끝낸다. SQS 표준 대기열은 같은 메시지를 한 번 넘게 줄 수 있다.
"""

from __future__ import annotations

import json
import time
from typing import Any

from botocore.exceptions import BotoCoreError, ClientError

from agentfolder import ai, building, config, errors, objects, obs, store

FUNCTION = "BuildFolder"

# 이 횟수까지 받고도 끝내지 못하면 더 시도하지 않고 FAILED 로 둔다.
# SQS RedrivePolicy 의 maxReceiveCount 와 같은 값이어야 한다.
MAX_RECEIVES = 3


class _Deps:
    def __init__(self) -> None:
        self.cfg = config.load()
        self._store: store.RequestStore | None = None
        self._objects: objects.ObjectStore | None = None
        self._model: ai.ModelClient | None = None

    @property
    def store(self) -> store.RequestStore:
        if self._store is None:
            self._store = store.RequestStore(self.cfg)
        return self._store

    @property
    def objects(self) -> objects.ObjectStore:
        if self._objects is None:
            self._objects = objects.ObjectStore(self.cfg)
        return self._objects

    @property
    def model(self) -> ai.ModelClient:
        if self._model is None:
            self._model = ai.ModelClient(self.cfg)
        return self._model


_DEPS: _Deps | None = None


def _deps() -> _Deps:
    global _DEPS
    if _DEPS is None:
        _DEPS = _Deps()
    return _DEPS


def _remaining_ms(context: Any) -> Any:
    get = getattr(context, "get_remaining_time_in_millis", None)
    if callable(get):
        return get
    return lambda: 100000


def _receive_count(record: dict[str, Any]) -> int:
    attributes = record.get("attributes") or {}
    try:
        return int(attributes.get("ApproximateReceiveCount", 1))
    except (TypeError, ValueError):
        return 1


def _build_one(deps: _Deps, record: dict[str, Any], context: Any) -> None:
    message = json.loads(record.get("body") or "{}")
    request_id = str(message.get("requestId") or "")
    version = int(message.get("version") or 0)
    if not request_id or version < 1:
        obs.log_error("build_message_invalid", body=str(record.get("body"))[:120])
        return  # 다시 받아도 고쳐지지 않는다. 버린다.

    try:
        version_item = deps.store.get_version(request_id, version)
    except errors.NotFoundError:
        obs.log_error("build_version_missing", requestId=request_id, version=version)
        return

    status = version_item.get("status")
    if status == store.STATUS_COMPLETED:
        # 같은 메시지를 두 번 받은 경우. AI 를 다시 부르지 않는다.
        obs.log("build_already_done", requestId=request_id, version=version)
        obs.metric("BuildDuplicate", 1)
        return

    receives = _receive_count(record)
    if receives > MAX_RECEIVES:
        # 마지막 기회까지 썼다. 사용자에게 실패를 알리고 메시지를 놓아 준다.
        deps.store.fail_version(request_id, version, error_class="build_exhausted")
        obs.log_error(
            "build_exhausted", requestId=request_id, version=version, receiveCount=receives
        )
        obs.metric("BuildExhausted", 1)
        return

    survey = deps.objects.get_input(request_id, version)["survey"]

    building.build_version(
        cfg=deps.cfg,
        model=deps.model,
        object_store=deps.objects,
        request_store=deps.store,
        survey=survey,
        request_id=request_id,
        version=version,
        remaining_ms=_remaining_ms(context),
        # 접수 단계가 이미 저장했다. 다시 쓰지 않는다.
        input_key=objects.input_key(request_id, version),
    )


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """SQS 가 넘겨준 메시지를 처리한다.

    되돌릴 수 있는 오류(S3 · DynamoDB 가 잠깐 안 되는 경우)는 예외를 그대로 올려
    SQS 가 다시 주게 한다. AI 가 실패해 기본 폴더를 만든 것은 성공이다.
    """
    deps = _deps()
    records = event.get("Records") or []
    for record in records:
        started = time.monotonic()
        try:
            _build_one(deps, record, context)
            obs.log(
                "build_ok",
                function=FUNCTION,
                durationMs=int((time.monotonic() - started) * 1000),
            )
        except (errors.StorageError, ClientError, BotoCoreError) as exc:
            # 일시적인 문제로 본다. 메시지를 지우지 않고 다시 받는다.
            obs.log_error(
                "build_retryable_failed",
                function=FUNCTION,
                errorClass=type(exc).__name__,
                durationMs=int((time.monotonic() - started) * 1000),
            )
            obs.metric("BuildFailure", 1, dimensions={"ErrorClass": "retryable"})
            raise
        except Exception:  # noqa: BLE001
            obs.LOGGER.exception("build_unhandled")
            obs.metric("BuildFailure", 1, dimensions={"ErrorClass": "unhandled"})
            raise
    return {"batchItemFailures": []}
