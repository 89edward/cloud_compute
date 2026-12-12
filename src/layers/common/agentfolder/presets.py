"""Per-purpose presets and the enumerations the survey is validated against.

The browser renders its selects from the same values (web/options.js), so a
change here must be mirrored there; `tests/test_validation.py` guards the pair.
"""

from __future__ import annotations

from typing import Any

# 설문에 보이는 이름은 평소 쓰는 구독 서비스 이름("Claude")으로, 문서와 표에서는
# 실제 프로그램 이름("Claude Code")으로 부른다. 둘을 섞어 쓰면 일반 구독자가 자기와
# 무관한 개발자 도구로 오해한다.
#
# gemini-cli 키는 과거 데이터와 맞추려고 그대로 두었다. 구글이 2026-06-18 부터
# 개인 구독자(Free · Pro · Ultra)에게 Gemini CLI 서비스를 끊었기 때문에, 표시 이름과
# 실행 명령은 후속 도구인 Antigravity CLI(`agy`) 기준이다.
TOOLS: dict[str, dict[str, str]] = {
    "claude-code": {
        "label": "Claude (Claude Code로 연결)",
        "tool": "Claude Code",
        "file": "CLAUDE.md",
        "command": "claude",
    },
    "codex": {
        "label": "ChatGPT (Codex로 연결)",
        "tool": "Codex",
        "file": "AGENTS.md",
        "command": "codex",
    },
    "gemini-cli": {
        "label": "Gemini (Antigravity CLI로 연결)",
        "tool": "Antigravity CLI",
        "file": "GEMINI.md",
        "command": "agy",
    },
}

LEVELS: dict[str, str] = {
    "beginner": "입문 - 용어 설명과 단계별 안내가 필요하다",
    "intermediate": "중급 - 핵심만 간결하게, 근거는 요청 시 제시한다",
    "advanced": "숙련 - 결론과 트레이드오프 중심으로 답한다",
}

OUTPUT_FORMATS: dict[str, str] = {
    "study_plan": "일정표 형태의 학습 계획",
    "summary": "요약 문서",
    "checklist": "체크리스트",
    "qa_set": "예상 문제와 해설",
    "draft": "초안 문서",
    "report": "보고서",
    "code": "코드와 설명",
}

LANGUAGES: dict[str, str] = {"ko": "한국어", "en": "English"}

STYLES: dict[str, str] = {
    "formal": "격식 있는 문어체",
    "friendly": "친근한 구어체",
    "concise": "군더더기 없는 단문",
}

PURPOSES: dict[str, dict[str, Any]] = {
    "exam_prep": {
        "label": "시험 준비",
        "focus": "범위 쪼개기, 회독 계획, 약점 복습 루프",
        "default_steps": [
            "시험 범위를 주차/일자 단위로 나누고 남은 기간에 맞춘 회독 계획을 세운다",
            "각 단위마다 핵심 개념 요약 → 예상 문제 → 오답 정리 순서로 진행한다",
            "맞춘 문제보다 틀린 문제를 먼저 다시 꺼내 복습한다",
        ],
        "guardrails": [
            "추측한 출제 범위를 사실처럼 쓰지 않는다. 근거가 없으면 확인이 필요하다고 적는다",
            "요약에서 원문 표현을 그대로 길게 옮기지 않는다",
        ],
    },
    "research": {
        "label": "자료 조사",
        "focus": "출처 확인, 상충 정보 비교, 인용 관리",
        "default_steps": [
            "질문을 하위 질문으로 나누고 각각 어떤 자료로 답할지 먼저 적는다",
            "자료마다 출처와 날짜를 남기고 상충되는 내용은 나란히 비교한다",
            "확인된 사실과 추정을 문서에서 구분해 표시한다",
        ],
        "guardrails": [
            "출처를 찾지 못한 수치나 인용은 쓰지 않는다",
            "번역한 문장은 원문 표현을 함께 남긴다",
        ],
    },
    "writing": {
        "label": "문서 작성",
        "focus": "구조 먼저, 문장은 나중, 분량 관리",
        "default_steps": [
            "목차와 각 절의 핵심 문장을 먼저 합의한 뒤 본문을 쓴다",
            "한 절을 쓸 때마다 길이와 말투가 요구사항에 맞는지 확인한다",
            "고친 이유를 짧게 남겨 다음 수정 때 되돌아가지 않게 한다",
        ],
        "guardrails": [
            "요구된 분량과 형식을 임의로 바꾸지 않는다",
            "사실 주장에는 출처를 붙이거나 확인이 필요하다고 표시한다",
        ],
    },
    "coding": {
        "label": "개발 작업",
        "focus": "재현 가능한 변경, 작은 단위 검증",
        "default_steps": [
            "변경 전에 실행 명령과 테스트 방법을 먼저 확인한다",
            "한 번에 한 가지만 바꾸고 바꿀 때마다 실행해 확인한다",
            "실패한 출력은 요약하지 말고 그대로 남긴다",
        ],
        "guardrails": [
            "확인하지 않은 동작을 됐다고 보고하지 않는다",
            "요청 범위를 넘는 리팩터링을 끼워 넣지 않는다",
        ],
    },
    "data": {
        "label": "데이터 분석",
        "focus": "데이터 정의 확인, 가정 명시, 재현",
        "default_steps": [
            "열 정의와 결측·이상치 처리 방식을 먼저 정리한다",
            "집계 단위와 기간을 명시하고 같은 결과를 다시 뽑을 수 있게 과정을 남긴다",
            "수치는 산출식과 함께 제시한다",
        ],
        "guardrails": [
            "원인을 단정하지 않고 상관과 인과를 구분한다",
            "표본 수가 작으면 그 사실을 함께 적는다",
        ],
    },
    "planning": {
        "label": "기획 · 일정 관리",
        "focus": "목표에서 역산한 일정, 책임자와 다음 행동",
        "default_steps": [
            "완료 조건을 먼저 정의하고 그 조건에서 역산해 일정을 만든다",
            "각 항목에 담당과 마감, 선행 조건을 적는다",
            "막힌 항목은 숨기지 않고 상태를 표시한다",
        ],
        "guardrails": [
            "결정되지 않은 사항을 결정된 것처럼 적지 않는다",
            "일정이 불가능하면 축소안을 함께 제시한다",
        ],
    },
    "other": {
        "label": "기타",
        "focus": "요구사항 확인 후 작업",
        "default_steps": [
            "요청을 다시 한 문장으로 정리해 확인받은 뒤 시작한다",
            "중간 산출물을 짧게 보여 주고 방향을 맞춘다",
        ],
        "guardrails": ["요구사항이 불분명하면 추측하지 말고 묻는다"],
    },
}


def purpose(key: str) -> dict[str, Any]:
    return PURPOSES.get(key, PURPOSES["other"])


def tool_file(key: str) -> str:
    return TOOLS[key]["file"]


def tool_name(key: str) -> str:
    """문서·표에 쓰는 프로그램 이름. 설문 선택지 이름(label)과 다르다."""
    return TOOLS[key]["tool"]


def ordered_tools(selected: list[str]) -> list[str]:
    """고른 도구를 앞에, 나머지를 뒤에. 세 도구 파일은 언제나 모두 만든다.

    워크스페이스에는 세 도구 버튼이 다 있어서, 설문에서 고르지 않은 도구로
    바꿨을 때 지침 파일이 없으면 그 도구는 아무 맥락 없이 시작한다.
    """
    chosen = [t for t in selected if t in TOOLS]
    return chosen + [t for t in TOOLS if t not in chosen]


def options_payload() -> dict[str, Any]:
    """Shape consumed by the browser and by the README option table."""
    return {
        "purposes": {k: v["label"] for k, v in PURPOSES.items()},
        "levels": LEVELS,
        "outputFormats": OUTPUT_FORMATS,
        "languages": LANGUAGES,
        "styles": STYLES,
        "tools": {k: v["label"] for k, v in TOOLS.items()},
    }
