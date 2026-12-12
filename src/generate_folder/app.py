"""GenerateFolder - POST /folders, POST /folders/{requestId}/regenerate.

**접수만 한다.** 설문을 검사하고, 멱등 키를 잡고, 하루 한도를 쓰고, 버전을
PROCESSING 으로 만들고, 설문을 S3 에 저장한 뒤 제작 대기열에 넣고 202 를 돌려준다.
실제 제작(AI 호출 · ZIP · 완료 표시)은 build-folder 가 한다.

왜 나눴나: API Gateway 는 30초가 지나면 응답을 끊는다. 예전에는 이 함수가 AI 응답을
기다렸기 때문에, 몰려서 AI 가 느려지면 폴더는 뒤에서 만들어지는데 사용자는 오류를
보는 일이 생길 수 있었다. 접수가 1초 안에 끝나면 그 문제 자체가 없어진다.

이 함수는 AI 키도, ZIP 을 쓸 권한도 갖지 않는다. 권한이 제작 쪽으로 옮겨 갔다.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import time
from datetime import datetime, timezone
from typing import Any

from botocore.exceptions import BotoCoreError, ClientError

from agentfolder import (
    config,
    errors,
    http,
    objects,
    obs,
    packaging,
    prompts,
    queue,
    store,
    templates,
    tokens,
    validation,
)

FUNCTION = "GenerateFolder"

ACCEPTED_NOTE = "폴더를 만들고 있습니다. 잠시 뒤 조회하면 받을 수 있습니다."


class _Deps:
    """Clients are built once per container and reused."""

    def __init__(self) -> None:
        self.cfg = config.load()
        self._store: store.RequestStore | None = None
        self._objects: objects.ObjectStore | None = None
        self._queue: queue.BuildQueue | None = None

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
    def queue(self) -> queue.BuildQueue:
        if self._queue is None:
            self._queue = queue.BuildQueue(self.cfg)
        return self._queue


_DEPS: _Deps | None = None


def _deps() -> _Deps:
    global _DEPS
    if _DEPS is None:
        _DEPS = _Deps()
    return _DEPS


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d")


def _accepted_payload(
    deps: _Deps,
    *,
    request_id: str,
    version: int,
    management_token: str | None = None,
    idempotent_replay: bool = False,
    recovered: bool = False,
) -> dict[str, Any]:
    """202 응답. 아직 결과가 없으므로 다운로드 링크도 미리보기도 없다."""
    payload: dict[str, Any] = {
        "requestId": request_id,
        "version": version,
        "status": store.STATUS_PROCESSING,
        "retentionDays": deps.cfg.retention_days,
        "idempotentReplay": idempotent_replay,
        "notice": ACCEPTED_NOTE,
    }
    if management_token:
        # 최초 한 번만 돌려준다. 저장은 해시로만 한다.
        payload["managementToken"] = management_token
        payload["managementTokenNote"] = (
            "이 관리 토큰은 지금 한 번만 표시됩니다. 재생성과 재조회에 필요하니 따로 보관하세요."
        )
    else:
        payload["managementTokenReturned"] = False
    if recovered:
        payload["recovered"] = True
    return payload


def _completed_payload(
    deps: _Deps, version_item: dict[str, Any], *, idempotent_replay: bool = False
) -> dict[str, Any]:
    """이미 끝난 버전을 멱등 재요청으로 다시 물어본 경우."""
    request_id = version_item["requestId"]
    version = int(version_item["version"])
    return {
        "requestId": request_id,
        "version": version,
        "status": version_item.get("status"),
        "mode": version_item.get("mode"),
        "isFallback": bool(version_item.get("isFallback")),
        "preview": version_item.get("preview"),
        "download": deps.objects.presign_zip(
            request_id, version, version_item.get("zipKey", "")
        ),
        "retentionDays": deps.cfg.retention_days,
        "expiresAt": int(version_item.get("expiresAt", 0)),
        "idempotentReplay": idempotent_replay,
        "managementTokenReturned": False,
    }


def _accept(
    deps: _Deps,
    *,
    survey: dict[str, Any],
    request_id: str,
    version: int,
) -> None:
    """설문을 S3 에 저장하고 제작 대기열에 넣는다.

    설문을 SQS 메시지에 싣지 않는 이유: 메시지 크기 한도에 걸릴 수 있고, 대기열과
    로그에 설문 원문이 남는다. 제작 쪽은 S3 에서 읽는다.
    """
    meta = {
        "requestId": request_id,
        "version": version,
        "mode": "pending",
        "createdAt": templates.utc_now_iso(),
        "modelId": deps.cfg.model_id,
        "promptVersion": deps.cfg.prompt_version,
        "retentionDays": deps.cfg.retention_days,
    }
    deps.objects.put_input(request_id, version, packaging.input_snapshot(survey, meta))
    deps.queue.enqueue(request_id, version)


def _handle_replay(
    deps: _Deps, claim: dict[str, Any], *, request_id: str
) -> tuple[tuple[int, dict[str, Any]] | None, int | None]:
    """같은 멱등 키가 다시 온 경우 무엇을 뜻하는지 정한다.

    (응답, 다시 만들 버전) 중 하나만 None 이 아니다.
    """
    claimed_request = claim.get("requestId") or request_id
    claimed_version = int(claim.get("version") or 0)
    if claimed_request != request_id:
        raise errors.ValidationError("이미 사용한 멱등 키입니다. 새로 제출해 주세요.")
    if claimed_version < 1:
        # 앞선 시도가 키만 잡고 버전을 만들기 전에 멈췄다. 새로 진행한다.
        return None, None

    try:
        version_item = deps.store.get_version(request_id, claimed_version)
    except errors.NotFoundError:
        obs.log("idempotency_claim_without_version", requestId=request_id, version=claimed_version)
        return None, None

    status = version_item.get("status")
    if status == store.STATUS_COMPLETED:
        obs.log("idempotent_replay", requestId=request_id, version=claimed_version)
        obs.metric("IdempotentReplay", 1)
        return (200, _completed_payload(deps, version_item, idempotent_replay=True)), None
    if status == store.STATUS_PROCESSING and not deps.store.is_stuck(version_item):
        # 아직 만드는 중이다. 예전에는 409 였지만, 이제는 같은 접수 결과를 돌려준다.
        # 사용자는 조회로 따라가면 된다.
        obs.log("idempotent_in_progress", requestId=request_id, version=claimed_version)
        return (
            202,
            _accepted_payload(
                deps, request_id=request_id, version=claimed_version, idempotent_replay=True
            ),
        ), None
    # FAILED 이거나 시간이 지나도 끝나지 않은 PROCESSING: 그 버전을 다시 만든다.
    obs.log("version_recovered", requestId=request_id, version=claimed_version, status=str(status))
    obs.metric("VersionRecovered", 1)
    return None, claimed_version


_CLIENT_ID = re.compile(r"^[A-Za-z0-9-]{8,64}$")


def _quota_keys(deps: _Deps, event: dict[str, Any]) -> tuple[str | None, str | None]:
    """사람별 하루 한도에 쓸 두 키 (2026-12-06).

    - 브라우저 번호: 화면이 처음 들어왔을 때 만든 무작위 값(body.clientId). 없으면 건너뛴다.
    - 접속 주소: API Gateway 가 알려 주는 sourceIp.
    둘 다 스택마다 다른 값을 섞어 HMAC 으로 바꾼 뒤 앞 32자만 쓴다. 원래 값은 저장하지도,
    로그에 남기지도 않는다.
    """
    try:
        body = http.parse_json_body(event)
    except Exception:  # 이미 _read_request 가 검사했다. 여기서는 키만 못 만들 뿐이다.
        body = {}
    raw_client = str(body.get("clientId") or "")
    raw_ip = str(((event.get("requestContext") or {}).get("http") or {}).get("sourceIp") or "")
    salt = deps.cfg.quota_salt.encode("utf-8")

    def scramble(kind: str, value: str) -> str:
        return hmac.new(salt, f"{kind}:{value}".encode("utf-8"), hashlib.sha256).hexdigest()[:32]

    client_key = scramble("c", raw_client) if _CLIENT_ID.match(raw_client) else None
    ip_key = scramble("i", raw_ip) if raw_ip else None
    return client_key, ip_key


def _read_request(deps: _Deps, event: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    body = http.parse_json_body(event)
    idempotency_key = str(body.get("idempotencyKey") or "")
    if not tokens.valid_idempotency_key(idempotency_key):
        raise errors.ValidationError(
            "멱등 키가 없거나 형식이 올바르지 않습니다.",
            details={"fields": [{"field": "idempotencyKey", "message": "브라우저에서 발급한 키를 보내 주세요."}]},
        )
    survey = validation.validate_survey(
        body.get("survey"), limits=validation.reference_limits(deps.cfg)
    )
    validation.check_input_budget(prompts.full_input_text(survey), survey, deps.cfg.max_input_tokens)
    return idempotency_key, survey


def _uploads(deps: _Deps, event: dict[str, Any], context: Any) -> tuple[int, dict[str, Any]]:
    """POST /uploads — 참고 자료를 S3 로 바로 올릴 주소를 만들어 준다 (X-5).

    파일 본문은 이 함수를 거치지 않는다. API Gateway 의 요청 크기 한도(약 6MB)
    때문이고, 큰 파일을 Lambda 가 중계할 이유도 없다. 브라우저가 받은 주소로
    S3 에 직접 올리고, 설문에는 업로드ID 만 적어 보낸다.

    업로드ID 는 **서버가** 만든다. 클라이언트가 고르게 하면 남이 올린 파일의
    경로를 가리킬 수 있다.

    **파일마다 하나씩** 만든다. 한 묶음에 하나만 만들었더니, 한 번에 고른 파일이
    전부 같은 ID 를 달고 와서 설문 검사가 서로 다른 파일을 "같은 파일" 로 봤다.
    PDF 10개를 올리면 2번째부터 전부 거절됐다 (2026-12-04).
    """
    body = http.parse_json_body(event)
    limits = validation.reference_limits(deps.cfg)
    wanted = validation.check_upload_request(body, limits)

    items = []
    total = 0
    for item in wanted:
        upload_id = secrets.token_hex(16)
        slot = deps.objects.presign_upload(upload_id, item["fileName"], limits["bytes"])
        total += item["bytes"]
        items.append(
            {
                "uploadId": upload_id,
                "name": item["originalName"],
                "fileName": item["fileName"],
                "url": slot["url"],
                "fields": slot["fields"],
            }
        )

    # 기록은 개수와 바이트만. 파일 이름도 업로드ID 도 남기지 않는다.
    obs.log("uploads_issued", function=FUNCTION, uploadCount=len(items), uploadBytes=total)
    return 200, {"uploads": items, "expiresInSeconds": int(deps.cfg.upload_url_ttl)}


def _create(deps: _Deps, event: dict[str, Any], context: Any) -> tuple[int, dict[str, Any]]:
    idempotency_key, survey = _read_request(deps, event)

    request_id = tokens.new_request_id()
    management_token = tokens.new_management_token()

    # 버전이 생기기 전에 키를 먼저 잡는다. 중간에 죽어도 다음 재시도가 이어받는다.
    claim = deps.store.claim_idempotency(idempotency_key, request_id, 0)
    if claim is not None:
        claimed_request = str(claim.get("requestId") or request_id)
        response, redo_version = _handle_replay(deps, claim, request_id=claimed_request)
        if response is not None:
            return response
        if redo_version is not None:
            deps.store.start_version(claimed_request, redo_version, idempotency_key=idempotency_key)
            _accept(deps, survey=survey, request_id=claimed_request, version=redo_version)
            return 202, _accepted_payload(
                deps, request_id=claimed_request, version=redo_version, recovered=True
            )

    deps.store.claim_generation_slots(_today(), *_quota_keys(deps, event))
    deps.store.create_request(request_id, tokens.hash_token(management_token))
    version = deps.store.next_version(request_id)
    deps.store.start_version(request_id, version, idempotency_key=idempotency_key)
    deps.store.update_idempotency_version(idempotency_key, request_id, version)

    _accept(deps, survey=survey, request_id=request_id, version=version)
    return 202, _accepted_payload(
        deps, request_id=request_id, version=version, management_token=management_token
    )


def _regenerate(deps: _Deps, event: dict[str, Any], context: Any) -> tuple[int, dict[str, Any]]:
    request_id = http.path_param(event, "requestId")
    token = http.bearer_token(event)
    deps.store.authorize(request_id, token)

    idempotency_key, survey = _read_request(deps, event)

    claim = deps.store.claim_idempotency(idempotency_key, request_id, 0)
    redo_version: int | None = None
    if claim is not None:
        response, redo_version = _handle_replay(deps, claim, request_id=request_id)
        if response is not None:
            return response
    else:
        deps.store.claim_generation_slots(_today(), *_quota_keys(deps, event))

    if redo_version is None:
        version = deps.store.next_version(request_id)
        deps.store.update_idempotency_version(idempotency_key, request_id, version)
    else:
        version = redo_version

    deps.store.start_version(request_id, version, idempotency_key=idempotency_key)
    _accept(deps, survey=survey, request_id=request_id, version=version)
    return 202, _accepted_payload(
        deps, request_id=request_id, version=version, recovered=redo_version is not None
    )


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    deps = _deps()
    route = http.route_key(event)
    started = time.monotonic()
    is_regenerate = bool((event.get("pathParameters") or {}).get("requestId"))
    is_uploads = route.endswith("/uploads")
    try:
        if is_uploads:
            status, payload = _uploads(deps, event, context)
        elif is_regenerate:
            status, payload = _regenerate(deps, event, context)
        else:
            status, payload = _create(deps, event, context)
        obs.log(
            "request_ok",
            function=FUNCTION,
            route=route,
            status=status,
            requestId=payload.get("requestId"),
            version=payload.get("version"),
            durationMs=int((time.monotonic() - started) * 1000),
        )
        return http.respond(deps.cfg, event, status, payload)
    except errors.AppError as exc:
        obs.log_error(
            "request_failed",
            function=FUNCTION,
            route=route,
            status=exc.status,
            errorCode=exc.code,
            errorClass=exc.error_class,
            durationMs=int((time.monotonic() - started) * 1000),
        )
        obs.metric("RequestFailure", 1, dimensions={"ErrorClass": exc.error_class, "Function": FUNCTION})
        return http.error_response(deps.cfg, event, exc)
    except (ClientError, BotoCoreError) as exc:
        # DynamoDB / S3 / SQS 가 응답하지 않거나 거부한 경우.
        dependency = errors.DependencyError()
        obs.log_error(
            "dependency_failed",
            function=FUNCTION,
            route=route,
            status=dependency.status,
            errorCode=dependency.code,
            errorClass=type(exc).__name__,
            durationMs=int((time.monotonic() - started) * 1000),
        )
        obs.metric(
            "RequestFailure",
            1,
            dimensions={"ErrorClass": dependency.error_class, "Function": FUNCTION},
        )
        return http.error_response(deps.cfg, event, dependency)
    except Exception:  # noqa: BLE001
        obs.LOGGER.exception("unhandled_error")
        obs.metric("RequestFailure", 1, dimensions={"ErrorClass": "unhandled", "Function": FUNCTION})
        return http.error_response(deps.cfg, event, errors.AppError())
