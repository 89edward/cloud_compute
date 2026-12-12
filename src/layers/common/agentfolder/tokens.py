"""Request ids, management tokens, hashing and the input token estimate."""

from __future__ import annotations

import hashlib
import hmac
import math
import re
import secrets
import unicodedata

REQUEST_ID_BYTES = 9  # 72 bits -> 18 hex chars
TOKEN_BYTES = 32


def new_request_id() -> str:
    return secrets.token_hex(REQUEST_ID_BYTES)


def new_management_token() -> str:
    """URL-safe, but the token is only ever sent in an Authorization header."""
    return secrets.token_urlsafe(TOKEN_BYTES)


def hash_token(token: str) -> str:
    """DynamoDB stores only this digest, never the token itself."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def token_matches(token: str, stored_hash: str) -> bool:
    return hmac.compare_digest(hash_token(token), stored_hash or "")


_IDEMPOTENCY_RE = re.compile(r"^[A-Za-z0-9_-]{16,128}$")


def valid_idempotency_key(key: str) -> bool:
    return bool(key and _IDEMPOTENCY_RE.match(key))


def estimate_tokens(text: str) -> int:
    """Conservative tokenizer-free estimate of model input size.

    Latin text is roughly 4 characters per token; Korean and other
    non-ASCII scripts sit closer to 1.5 characters per token. Over-estimating
    is the safe direction: it rejects a borderline survey before it is billed.
    """
    if not text:
        return 0
    ascii_chars = 0
    wide_chars = 0
    for ch in text:
        if ord(ch) < 128:
            ascii_chars += 1
        else:
            wide_chars += 1
    return math.ceil(ascii_chars / 4) + math.ceil(wide_chars / 1.5)


_UNSAFE_NAME = re.compile(r"[^A-Za-z0-9._가-힣-]+")
_SUFFIX_RE = re.compile(r"^[a-z0-9]{1,8}$")


def safe_filename(name: str, *, fallback: str = "reference") -> str:
    """Make a user-supplied reference filename safe to write inside the ZIP.

    Strips directories, control characters and leading dots, normalises Unicode
    and keeps the extension. The server decides the final path, so the result is
    always a bare filename.

    X-5 뒤로 확장자는 `.md` · `.txt` 만이 아니다. PDF · 워드 · 한글 · 그림도
    받는다. 그래서 "글자·숫자 8자 이내" 인 확장자는 그대로 둔다. 확장자가 아예
    없거나 이상하면 `.txt` 로 둔다. 실행 파일 확장자는 여기까지 오기 전에
    `extract.is_blocked_name` 이 막는다.
    """
    name = unicodedata.normalize("NFC", name or "")
    name = name.replace("\\", "/").split("/")[-1]
    name = "".join(ch for ch in name if ch.isprintable())
    stem, _, suffix = name.rpartition(".")
    suffix = suffix.lower()
    if not stem or not _SUFFIX_RE.match(suffix):
        stem, suffix = name, "txt"
    stem = _UNSAFE_NAME.sub("_", stem).strip("._- ")
    if not stem:
        stem = fallback
    return f"{stem[:60]}.{suffix}"
