"""Environment configuration. Nothing here holds a secret value."""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _int_env(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _origins() -> list[str]:
    raw = os.environ.get("ALLOWED_ORIGINS", "")
    return [o.strip() for o in raw.split(",") if o.strip()]


PROVIDER_ANTHROPIC = "anthropic"
PROVIDER_GEMINI = "gemini"
PROVIDERS = (PROVIDER_ANTHROPIC, PROVIDER_GEMINI)


def _provider() -> str:
    """Which model API to call.

    The spec names Anthropic, so that stays the default; Gemini is selectable
    per deployment through the `Provider` stack parameter.
    """
    value = os.environ.get("MODEL_PROVIDER", PROVIDER_ANTHROPIC).strip().lower()
    return value if value in PROVIDERS else PROVIDER_ANTHROPIC


@dataclass
class Config:
    provider: str = field(default_factory=_provider)
    data_bucket: str = field(default_factory=lambda: os.environ.get("DATA_BUCKET", ""))
    table_name: str = field(default_factory=lambda: os.environ.get("TABLE_NAME", ""))
    secret_arn: str = field(default_factory=lambda: os.environ.get("SECRET_ARN", ""))
    # 제작 대기열. 접수(generate-folder)만 쓰고 제작(build-folder)은 비워 둔다.
    build_queue_url: str = field(
        default_factory=lambda: os.environ.get("BUILD_QUEUE_URL", "")
    )
    # 참고 자료 한도 (X-5). template.yaml 파라미터로 바꾼다.
    reference_max_count: int = field(
        default_factory=lambda: _int_env("REFERENCE_MAX_COUNT", 10)
    )
    reference_max_bytes: int = field(
        default_factory=lambda: _int_env("REFERENCE_MAX_BYTES", 30 * 1024 * 1024)
    )
    reference_total_bytes: int = field(
        default_factory=lambda: _int_env("REFERENCE_TOTAL_BYTES", 100 * 1024 * 1024)
    )
    #: 업로드 주소가 살아 있는 시간(초).
    upload_url_ttl: int = field(default_factory=lambda: _int_env("UPLOAD_URL_TTL", 600))
    secret_json_key: str = field(
        default_factory=lambda: os.environ.get("SECRET_JSON_KEY", "ANTHROPIC_API_KEY")
    )
    gemini_host: str = field(
        default_factory=lambda: os.environ.get("GEMINI_HOST", "generativelanguage.googleapis.com")
    )
    gemini_api_version: str = field(
        default_factory=lambda: os.environ.get("GEMINI_API_VERSION", "v1beta")
    )
    model_id: str = field(default_factory=lambda: os.environ.get("MODEL_ID", ""))
    # 두 번째 AI (2026-12-06). 첫 AI 가 한도 · 장애로 실패하면 이 AI 로 한 번 더 만든다.
    # 비워 두면 예전처럼 바로 기본 폴더로 간다.
    fallback_provider: str = field(
        default_factory=lambda: os.environ.get("FALLBACK_PROVIDER", "").strip().lower()
    )
    fallback_model_id: str = field(default_factory=lambda: os.environ.get("FALLBACK_MODEL_ID", ""))
    fallback_secret_arn: str = field(default_factory=lambda: os.environ.get("FALLBACK_SECRET_ARN", ""))
    fallback_secret_json_key: str = field(
        default_factory=lambda: os.environ.get("FALLBACK_SECRET_JSON_KEY", "ANTHROPIC_API_KEY")
    )
    prompt_version: str = field(
        default_factory=lambda: os.environ.get("PROMPT_VERSION", "p1")
    )
    allowed_origins: list[str] = field(default_factory=_origins)

    # budgets and limits
    max_input_tokens: int = field(default_factory=lambda: _int_env("MAX_INPUT_TOKENS", 6000))
    max_output_tokens: int = field(default_factory=lambda: _int_env("MAX_OUTPUT_TOKENS", 2000))
    retention_days: int = field(default_factory=lambda: _int_env("RETENTION_DAYS", 30))
    download_url_ttl: int = field(default_factory=lambda: _int_env("DOWNLOAD_URL_TTL", 900))
    # 사람별 하루 한도 (2026-12-06). 0 이면 그 검사는 하지 않는다.
    #   브라우저마다 (화면이 만든 무작위 번호) / 접속 주소마다 (알아볼 수 없게 바꾼 값)
    client_daily_limit: int = field(default_factory=lambda: _int_env("CLIENT_DAILY_LIMIT", 10))
    ip_daily_limit: int = field(default_factory=lambda: _int_env("IP_DAILY_LIMIT", 50))
    # 주소 · 브라우저 번호를 바꿀 때 섞는 값. 스택마다 다르다 (template.yaml).
    quota_salt: str = field(default_factory=lambda: os.environ.get("QUOTA_SALT", "agent-folder"))
    daily_generation_limit: int = field(
        default_factory=lambda: _int_env("DAILY_GENERATION_LIMIT", 200)
    )

    # time budget (milliseconds) reserved for ZIP upload + DynamoDB update
    save_reserve_ms: int = field(default_factory=lambda: _int_env("SAVE_RESERVE_MS", 8000))
    # a PROCESSING version older than this is treated as stuck and may be retaken
    stuck_after_seconds: int = field(default_factory=lambda: _int_env("STUCK_AFTER_SECONDS", 120))

    # outbound model call timeouts (seconds)
    model_connect_timeout: float = 3.0
    model_read_timeout: float = field(
        default_factory=lambda: float(_int_env("MODEL_READ_TIMEOUT", 20))
    )

    @property
    def retention_seconds(self) -> int:
        return self.retention_days * 24 * 60 * 60


def load() -> Config:
    return Config()
