"""Model call with an explicit time budget and exactly one retry.

Two providers are supported behind one interface:

* `anthropic` (default, and what the spec names) - uses the Anthropic SDK.
* `gemini` - calls the REST endpoint directly over `http.client`, so the Lambda
  package needs no extra dependency and no architecture-specific wheel.

Call budget (spec): one call on the happy path; one extra attempt for a
transient or malformed response. The Anthropic SDK's own retries are turned
off and the Gemini path retries nothing internally, so no submission ever makes
more than two model calls.

The API key is read from Secrets Manager, cached per container, and never
logged, never put in a URL, and never written into the generated ZIP.
"""

from __future__ import annotations

import dataclasses
import http.client
import json
import os
import random
import socket
import time
from typing import Any, Callable

import boto3
from botocore.config import Config as BotoConfig

from . import config as config_module
from . import errors, obs, prompts
from .config import Config

_API_KEY_CACHE: dict[str, str] = {}

# HTTP statuses worth one more attempt.
TRANSIENT_STATUS = {408, 409, 425, 429, 500, 502, 503, 504, 529}


def _secrets_client():
    return boto3.client(
        "secretsmanager",
        config=BotoConfig(
            connect_timeout=2, read_timeout=4, retries={"max_attempts": 2, "mode": "standard"}
        ),
    )


def get_api_key(cfg: Config, *, secrets_client: Any = None) -> str:
    """Read the API key from Secrets Manager, cached for the container's life."""
    cache_key = f"{cfg.secret_arn}#{cfg.secret_json_key}"
    if cache_key in _API_KEY_CACHE:
        return _API_KEY_CACHE[cache_key]
    if not cfg.secret_arn:
        raise errors.ModelError("SECRET_ARN is not configured", error_class="model_config")

    client = secrets_client or _secrets_client()
    try:
        response = client.get_secret_value(SecretId=cfg.secret_arn)
    except Exception as exc:  # noqa: BLE001
        raise errors.ModelError(
            "could not read the API key secret", error_class="model_config"
        ) from exc

    raw = response.get("SecretString") or ""
    key = ""
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            key = str(parsed.get(cfg.secret_json_key) or "").strip()
    except json.JSONDecodeError:
        key = raw.strip()
    if not key:
        raise errors.ModelError("the API key secret was empty", error_class="model_config")

    _API_KEY_CACHE[cache_key] = key
    return key


# --------------------------------------------------------------------- Anthropic


def _default_client_factory(api_key: str, cfg: Config, read_timeout: float):
    # `Timeout` is re-exported by the SDK itself, so this keeps working whether
    # the installed version sits on httpx or httpx2. Importing the http library
    # directly would break on an SDK upgrade (1.17 moved to httpx2).
    from anthropic import Anthropic, Timeout

    return Anthropic(
        api_key=api_key,
        max_retries=0,  # our own retry is the only one
        timeout=Timeout(read_timeout, connect=cfg.model_connect_timeout, write=5.0, pool=5.0),
    )


ANTHROPIC_MIN_OUTPUT_TOKENS = 6000


def _anthropic_text(response: Any) -> str:
    blocks = getattr(response, "content", None) or []
    parts: list[str] = []
    for block in blocks:
        text = getattr(block, "text", None)
        if text is None and isinstance(block, dict):
            text = block.get("text")
        if text:
            parts.append(str(text))
    return "\n".join(parts)


def _classify_anthropic(exc: Exception) -> tuple[str, bool]:
    try:
        import anthropic
    except ImportError:  # the SDK is only packaged with GenerateFolder
        return "model_unknown", False

    if isinstance(exc, (anthropic.APITimeoutError, anthropic.APIConnectionError)):
        return "model_timeout", True
    if isinstance(exc, anthropic.APIStatusError):
        return _classify_status(getattr(exc, "status_code", 0))
    return "model_unknown", False


# ------------------------------------------------------------------------ Gemini


class GeminiHttpError(Exception):
    def __init__(self, status: int, body: str) -> None:
        super().__init__(f"gemini returned {status}")
        self.status = status
        self.body = body[:200]


def _default_transport(
    host: str,
    path: str,
    headers: dict[str, str],
    body: bytes,
    connect_timeout: float,
    read_timeout: float,
) -> tuple[int, bytes]:
    """One HTTPS POST with a separate connect and read timeout.

    `http.client` takes a single timeout for connecting, so the read deadline is
    applied to the socket afterwards - that is how both limits stay explicit
    without adding an HTTP library to the package.
    """
    connection = http.client.HTTPSConnection(host, timeout=connect_timeout)
    try:
        connection.connect()
        if connection.sock is not None:
            connection.sock.settimeout(read_timeout)
        connection.request("POST", path, body=body, headers=headers)
        response = connection.getresponse()
        return response.status, response.read()
    finally:
        connection.close()


def _gemini_request(cfg: Config, survey: dict[str, Any]) -> bytes:
    system, user = prompts.build_messages(survey)
    payload = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": user}]}],
        "generationConfig": {
            "maxOutputTokens": cfg.max_output_tokens,
            "temperature": 0.2,
            "responseMimeType": "application/json",
        },
    }
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


def _gemini_text(data: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    candidates = data.get("candidates") or []
    if not candidates:
        # A prompt blocked by a safety filter comes back with no candidate.
        raise errors.ModelError("gemini returned no candidate", error_class="model_format")
    candidate = candidates[0]
    finish = candidate.get("finishReason")
    parts = (candidate.get("content") or {}).get("parts") or []
    text = "\n".join(str(p.get("text", "")) for p in parts if p.get("text"))
    usage = data.get("usageMetadata") or {}
    meta = {
        "inputTokens": usage.get("promptTokenCount"),
        "outputTokens": usage.get("candidatesTokenCount"),
        "stopReason": finish,
    }
    if finish == "MAX_TOKENS":
        raise errors.ModelError("gemini output hit maxOutputTokens", error_class="model_format")
    if not text:
        raise errors.ModelError("gemini returned empty text", error_class="model_format")
    return text, meta


def _retry_after_seconds(exc: Exception) -> float | None:
    """응답에 담긴 Retry-After 를 초로 읽는다. 없으면 None.

    제공자마다 담는 자리가 달라서 흔한 두 곳을 본다: 예외의 headers, 그리고
    예외가 들고 있는 response 의 headers.
    """
    for holder in (exc, getattr(exc, "response", None)):
        headers = getattr(holder, "headers", None)
        if headers is None:
            continue
        try:
            value = headers.get("Retry-After") or headers.get("retry-after")
        except AttributeError:
            continue
        if value is None:
            continue
        try:
            return float(str(value).strip())
        except (TypeError, ValueError):
            continue
    return None


def _classify_status(status: int) -> tuple[str, bool]:
    if status in TRANSIENT_STATUS:
        return ("model_unavailable" if status >= 500 else "model_throttled"), True
    if status in (401, 403):
        return "model_auth", False
    if status == 404:
        return "model_not_found", False  # wrong model id for this key
    return "model_request", False


def _classify_gemini(exc: Exception) -> tuple[str, bool]:
    if isinstance(exc, GeminiHttpError):
        return _classify_status(exc.status)
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return "model_timeout", True
    if isinstance(exc, (OSError, http.client.HTTPException)):
        return "model_timeout", True
    return "model_unknown", False


# ------------------------------------------------------------------------ client


class ModelClient:
    """One interface over both providers; tests inject fakes through either hook."""

    def __init__(
        self,
        cfg: Config,
        *,
        secrets_client: Any = None,
        client_factory: Callable[[str, Config, float], Any] | None = None,
        transport: Callable[..., tuple[int, bytes]] | None = None,
        is_fallback: bool = False,
    ) -> None:
        self.cfg = cfg
        self.is_fallback = is_fallback
        self._secrets_client = secrets_client
        self._client_factory = client_factory or _default_client_factory
        self._transport = transport or _default_transport

    # -- provider implementations

    def _call_anthropic(
        self, survey: dict[str, Any], read_timeout: float
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        api_key = get_api_key(self.cfg, secrets_client=self._secrets_client)
        client = self._client_factory(api_key, self.cfg, read_timeout)
        system, user = prompts.build_messages(survey)
        # Claude 는 한국어를 Gemini 보다 많은 토큰으로 센다. 같은 한도면 답이
        # 중간에 잘리므로 따로 여유를 둔다. 답 모양은 JSON 스키마로 강제한다
        # (Gemini 의 responseMimeType 과 같은 역할) (2026-12-06).
        response = client.messages.create(
            model=self.cfg.model_id,
            max_tokens=max(self.cfg.max_output_tokens, ANTHROPIC_MIN_OUTPUT_TOKENS),
            system=system,
            messages=[{"role": "user", "content": user}],
            output_config={"format": {"type": "json_schema", "schema": prompts.OUTPUT_SCHEMA}},
        )
        usage = getattr(response, "usage", None)
        meta = {
            "inputTokens": getattr(usage, "input_tokens", None),
            "outputTokens": getattr(usage, "output_tokens", None),
            "stopReason": getattr(response, "stop_reason", None),
        }
        if meta["stopReason"] == "max_tokens":
            raise errors.ModelError("model output hit max_tokens", error_class="model_format")
        return prompts.parse_model_output(_anthropic_text(response)), meta

    def _call_gemini(
        self, survey: dict[str, Any], read_timeout: float
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        api_key = get_api_key(self.cfg, secrets_client=self._secrets_client)
        path = f"/{self.cfg.gemini_api_version}/models/{self.cfg.model_id}:generateContent"
        headers = {
            "Content-Type": "application/json",
            # The key goes in a header, never in the query string, so it cannot
            # end up in a proxy or access log.
            "x-goog-api-key": api_key,
        }
        status, raw = self._transport(
            self.cfg.gemini_host,
            path,
            headers,
            _gemini_request(self.cfg, survey),
            self.cfg.model_connect_timeout,
            read_timeout,
        )
        if status != 200:
            raise GeminiHttpError(status, raw.decode("utf-8", "replace"))
        try:
            data = json.loads(raw.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise errors.ModelError(
                "gemini response was not JSON", error_class="model_format"
            ) from exc
        text, meta = _gemini_text(data)
        return prompts.parse_model_output(text), meta

    def _call_once(
        self, survey: dict[str, Any], read_timeout: float
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        forced = os.environ.get("FORCE_MODEL_ERROR", "").strip()
        # 시연용 강제 오류는 첫 AI 에만 건다. "all" 이면 두 번째 AI 도 실패시켜
        # 기본 폴더까지 가는 길을 보여 준다 (2026-12-06).
        if self.is_fallback and forced != "all":
            forced = ""
        if forced:
            # Deploy parameter used to rehearse the fallback path in a real
            # stack. Defaults to empty, i.e. off.
            raise errors.ModelError(
                "forced model error for a fallback test",
                error_class="model_unavailable" if forced == "transient" else "model_format",
            )
        if not self.cfg.model_id:
            raise errors.ModelError("MODEL_ID is not configured", error_class="model_config")
        if self.cfg.provider == config_module.PROVIDER_GEMINI:
            return self._call_gemini(survey, read_timeout)
        return self._call_anthropic(survey, read_timeout)

    # A ModelError raised inside the call carries its own class; these are the
    # ones worth a second attempt. Listing them here (rather than only
    # "model_format") keeps the forced-error switch behaving like the real
    # transient failure it stands in for.
    # 다시 부르기 전에 기다리는 시간 (초). 여러 요청이 같은 순간에 다시 몰리지
    # 않도록 범위 안에서 무작위로 고른다.
    RETRY_WAIT_RANGE = (2.0, 5.0)
    RETRY_WAIT_MAX = 10.0

    RETRYABLE_CLASSES = frozenset(
        {"model_format", "model_unavailable", "model_throttled", "model_timeout"}
    )

    def _classify(self, exc: Exception) -> tuple[str, bool]:
        if isinstance(exc, errors.ModelError):
            return exc.error_class, exc.error_class in self.RETRYABLE_CLASSES
        if self.cfg.provider == config_module.PROVIDER_GEMINI:
            return _classify_gemini(exc)
        return _classify_anthropic(exc)

    # -- public

    # 이 실패로 끝났을 때만 두 번째 AI 에 넘긴다. 설정 오류(키 없음 등)나
    # 시간 부족은 넘겨도 소용이 없다.
    FAILOVER_CLASSES = frozenset(
        {"model_throttled", "model_unavailable", "model_timeout", "model_format", "model_unknown"}
    )
    FAILOVER_MIN_MS = 6000

    def _fallback_client(self) -> "ModelClient | None":
        cfg = self.cfg
        if self.is_fallback or not cfg.fallback_provider or not cfg.fallback_model_id:
            return None
        if cfg.fallback_provider not in config_module.PROVIDERS or cfg.fallback_provider == cfg.provider:
            return None
        second = dataclasses.replace(
            cfg,
            provider=cfg.fallback_provider,
            model_id=cfg.fallback_model_id,
            secret_arn=cfg.fallback_secret_arn,
            secret_json_key=cfg.fallback_secret_json_key,
        )
        return ModelClient(
            second,
            secrets_client=self._secrets_client,
            client_factory=self._client_factory,
            transport=self._transport,
            is_fallback=True,
        )

    def generate(
        self, survey: dict[str, Any], *, remaining_ms: Callable[[], int]
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """첫 AI 로 만든다. 한도 · 장애로 끝내 실패하면 두 번째 AI 로 한 번 더 (2026-12-06)."""
        try:
            instructions, meta = self._generate_here(survey, remaining_ms=remaining_ms)
            meta.setdefault("provider", self.cfg.provider)
            meta.setdefault("modelId", self.cfg.model_id)
            return instructions, meta
        except errors.ModelError as exc:
            second = self._fallback_client()
            if second is None or exc.error_class not in self.FAILOVER_CLASSES:
                raise
            if remaining_ms() - self.cfg.save_reserve_ms < self.FAILOVER_MIN_MS:
                obs.log("model_failover_skipped", reason="time", errorClass=exc.error_class)
                raise
            obs.log(
                "model_failover",
                fromProvider=self.cfg.provider,
                toProvider=second.cfg.provider,
                errorClass=exc.error_class,
            )
            obs.metric("ModelFailover", 1, dimensions={"From": self.cfg.provider, "To": second.cfg.provider})
            instructions, meta = second._generate_here(survey, remaining_ms=remaining_ms)
            meta.update(
                {
                    "provider": second.cfg.provider,
                    "modelId": second.cfg.model_id,
                    "failover": True,
                    "failoverFrom": self.cfg.provider,
                    "failoverReason": exc.error_class,
                }
            )
            return instructions, meta

    def _generate_here(
        self, survey: dict[str, Any], *, remaining_ms: Callable[[], int]
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        attempt = 0
        last: Exception | None = None
        while attempt < 2:
            attempt += 1
            budget_ms = remaining_ms() - self.cfg.save_reserve_ms
            if budget_ms <= 1500:
                raise errors.ModelError(
                    "not enough time left for a model call", error_class="model_time_budget"
                )
            read_timeout = min(self.cfg.model_read_timeout, budget_ms / 1000.0)
            try:
                with obs.Timer() as timer:
                    instructions, meta = self._call_once(survey, read_timeout)
                meta.update({"attempts": attempt, "durationMs": timer.ms})
                obs.log(
                    "model_call_ok",
                    attempt=attempt,
                    durationMs=timer.ms,
                    provider=self.cfg.provider,
                    modelId=self.cfg.model_id,
                    inputTokens=meta.get("inputTokens"),
                    outputTokens=meta.get("outputTokens"),
                )
                return instructions, meta
            except Exception as exc:  # noqa: BLE001
                error_class, retryable = self._classify(exc)
                last = exc
                obs.log_error(
                    "model_call_failed",
                    attempt=attempt,
                    errorClass=error_class,
                    provider=self.cfg.provider,
                    modelId=self.cfg.model_id,
                    retry=bool(retryable and attempt < 2),
                    # 우리 코드가 붙인 짧은 사유만 남긴다 (답 내용은 남기지 않음).
                    reason=str(exc)[:120] if isinstance(exc, errors.ModelError) else type(exc).__name__,
                )
                obs.metric(
                    "ModelCallFailure",
                    1,
                    dimensions={"ErrorClass": error_class, "Provider": self.cfg.provider},
                )
                if not retryable or attempt >= 2:
                    raise errors.ModelError(str(exc)[:200], error_class=error_class) from exc

                wait = self._retry_wait(exc, error_class)
                # 기다린 뒤에도 시간이 남아야 다시 부른다. 남지 않으면 기본 폴더로 간다.
                left_ms = remaining_ms() - self.cfg.save_reserve_ms - int(wait * 1000)
                if left_ms <= 1500:
                    obs.log("model_retry_skipped", attempt=attempt, waitSeconds=round(wait, 1))
                    raise errors.ModelError(
                        "not enough time left to retry", error_class="model_time_budget"
                    ) from exc
                obs.log("model_retry_wait", attempt=attempt, waitSeconds=round(wait, 1))
                self._sleep(wait)
        raise errors.ModelError(str(last)[:200], error_class="model_unknown")

    def _retry_wait(self, exc: Exception, error_class: str) -> float:
        """얼마나 기다릴지 정한다.

        429 응답이 Retry-After 로 알려 주면 그 값을 따른다. 없으면 2~5초 사이에서
        무작위로 고른다.
        """
        if error_class == "model_throttled":
            hinted = _retry_after_seconds(exc)
            if hinted is not None:
                return max(0.0, min(hinted, self.RETRY_WAIT_MAX))
        return random.uniform(*self.RETRY_WAIT_RANGE)

    @staticmethod
    def _sleep(seconds: float) -> None:
        """시험에서 가짜로 바꿔 끼울 수 있게 따로 둔다."""
        time.sleep(seconds)
