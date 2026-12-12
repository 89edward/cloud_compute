"""HTTP API (payload format 2.0) request helpers and response builders."""

from __future__ import annotations

import json
from typing import Any

from . import errors
from .config import Config

JSON_HEADERS = {"Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store"}


def _cors_headers(cfg: Config, event: dict[str, Any]) -> dict[str, str]:
    """Echo the request origin only when it is on the configured allow list.

    The HTTP API itself also carries a CORS configuration; this is the
    defence-in-depth copy so a misconfigured stage cannot widen the origin.
    """
    headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
    origin = headers.get("origin")
    if origin and origin in cfg.allowed_origins:
        return {
            "Access-Control-Allow-Origin": origin,
            "Access-Control-Allow-Headers": "Content-Type,Authorization,Idempotency-Key",
            "Access-Control-Allow-Methods": "GET,POST,OPTIONS",
            "Vary": "Origin",
        }
    return {}


def respond(
    cfg: Config, event: dict[str, Any], status: int, body: dict[str, Any]
) -> dict[str, Any]:
    return {
        "statusCode": status,
        "headers": {**JSON_HEADERS, **_cors_headers(cfg, event)},
        "body": json.dumps(body, ensure_ascii=False),
    }


def error_response(cfg: Config, event: dict[str, Any], exc: errors.AppError) -> dict[str, Any]:
    return respond(cfg, event, exc.status, exc.to_body())


def parse_json_body(event: dict[str, Any]) -> dict[str, Any]:
    raw = event.get("body") or ""
    if event.get("isBase64Encoded"):
        import base64

        try:
            raw = base64.b64decode(raw).decode("utf-8")
        except Exception as exc:  # noqa: BLE001
            raise errors.ValidationError("요청 본문을 읽을 수 없습니다.") from exc
    if not raw.strip():
        raise errors.ValidationError("요청 본문이 비어 있습니다.")
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise errors.ValidationError("요청 본문이 올바른 JSON이 아닙니다.") from exc
    if not isinstance(parsed, dict):
        raise errors.ValidationError("요청 본문은 JSON 객체여야 합니다.")
    return parsed


def bearer_token(event: dict[str, Any]) -> str:
    """Read the management token from the Authorization header only.

    The token is deliberately never accepted from the query string or the path,
    so it cannot end up in access logs or a browser history entry.
    """
    headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
    raw = headers.get("authorization", "")
    if not raw:
        raise errors.AuthError("관리 토큰이 필요합니다.")
    parts = raw.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise errors.AuthError("Authorization 헤더 형식이 올바르지 않습니다.")
    return parts[1].strip()


def path_param(event: dict[str, Any], name: str) -> str:
    value = (event.get("pathParameters") or {}).get(name)
    if not value:
        raise errors.NotFoundError()
    return value


def query_param(event: dict[str, Any], name: str) -> str | None:
    value = (event.get("queryStringParameters") or {}).get(name)
    return value or None


def route_key(event: dict[str, Any]) -> str:
    ctx = event.get("requestContext") or {}
    if "routeKey" in ctx:
        return str(ctx["routeKey"])
    http = ctx.get("http") or {}
    return f"{http.get('method', '?')} {http.get('path', '?')}"
