"""S3 access. Every key is derived here, never taken from the client.

Key layout (the IAM policies in template.yaml match these prefixes exactly):

    requests/<requestId>/v<00001>/input.json       <- PutObject only (never read back)
    requests/<requestId>/v<00001>/agent-folder.zip <- PutObject + GetObject
"""

from __future__ import annotations

import json
import re
from typing import Any

import boto3
from botocore.config import Config as BotoConfig

from . import errors, obs
from .config import Config
from .packaging import zip_file_name

ZIP_BASENAME = "agent-folder.zip"
INPUT_BASENAME = "input.json"
#: 사용자가 올린 참고 자료가 머무는 곳 (X-5). 수명 규칙은 requests/ 와 같다.
UPLOAD_PREFIX = "uploads"

_REQUEST_ID_RE = re.compile(r"^[0-9a-f]{8,64}$")
_UPLOAD_ID_RE = re.compile(r"^[0-9a-f]{32}$")


def _client():
    """S3 client that signs download URLs against the *regional* endpoint.

    `addressing_style="virtual"` is load-bearing. Without it botocore builds the
    legacy global host `<bucket>.s3.amazonaws.com`, which S3 treats as us-east-1
    and then rejects a SigV4 signature scoped to another region:

        AuthorizationQueryParametersError: the region 'ap-northeast-2' is wrong;
        expecting 'us-east-1'

    Every presigned download link breaks that way, so the style is pinned here.
    """
    return boto3.client(
        "s3",
        config=BotoConfig(
            connect_timeout=2,
            read_timeout=6,
            retries={"max_attempts": 3, "mode": "standard"},
            signature_version="s3v4",
            s3={"addressing_style": "virtual"},
        ),
    )


def version_prefix(request_id: str, version: int) -> str:
    if not _REQUEST_ID_RE.match(request_id or ""):
        # A malformed id can only come from a client, so it never reaches a key.
        raise errors.NotFoundError()
    if not isinstance(version, int) or version < 1 or version > 99999:
        raise errors.NotFoundError()
    return f"requests/{request_id}/v{version:05d}"


def zip_key(request_id: str, version: int) -> str:
    return f"{version_prefix(request_id, version)}/{ZIP_BASENAME}"


def input_key(request_id: str, version: int) -> str:
    return f"{version_prefix(request_id, version)}/{INPUT_BASENAME}"


def upload_key(upload_id: str, file_name: str) -> str:
    """`uploads/<업로드ID>/<저장용 이름>`.

    업로드ID 는 서버가 만든 32자리 16진수만 받는다. 파일 이름은 이미
    `tokens.safe_filename` 을 거친 값이어야 한다. 둘 다 확인해야 클라이언트가
    보낸 값으로 남의 키를 가리킬 수 없다.
    """
    if not _UPLOAD_ID_RE.match(upload_id or ""):
        raise errors.NotFoundError()
    safe = str(file_name or "")
    if not safe or "/" in safe or "\\" in safe or safe.startswith("."):
        raise errors.NotFoundError()
    return f"{UPLOAD_PREFIX}/{upload_id}/{safe}"


def is_allowed_zip_key(key: str) -> bool:
    """Guard used before signing: the key must be one this service writes."""
    return bool(re.match(r"^requests/[0-9a-f]{8,64}/v\d{5}/" + re.escape(ZIP_BASENAME) + r"$", key or ""))


class ObjectStore:
    def __init__(self, cfg: Config, *, client: Any = None) -> None:
        self.cfg = cfg
        self._client = client or _client()

    def put_input(self, request_id: str, version: int, snapshot: dict[str, Any]) -> str:
        key = input_key(request_id, version)
        body = json.dumps(snapshot, ensure_ascii=False).encode("utf-8")
        try:
            self._client.put_object(
                Bucket=self.cfg.data_bucket,
                Key=key,
                Body=body,
                ContentType="application/json; charset=utf-8",
                ServerSideEncryption="AES256",
            )
        except Exception as exc:  # noqa: BLE001
            obs.log_error("put_input_failed", requestId=request_id, version=version)
            raise errors.StorageError() from exc
        return key

    def get_input(self, request_id: str, version: int) -> dict[str, Any]:
        """접수 단계가 저장해 둔 설문을 읽는다. 제작 단계에서 쓴다.

        설문을 SQS 메시지에 싣지 않는 이유와 같다. 원문은 비공개 S3 에만 둔다.
        """
        key = input_key(request_id, version)
        try:
            got = self._client.get_object(Bucket=self.cfg.data_bucket, Key=key)
            raw = got["Body"].read()
        except Exception as exc:  # noqa: BLE001
            obs.log_error("get_input_failed", requestId=request_id, version=version)
            raise errors.StorageError("저장된 설문을 읽지 못했습니다.") from exc
        return json.loads(raw.decode("utf-8"))

    def put_zip(self, request_id: str, version: int, data: bytes) -> str:
        key = zip_key(request_id, version)
        try:
            self._client.put_object(
                Bucket=self.cfg.data_bucket,
                Key=key,
                Body=data,
                ContentType="application/zip",
                ServerSideEncryption="AES256",
            )
        except Exception as exc:  # noqa: BLE001
            obs.log_error("put_zip_failed", requestId=request_id, version=version)
            raise errors.StorageError() from exc
        return key

    def presign_upload(self, upload_id: str, file_name: str, max_bytes: int) -> dict[str, Any]:
        """브라우저가 S3 로 바로 올릴 수 있는 주소를 만든다 (X-5).

        크기 조건(`content-length-range`)을 서명 안에 넣는다. 화면에서 크기를
        검사해도 요청은 꾸밀 수 있으므로, S3 가 직접 거절하게 한다.
        """
        key = upload_key(upload_id, file_name)
        try:
            post = self._client.generate_presigned_post(
                Bucket=self.cfg.data_bucket,
                Key=key,
                Fields={"key": key},
                Conditions=[
                    {"key": key},
                    ["content-length-range", 1, int(max_bytes)],
                ],
                ExpiresIn=int(self.cfg.upload_url_ttl),
            )
        except Exception as exc:  # noqa: BLE001
            obs.log_error("presign_upload_failed", errorClass=type(exc).__name__)
            raise errors.StorageError("업로드 주소를 만들지 못했습니다.") from exc
        return {"url": post["url"], "fields": post["fields"], "key": key}

    def get_upload(self, upload_id: str, file_name: str) -> bytes:
        """올라온 참고 자료 원본을 읽는다. 없으면 NotFound."""
        key = upload_key(upload_id, file_name)
        try:
            body = self._client.get_object(Bucket=self.cfg.data_bucket, Key=key)["Body"]
            return body.read()
        except Exception as exc:  # noqa: BLE001
            name = type(exc).__name__
            if "NoSuchKey" in name or "404" in str(exc):
                raise errors.NotFoundError() from exc
            obs.log_error("get_upload_failed", errorClass=name)
            raise errors.StorageError("올린 파일을 읽지 못했습니다.") from exc

    def presign_zip(self, request_id: str, version: int, key: str) -> dict[str, Any]:
        """Sign only a key this service recorded for this request and version."""
        expected = zip_key(request_id, version)
        if key != expected or not is_allowed_zip_key(key):
            obs.log_error("presign_key_rejected", requestId=request_id, version=version)
            raise errors.NotFoundError()
        download_name = zip_file_name(request_id, version)
        url = self._client.generate_presigned_url(
            "get_object",
            Params={
                "Bucket": self.cfg.data_bucket,
                "Key": key,
                "ResponseContentDisposition": f'attachment; filename="{download_name}"',
            },
            ExpiresIn=self.cfg.download_url_ttl,
        )
        return {
            "url": url,
            "expiresInSeconds": self.cfg.download_url_ttl,
            "fileName": download_name,
        }
