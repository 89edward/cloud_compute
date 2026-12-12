"""ZIP building.

Entries are written with a fixed timestamp and sorted paths so the same survey
produces byte-identical bytes, which makes the packaging test exact.
"""

from __future__ import annotations

import io
import zipfile
from typing import Any

FIXED_TIMESTAMP = (2026, 1, 1, 0, 0, 0)
#: 참고 자료 원본이 들어가면서 커졌다 (X-5). 합계 100MB 를 압축한 뒤의 여유값이다.
MAX_ZIP_BYTES = 120 * 1024 * 1024


def build_zip(files: dict[str, str | bytes]) -> bytes:
    """경로 → 내용. 내용은 글(str) 이거나 원본 바이트(bytes) 다.

    X-5 뒤로 `references/` 에는 사용자가 올린 원본 파일이 그대로 들어간다.
    PDF · 한글 · 그림은 글자가 아니므로 bytes 로 받는다.
    """
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(files):
            info = zipfile.ZipInfo(path, date_time=FIXED_TIMESTAMP)
            info.external_attr = 0o644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            body = files[path]
            archive.writestr(info, body if isinstance(body, bytes) else body.encode("utf-8"))
    data = buffer.getvalue()
    if len(data) > MAX_ZIP_BYTES:
        raise ValueError(f"zip was {len(data)} bytes, over the {MAX_ZIP_BYTES} byte limit")
    return data


def zip_file_name(request_id: str, version: int) -> str:
    """Name the browser sees when the signed URL is opened."""
    return f"agent-folder-{request_id}-v{version}.zip"


def list_zip(data: bytes) -> list[str]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return sorted(archive.namelist())


def read_from_zip(data: bytes, path: str) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return archive.read(path).decode("utf-8")


def read_bytes_from_zip(data: bytes, path: str) -> bytes:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return archive.read(path)


def input_snapshot(survey: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
    """What is stored as the version's input JSON in S3.

    Reference files keep their text (they are the user's own material and are
    needed to rebuild a version), but nothing here is ever logged.

    X-5: 원본 바이트는 여기에 넣지 않는다. S3 의 `uploads/<업로드ID>/` 에 이미
    있고, 그 ID 가 설문에 적혀 있다. 같은 바이트를 두 번 저장하지 않는다.
    """
    return {
        "requestId": meta.get("requestId"),
        "version": meta.get("version"),
        "createdAt": meta.get("createdAt"),
        "modelId": meta.get("modelId"),
        "promptVersion": meta.get("promptVersion"),
        "mode": meta.get("mode"),
        "survey": survey,
    }
