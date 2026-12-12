"""Survey validation.

Every rejection is returned as a list of `{field, message}` entries so the
browser can mark exactly which of the eight answers needs fixing, which is what
the spec means by "잘못된 사용자 입력에는 수정할 항목을 반환한다".
"""

from __future__ import annotations

import re
from typing import Any

from . import errors, extract, presets, tokens

TASK_MIN = 20
TASK_MAX = 500
CONSTRAINTS_MIN = 2
CONSTRAINTS_MAX = 500

# 참고 자료 한도 (X-5). 기본값이고, 실제 값은 Config 에서 온다.
REFERENCE_MAX_COUNT = 10
REFERENCE_MAX_BYTES = 30 * 1024 * 1024
REFERENCE_TOTAL_BYTES = 100 * 1024 * 1024

#: 서버가 만든 업로드ID 모양. 클라이언트가 지어낸 값은 받지 않는다.
UPLOAD_ID_RE = re.compile(r"^[0-9a-f]{32}$")


def size_text(count: int) -> str:
    """바이트 수를 사람이 읽는 말로. 1MB 가 넘으면 MB, 아니면 KB 다."""
    if count >= 1024 * 1024:
        return f"{count // (1024 * 1024)}MB"
    return f"{max(count // 1024, 1)}KB"


def reference_limits(cfg: Any = None) -> dict[str, int]:
    """참고 자료 한도. Config 가 있으면 그 값, 없으면 위의 기본값."""
    if cfg is None:
        return {
            "count": REFERENCE_MAX_COUNT,
            "bytes": REFERENCE_MAX_BYTES,
            "total": REFERENCE_TOTAL_BYTES,
        }
    return {
        "count": int(cfg.reference_max_count),
        "bytes": int(cfg.reference_max_bytes),
        "total": int(cfg.reference_total_bytes),
    }


class FieldErrors:
    def __init__(self) -> None:
        self.items: list[dict[str, str]] = []

    def add(self, field: str, message: str) -> None:
        self.items.append({"field": field, "message": message})

    def raise_if_any(self) -> None:
        if self.items:
            raise errors.ValidationError(
                "설문에서 수정할 항목이 있습니다.", details={"fields": self.items}
            )


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def check_upload_request(payload: Any, limits: dict[str, int]) -> list[dict[str, Any]]:
    """`POST /uploads` 로 온 파일 목록을 검사한다 (X-5).

    브라우저가 S3 로 바로 올리기 전 단계다. 여기서 막아야 할 것:
    실행 파일, 너무 큰 파일, 너무 많은 파일, 합계 초과. 크기는 S3 쪽에서도
    `content-length-range` 로 다시 막는다. 화면과 이 검사는 꾸밀 수 있어서다.
    """
    errs = FieldErrors()
    items = payload.get("files") if isinstance(payload, dict) else None
    if not isinstance(items, list) or not items:
        errs.add("files", "올릴 파일이 없습니다.")
        errs.raise_if_any()

    max_count = limits["count"]
    max_bytes = limits["bytes"]
    total_bytes = limits["total"]

    if len(items) > max_count:
        errs.add("files", f"참고 자료는 최대 {max_count}개까지 올릴 수 있습니다.")
        errs.raise_if_any()

    out: list[dict[str, Any]] = []
    total = 0
    used: set[str] = set()
    for index, raw in enumerate(items):
        field = f"files[{index}]"
        if not isinstance(raw, dict):
            errs.add(field, "파일 항목 형식이 올바르지 않습니다.")
            continue
        name = _text(raw.get("name"))
        if not name:
            errs.add(field, "파일 이름이 없습니다.")
            continue
        if extract.is_blocked_name(name):
            errs.add(field, f"{name}: 실행 파일은 올릴 수 없습니다.")
            continue
        size = raw.get("size")
        if not isinstance(size, int) or size <= 0:
            errs.add(field, f"{name}: 파일 크기를 알 수 없습니다.")
            continue
        if size > max_bytes:
            errs.add(field, f"{name}: 파일 하나는 {size_text(max_bytes)} 이하여야 합니다.")
            continue
        total += size
        safe = tokens.safe_filename(name)
        if safe in used:
            stem, _, suffix = safe.rpartition(".")
            safe = f"{stem}-{index + 1}.{suffix}" if stem else f"{safe}-{index + 1}"
        used.add(safe)
        out.append({"originalName": name, "fileName": safe, "bytes": size})

    if total > total_bytes:
        errs.add("files", f"합계는 {size_text(total_bytes)} 이하여야 합니다.")
    errs.raise_if_any()
    return out


def _decode_reference(raw: Any, index: int, errs: FieldErrors) -> dict[str, Any] | None:
    """설문에 실려 온 참고 자료 한 항목.

    X-5 뒤로 파일 **내용은 오지 않는다.** 업로드ID 와 이름만 온다. 실제 바이트는
    제작 단계에서 S3 의 `uploads/<업로드ID>/` 에서 읽는다. 그래야 API Gateway 의
    요청 크기 제한(약 6MB)에 걸리지 않는다.
    """
    field = f"references[{index}]"
    if not isinstance(raw, dict):
        errs.add(field, "참고 자료 항목 형식이 올바르지 않습니다.")
        return None

    name = _text(raw.get("name"))
    if not name:
        errs.add(field, "파일 이름이 없습니다.")
        return None
    if extract.is_blocked_name(name):
        errs.add(field, f"{name}: 실행 파일은 올릴 수 없습니다.")
        return None

    upload_id = _text(raw.get("uploadId")).lower()
    if not UPLOAD_ID_RE.match(upload_id):
        errs.add(field, f"{name}: 올리기가 끝나지 않았습니다. 다시 올려 주세요.")
        return None

    size = raw.get("bytes")
    if not isinstance(size, int) or size <= 0:
        errs.add(field, f"{name}: 파일 크기를 알 수 없습니다.")
        return None

    return {
        "originalName": name,
        "fileName": tokens.safe_filename(name),
        "uploadId": upload_id,
        "bytes": size,
    }


def validate_survey(payload: Any, limits: dict[str, int] | None = None) -> dict[str, Any]:
    """Validate the eight survey answers and return the normalised survey.

    `limits` 는 참고 자료 한도다 (X-5). 없으면 모듈 기본값을 쓴다.
    """
    limits = limits or reference_limits()
    max_count = limits["count"]
    max_bytes = limits["bytes"]
    max_total = limits["total"]
    errs = FieldErrors()
    if not isinstance(payload, dict):
        raise errors.ValidationError("설문 데이터가 없습니다.")

    # 1. 용도
    purpose = _text(payload.get("purpose"))
    if purpose not in presets.PURPOSES:
        errs.add("purpose", "용도를 목록에서 선택해 주세요.")

    # 2. 구체적 작업
    task = _text(payload.get("task"))
    if len(task) < TASK_MIN:
        errs.add("task", f"구체적 작업을 {TASK_MIN}자 이상 적어 주세요. (현재 {len(task)}자)")
    elif len(task) > TASK_MAX:
        errs.add("task", f"구체적 작업은 {TASK_MAX}자 이하로 적어 주세요. (현재 {len(task)}자)")

    # 3. 사용자 수준
    level = _text(payload.get("level"))
    if level not in presets.LEVELS:
        errs.add("level", "사용자 수준을 선택해 주세요.")

    # 4. 결과 형태
    output_format = _text(payload.get("outputFormat"))
    if output_format not in presets.OUTPUT_FORMATS:
        errs.add("outputFormat", "결과 형태를 선택해 주세요.")

    # 5. 말투 · 언어
    tone_raw = payload.get("tone")
    tone_raw = tone_raw if isinstance(tone_raw, dict) else {}
    language = _text(tone_raw.get("language"))
    style = _text(tone_raw.get("style"))
    if language not in presets.LANGUAGES:
        errs.add("tone.language", "언어를 선택해 주세요.")
    if style not in presets.STYLES:
        errs.add("tone.style", "말투를 선택해 주세요.")

    # 6. 준수사항
    constraints = _text(payload.get("constraints"))
    if len(constraints) < CONSTRAINTS_MIN:
        errs.add("constraints", "준수사항을 적어 주세요. 없으면 '특별한 제약 없음'이라고 적습니다.")
    elif len(constraints) > CONSTRAINTS_MAX:
        errs.add(
            "constraints", f"준수사항은 {CONSTRAINTS_MAX}자 이하로 적어 주세요. (현재 {len(constraints)}자)"
        )

    # 7. 선택 참고 자료
    raw_references = payload.get("references") or []
    references: list[dict[str, Any]] = []
    if not isinstance(raw_references, list):
        errs.add("references", "참고 자료 형식이 올바르지 않습니다.")
    elif len(raw_references) > max_count:
        errs.add("references", f"참고 자료는 최대 {max_count}개까지 올릴 수 있습니다.")
    else:
        used_names: set[str] = set()
        used_uploads: set[tuple[str, str]] = set()
        total_bytes = 0
        for index, raw in enumerate(raw_references):
            item = _decode_reference(raw, index, errs)
            if item is None:
                continue
            if item["bytes"] > max_bytes:
                errs.add(
                    f"references[{index}]",
                    f"{item['originalName']}: 파일 하나는 "
                    f"{size_text(max_bytes)} 이하여야 합니다.",
                )
                continue
            # 같은 파일을 두 번 적어 개수를 부풀리지 못하게 한다.
            #
            # 여기서 "같은 파일" 은 **S3 의 같은 자리**, 곧 업로드ID 와 저장용
            # 이름이 둘 다 같은 경우뿐이다. 설문에는 내용이 실려 오지 않으므로
            # 이 단계에서 내용이 같은지는 알 수 없다. 그 판정은 바이트를 읽는
            # 제작 단계(`references.prepare`)가 한다.
            #
            # 거절하지 않고 **조용히 한 개만 남긴다.** 사용자가 실수로 같은 파일을
            # 두 번 고른 것 때문에 폴더를 못 만들 이유가 없다.
            slot = (item["uploadId"], item["fileName"])
            if slot in used_uploads:
                continue
            used_uploads.add(slot)
            total_bytes += item["bytes"]
            name = item["fileName"]
            if name in used_names:
                stem, _, suffix = name.rpartition(".")
                name = f"{stem}-{index + 1}.{suffix}" if stem else f"{name}-{index + 1}"
                item["fileName"] = name
            used_names.add(name)
            references.append(item)
        if total_bytes > max_total:
            errs.add(
                "references",
                f"참고 자료 합계는 {size_text(max_total)} 이하여야 합니다.",
            )

    # 8. 선택 도구
    raw_tools = payload.get("tools") or []
    selected_tools: list[str] = []
    if not isinstance(raw_tools, list):
        errs.add("tools", "도구 형식이 올바르지 않습니다.")
    else:
        for value in raw_tools:
            key = _text(value)
            if key in presets.TOOLS and key not in selected_tools:
                selected_tools.append(key)
        unknown = [v for v in raw_tools if _text(v) not in presets.TOOLS]
        if unknown:
            errs.add("tools", "지원하지 않는 도구가 포함되어 있습니다.")
        elif not selected_tools:
            errs.add("tools", "Claude Code · Codex · Gemini CLI 중 하나 이상 선택해 주세요.")

    errs.raise_if_any()

    # keep the tool order stable so the same survey renders the same ZIP
    selected_tools.sort(key=lambda key: list(presets.TOOLS).index(key))
    return {
        "purpose": purpose,
        "task": task,
        "level": level,
        "outputFormat": output_format,
        "tone": {"language": language, "style": style},
        "constraints": constraints,
        "references": references,
        "tools": selected_tools,
    }


def check_input_budget(prompt_text: str, survey: dict[str, Any], max_tokens: int) -> int:
    """Raise `InputTooLargeError` with shrink guidance when over budget."""
    estimated = tokens.estimate_tokens(prompt_text)
    if estimated <= max_tokens:
        return estimated

    reference_tokens = sum(
        tokens.estimate_tokens(r.get("text") or "") for r in survey.get("references", [])
    )
    hints: list[str] = []
    if reference_tokens > 0:
        hints.append(
            f"참고 자료가 약 {reference_tokens}토큰을 차지합니다. 필요한 부분만 남기거나 파일 수를 줄여 주세요."
        )
    if tokens.estimate_tokens(survey.get("task", "")) > 400:
        hints.append("구체적 작업 설명을 더 짧게 정리해 주세요.")
    if tokens.estimate_tokens(survey.get("constraints", "")) > 300:
        hints.append("준수사항을 핵심 항목만 남겨 주세요.")
    if not hints:
        hints.append("설문 내용을 줄여 주세요.")

    raise errors.InputTooLargeError(
        f"모델 입력이 약 {estimated}토큰으로 한도 {max_tokens}토큰을 넘었습니다.",
        details={
            "estimatedTokens": estimated,
            "maxTokens": max_tokens,
            "referenceTokens": reference_tokens,
            "hints": hints,
        },
    )
