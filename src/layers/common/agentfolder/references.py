"""올린 참고 자료를 S3 에서 읽어 ZIP 에 넣을 모양으로 바꾼다 (X-5).

설문에는 파일 이름과 업로드ID 만 들어 있다. 실제 바이트는 `uploads/<업로드ID>/`
에 있다. 이 파일이 하는 일은 셋이다.

1. 바이트를 읽는다. 읽다가 실패해도 폴더 만들기는 계속한다 (그 자료만 빠진다).
2. 형식을 **내용으로** 알아낸다. 확장자는 믿지 않는다.
3. PDF · 워드 · 파워포인트 · 엑셀 · 한글은 글자본(`<이름>.md`)을 함께 만든다.
   AI 가 원본을 쪽마다 그림으로 읽지 않도록 하려는 것이다 (X-1 과 같은 이유).

로그에는 **개수 · 바이트 · 형식별 개수만** 남긴다. 파일 이름도 내용도 남기지
않는다. 사용자가 올린 자료는 사용자 것이고, AWS 기록에 남을 이유가 없다.
"""

from __future__ import annotations

import hashlib
from typing import Any

from . import errors, extract, obs, objects

#: AI 프롬프트에 넣는 참고 자료의 토큰 상한.
#:
#: 원본이 100MB 라도 프롬프트에 100MB 를 넣을 수는 없다. 넘치면 앞부분만 쓴다.
#: 넉넉히 줄 이유도 없다. AWS 의 AI 가 하는 일은 **지침을 쓰는 것**이고, 자료
#: 전체를 읽는 것은 사용자 PC 의 Claude Code 가 한다. 자료는 `references/` 의
#: 원본과 글자본으로 폴더에 그대로 들어가므로, 프롬프트에는 "무슨 자료인지"가
#: 보일 만큼만 넣으면 된다.
PROMPT_TOKEN_BUDGET = 1500

#: 토큰 → 글자 수. 한글은 1토큰이 약 1.5자다. 넘치게 세는 쪽이 안전하다.
CHARS_PER_TOKEN = 3 / 2

#: 글자본을 만들 수 있었던 형식과, 원본이 곧 글자인 형식.
_TEXT_LIKE = {"text"}


def _as_text(data: bytes) -> str:
    """글자 파일 원본을 프롬프트에 쓸 글로 바꾼다. 깨진 바이트는 버린다."""
    return data.decode("utf-8", errors="replace")


def prepare(
    object_store: objects.ObjectStore,
    survey: dict[str, Any],
    *,
    prompt_tokens: int = PROMPT_TOKEN_BUDGET,
) -> tuple[list[dict[str, Any]], int]:
    """설문의 참고 자료 목록 → (내용이 채워진 목록, 중복으로 빠진 개수).

    돌려주는 항목 하나는 이렇게 생겼다::

        {
          "originalName": "보고서.pdf",   # 사용자가 올린 이름
          "fileName": "보고서.pdf",       # ZIP 안에 쓰는 안전한 이름
          "uploadId": "…",
          "bytes": 182344,
          "kind": "pdf",                  # 내용으로 알아낸 형식
          "data": b"%PDF-1.7…",           # references/<fileName> 에 넣을 원본
          "textFile": "# … 글자본\\n…",    # references/<fileName>.md (없으면 None)
          "text": "…",                    # AI 프롬프트에 넣을 글 (없으면 "")
          "note": "…",                    # 사용자에게 보일 안내 (없으면 None)
        }

    실패한 자료는 목록에서 빠진다. 한 자료 때문에 폴더 전체가 안 만들어지면
    안 된다. 내용이 같은 자료도 하나만 남고 빠진다. 그 개수를 함께 돌려준다.
    사용자에게 "같은 파일 N개를 뺐습니다" 라고 알려 주기 위해서다.
    """
    items = survey.get("references") or []
    if not items:
        return [], 0

    out: list[dict[str, Any]] = []
    kinds: dict[str, int] = {}
    total_bytes = 0
    budget_left = max(int(int(prompt_tokens) * CHARS_PER_TOKEN), 0)
    missing = 0
    duplicates = 0
    seen: set[str] = set()

    for item in items:
        try:
            data = object_store.get_upload(item["uploadId"], item["fileName"])
        except errors.AppError:
            # 올리기가 끝나지 않았거나 수명이 지나 지워졌다.
            missing += 1
            continue

        if not data:
            missing += 1
            continue

        # 같은 내용이 두 번 들어왔으면 먼저 온 것만 남긴다.
        #
        # **읽은 바이트로만** 가린다. 이름도 업로드ID 도 보지 않는다. 사용자가
        # 같은 파일을 이름만 바꿔 두 번 올리는 일이 실제로 있다.
        #
        # 못 읽은 자료는 여기까지 오지도 않는다. 그것이 중요하다. 내용이 비어
        # 있는 것끼리 "같다" 고 보면 못 읽은 자료가 전부 중복이 되어 버린다.
        digest = hashlib.sha256(data).hexdigest()
        if digest in seen:
            duplicates += 1
            continue
        seen.add(digest)

        # 실행 파일은 이름을 바꿔서라도 들어올 수 없다. 내용으로 막는다.
        if extract.looks_executable(data):
            missing += 1
            obs.metric("ReferenceRejected", 1, dimensions={"Reason": "executable"})
            continue

        found = extract.extract(item["fileName"], data)
        kind = found["kind"]
        kinds[kind] = kinds.get(kind, 0) + 1
        total_bytes += len(data)

        text_file = found["text"]
        if text_file:
            prompt_text = text_file
        elif kind in _TEXT_LIKE:
            prompt_text = _as_text(data)
        else:
            # 그림 등. AI 는 원본을 직접 본다.
            prompt_text = ""

        # 남은 분량을 넘으면 앞부분만 넣고, 잘렸다고 적는다. 그 안내문까지 합쳐
        # 한도 안에 들어가야 한다. 다음 자료의 몫을 먹으면 안 된다.
        if prompt_text:
            cut_note = "\n" + extract.TRUNCATED_NOTE
            if budget_left <= len(cut_note):
                prompt_text = ""
            elif len(prompt_text) > budget_left:
                prompt_text = prompt_text[: budget_left - len(cut_note)] + cut_note
        budget_left = max(budget_left - len(prompt_text), 0)

        out.append(
            {
                "originalName": item["originalName"],
                "fileName": item["fileName"],
                "uploadId": item["uploadId"],
                "bytes": len(data),
                "kind": kind,
                "data": data,
                "textFile": text_file,
                "text": prompt_text,
                "note": found["note"],
            }
        )

    obs.log(
        "references_prepared",
        referenceCount=len(out),
        referenceMissing=missing,
        referenceDuplicates=duplicates,
        referenceBytes=total_bytes,
        # 형식별 개수. 이름도 내용도 아니다.
        referenceKinds=kinds,
    )
    return out, duplicates


def with_contents(
    object_store: objects.ObjectStore,
    survey: dict[str, Any],
    *,
    prompt_tokens: int = PROMPT_TOKEN_BUDGET,
) -> dict[str, Any]:
    """`prepare` 한 결과를 담은 설문 사본. 원래 설문은 건드리지 않는다.

    원래 설문은 입력 JSON(`input.json`) 으로 S3 에 그대로 저장된다. 거기에 원본
    바이트가 섞이면 같은 자료를 두 번 저장하게 된다.

    `referenceDuplicates` 는 내용이 같아 빠진 자료의 개수다. 결과 화면의 안내에
    쓴다.
    """
    kept, duplicates = prepare(object_store, survey, prompt_tokens=prompt_tokens)
    return {
        **survey,
        "references": kept,
        "referenceDuplicates": duplicates,
    }
