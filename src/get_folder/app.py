"""GetFolder - GET /folders/{requestId}[?version=N].

Read-only: it checks the management token and the retention window, reads the
requested (or latest completed) version from DynamoDB and signs a fresh 15 minute
URL for the ZIP key *that row recorded*. It never calls the model, never writes,
and never signs a key supplied by the client.
"""

from __future__ import annotations

import time
from typing import Any

from botocore.exceptions import BotoCoreError, ClientError

from agentfolder import config, errors, http, objects, obs, store

FUNCTION = "GetFolder"


class _Deps:
    def __init__(self) -> None:
        self.cfg = config.load()
        self._store: store.RequestStore | None = None
        self._objects: objects.ObjectStore | None = None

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


_DEPS: _Deps | None = None


def _deps() -> _Deps:
    global _DEPS
    if _DEPS is None:
        _DEPS = _Deps()
    return _DEPS


def _parse_version(raw: str | None) -> int | None:
    if raw is None:
        return None
    try:
        version = int(raw)
    except (TypeError, ValueError) as exc:
        raise errors.ValidationError("version 은 숫자여야 합니다.") from exc
    if version < 1:
        raise errors.ValidationError("version 은 1 이상이어야 합니다.")
    return version


def _version_summary(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "version": int(item.get("version", 0)),
        "status": item.get("status"),
        "mode": item.get("mode"),
        "isFallback": bool(item.get("isFallback")),
        "createdAt": int(item.get("createdAt", 0)),
        "completedAt": int(item.get("completedAt", 0)) or None,
    }


def _lookup(deps: _Deps, event: dict[str, Any]) -> dict[str, Any]:
    request_id = http.path_param(event, "requestId")
    token = http.bearer_token(event)
    record = deps.store.authorize(request_id, token)

    requested_version = _parse_version(http.query_param(event, "version"))
    versions = deps.store.list_versions(request_id)
    payload: dict[str, Any] = {
        "requestId": request_id,
        "latestVersion": int(record.get("latestVersion", 0)),
        "retentionDays": deps.cfg.retention_days,
        "expiresAt": int(record.get("expiresAt", 0)),
        "versions": [_version_summary(v) for v in versions],
    }

    if requested_version is not None:
        target = deps.store.get_version(request_id, requested_version)
    else:
        target = deps.store.latest_completed(request_id)
        if target is None:
            # Nothing finished yet: report the newest row's status only.
            if not versions:
                raise errors.NotFoundError("아직 생성된 버전이 없습니다.")
            target = versions[-1]

    status = target.get("status")
    version = int(target.get("version", 0))
    payload.update(
        {
            "version": version,
            "status": status,
            "mode": target.get("mode"),
            "isFallback": bool(target.get("isFallback")),
        }
    )

    if status != store.STATUS_COMPLETED:
        # Processing or failed: status only, no preview and no URL.
        payload["message"] = (
            "아직 처리 중입니다. 잠시 후 다시 조회해 주세요."
            if status == store.STATUS_PROCESSING
            else "이 버전은 생성에 실패했습니다. 재생성해 주세요."
        )
        obs.log("lookup_incomplete", requestId=request_id, version=version, status=str(status))
        return payload

    # 안내는 여러 개일 수 있다. 하나가 다른 하나를 덮으면 안 된다.
    notices: list[str] = []

    if bool(target.get("isFallback")):
        # 접수 응답에는 아직 결과가 없다. 기본 폴더로 끝났다는 설명은 여기서 한다.
        notices.append(
            "AI 생성에 실패해 팀이 작성한 기본 폴더를 내려드립니다. "
            "GUIDE.md 의 내용을 직접 다듬어 쓰시거나, 다시 만들기를 눌러 주세요."
        )

    # 내용이 같은 자료를 빼고 만들었으면 알려 준다. 폴더는 정상이다. 같은 파일을
    # 두 번 골랐다고 폴더를 못 만들게 하지는 않는다 (2026-12-04).
    dupes = int(target.get("duplicateReferences") or 0)
    if dupes > 0:
        notices.append(f"내용이 같은 파일 {dupes}개를 빼고 만들었습니다.")

    if notices:
        payload["notice"] = " ".join(notices)

    zip_key = target.get("zipKey", "")
    payload["preview"] = target.get("preview")
    payload["download"] = deps.objects.presign_zip(request_id, version, zip_key)
    payload["zipBytes"] = int(target.get("zipBytes", 0))
    payload["modelId"] = target.get("modelId")
    payload["promptVersion"] = target.get("promptVersion")
    obs.log(
        "lookup_ok",
        requestId=request_id,
        version=version,
        mode=target.get("mode"),
        status=str(status),
    )
    return payload


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    deps = _deps()
    route = http.route_key(event)
    started = time.monotonic()
    try:
        payload = _lookup(deps, event)
        obs.log(
            "request_ok",
            function=FUNCTION,
            route=route,
            status=200,
            requestId=payload.get("requestId"),
            version=payload.get("version"),
            durationMs=int((time.monotonic() - started) * 1000),
        )
        return http.respond(deps.cfg, event, 200, payload)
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
        obs.metric(
            "RequestFailure", 1, dimensions={"ErrorClass": exc.error_class, "Function": FUNCTION}
        )
        return http.error_response(deps.cfg, event, exc)
    except (ClientError, BotoCoreError) as exc:
        # DynamoDB / S3 가 응답하지 않거나 거부한 경우. 사용자 입력 문제가 아니므로
        # 입력 오류와 구분해 기록한다.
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
