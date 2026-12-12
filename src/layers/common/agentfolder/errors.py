"""Error taxonomy shared by both handlers.

`code` is the stable machine-readable value returned to the browser and used as
the CloudWatch error class dimension. No survey text, token, or signed URL is
ever placed in an error message.
"""

from __future__ import annotations

from typing import Any


class AppError(Exception):
    """Base class for every error that maps to an HTTP response."""

    status = 500
    code = "internal_error"
    message = "요청을 처리하지 못했습니다."
    error_class = "internal"

    def __init__(self, message: str | None = None, *, details: Any = None) -> None:
        super().__init__(message or self.message)
        if message:
            self.message = message
        self.details = details

    def to_body(self) -> dict[str, Any]:
        body: dict[str, Any] = {"error": {"code": self.code, "message": self.message}}
        if self.details is not None:
            body["error"]["details"] = self.details
        return body


class ValidationError(AppError):
    """The survey the user submitted is not usable; tell them what to fix."""

    status = 400
    code = "invalid_survey"
    message = "설문 입력을 확인해 주세요."
    error_class = "user_input"


class InputTooLargeError(ValidationError):
    """Model input budget exceeded; the browser shows the shrink guidance."""

    status = 413
    code = "input_too_large"
    message = "입력이 모델 입력 한도를 초과했습니다. 내용을 줄여 주세요."
    error_class = "user_input_too_large"


class AuthError(AppError):
    status = 401
    code = "invalid_token"
    message = "관리 토큰이 올바르지 않습니다."
    error_class = "auth"


class NotFoundError(AppError):
    status = 404
    code = "not_found"
    message = "요청 기록을 찾을 수 없습니다."
    error_class = "not_found"


class GoneError(AppError):
    status = 410
    code = "expired"
    message = "보관 기한이 지나 결과를 내려받을 수 없습니다."
    error_class = "expired"


class ConflictError(AppError):
    status = 409
    code = "in_progress"
    message = "같은 요청이 처리 중입니다. 잠시 후 다시 조회해 주세요."
    error_class = "in_progress"


class RateLimitError(AppError):
    status = 429
    code = "daily_limit"
    message = "오늘 생성 한도를 모두 사용했습니다."
    error_class = "daily_limit"


class ClientLimitError(RateLimitError):
    """한 브라우저가 하루에 만들 수 있는 수를 넘었다 (2026-12-06)."""

    code = "client_daily_limit"
    message = "이 브라우저에서 오늘 만들 수 있는 폴더 수를 모두 썼습니다."
    error_class = "client_daily_limit"


class IpLimitError(RateLimitError):
    """한 접속 주소에서 하루에 만들 수 있는 수를 넘었다 (2026-12-06)."""

    code = "ip_daily_limit"
    message = "이 네트워크에서 오늘 만들 수 있는 폴더 수를 모두 썼습니다."
    error_class = "ip_daily_limit"


class ModelError(Exception):
    """Transient or malformed model response; triggers the single retry."""

    def __init__(self, message: str, *, error_class: str = "model") -> None:
        super().__init__(message)
        self.error_class = error_class


class DependencyError(AppError):
    """An AWS call this request depends on failed (DynamoDB / S3).

    Kept apart from `AppError` so a dependency outage is never logged as
    "unhandled": the spec asks for storage failures to be recorded as their own
    kind of processing failure.
    """

    status = 503
    code = "dependency_failed"
    message = "일시적인 오류로 요청을 처리하지 못했습니다. 잠시 후 다시 시도해 주세요."
    error_class = "aws_dependency"


class StorageError(AppError):
    """ZIP / input upload or DynamoDB write failed - a processing failure."""

    status = 502
    code = "storage_failed"
    message = "결과 저장에 실패했습니다. 다시 시도해 주세요."
    error_class = "storage"
