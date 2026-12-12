"""Prompt construction and model-output validation.

`PROMPT_VERSION_DEFAULT` is recorded with every version row so a later run can
be traced back to the exact prompt that produced it.
"""

from __future__ import annotations

import json
from typing import Any

from . import errors, presets

PROMPT_VERSION_DEFAULT = "p1"

REQUIRED_FIELDS: dict[str, type | tuple[type, ...]] = {
    "summary": str,
    "mission": str,
    "workflow": list,
    "qualityChecks": list,
    "guardrails": list,
    "outputSpec": str,
    "firstPrompt": str,
}

# Claude 구조화 출력용 스키마. 개수 제한은 parse_model_output 이 따로 검사한다.
OUTPUT_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "mission": {"type": "string"},
        "workflow": {"type": "array", "items": {"type": "string"}},
        "qualityChecks": {"type": "array", "items": {"type": "string"}},
        "guardrails": {"type": "array", "items": {"type": "string"}},
        "outputSpec": {"type": "string"},
        "firstPrompt": {"type": "string"},
    },
    "required": list(REQUIRED_FIELDS),
    "additionalProperties": False,
}

SYSTEM_PROMPT = """당신은 AI 에이전트에게 줄 작업 지침을 쓰는 편집자다.
사용자의 설문을 읽고, 그 사용자가 자기 PC에서 Claude Code / Codex / Antigravity CLI 에
그대로 붙여 넣을 수 있는 지침을 만든다.

규칙:
- 반드시 JSON 객체 하나만 출력한다. 코드 블록, 설명, 머리말을 쓰지 않는다.
- 키는 summary, mission, workflow, qualityChecks, guardrails, outputSpec, firstPrompt 로 고정한다.
- workflow 는 3~7개, qualityChecks 는 2~5개, guardrails 는 2~5개의 문자열 배열이다.
- 각 문장은 명령형으로 짧게 쓴다. 한 항목은 200자를 넘기지 않는다.
- 설문에 없는 사실을 만들어 내지 않는다. 모르면 "확인이 필요하다"고 쓴다.
- 사용자가 요청한 언어로 쓴다.
- workflow(진행 순서)와 outputSpec(결과 형식)은 사용자가 계획이나 결과물을 요청할 때 쓰는
  참고용이다. "반드시 일정표로 답한다" 처럼 모든 답변에 형식을 강제하는 문장을 쓰지 않는다.
- 사용자가 그냥 질문을 하면 채팅으로 바로 답하는 것이 먼저라는 전제로 쓴다. 파일을 만들라고
  지시하는 문장은 사용자가 결과물을 요청한 경우로 한정한다.

출력 형식:
{"summary":"...","mission":"...","workflow":["..."],"qualityChecks":["..."],
 "guardrails":["..."],"outputSpec":"...","firstPrompt":"..."}"""


def _reference_block(survey: dict[str, Any]) -> str:
    refs = survey.get("references") or []
    if not refs:
        return "없음"
    parts = []
    for ref in refs:
        # X-5: 글자가 아닌 자료(그림 등)는 넣을 글이 없다. 이름만 알려 준다.
        body = ref.get("text") or "(글자가 아닌 자료입니다. 폴더 안의 원본을 보세요.)"
        parts.append(f"--- 파일: {ref['fileName']} ---\n{body}")
    return "\n".join(parts)


def build_user_prompt(survey: dict[str, Any]) -> str:
    preset = presets.purpose(survey["purpose"])
    tool_labels = ", ".join(presets.tool_name(t) for t in survey["tools"])
    return f"""[설문]
1. 용도: {preset['label']} (초점: {preset['focus']})
2. 구체적 작업: {survey['task']}
3. 사용자 수준: {presets.LEVELS[survey['level']]}
4. 결과 형태: {presets.OUTPUT_FORMATS[survey['outputFormat']]}
5. 말투 · 언어: {presets.LANGUAGES[survey['tone']['language']]} / {presets.STYLES[survey['tone']['style']]}
6. 준수사항: {survey['constraints']}
7. 사용할 도구: {tool_labels}

[이 용도의 기본 진행 방식 - 사용자가 계획을 요청할 때 쓰는 참고용. 설문에 맞게 고쳐 쓴다]
{chr(10).join('- ' + s for s in preset['default_steps'])}

[이 용도에서 지켜야 할 것]
{chr(10).join('- ' + s for s in preset['guardrails'])}

[사용자가 올린 참고 자료]
{_reference_block(survey)}

위 설문에 맞춘 지침을 JSON 한 개로 출력하라."""


def build_messages(survey: dict[str, Any]) -> tuple[str, str]:
    return SYSTEM_PROMPT, build_user_prompt(survey)


def full_input_text(survey: dict[str, Any]) -> str:
    system, user = build_messages(survey)
    return f"{system}\n{user}"


def _clean_list(values: Any, *, field: str, low: int, high: int) -> list[str]:
    items = [v.strip() for v in values if isinstance(v, str) and v.strip()]
    if not low <= len(items) <= high:
        raise errors.ModelError(
            f"field {field} had {len(items)} items", error_class="model_format"
        )
    return [item[:400] for item in items]


def parse_model_output(raw_text: str) -> dict[str, Any]:
    """Validate the model's JSON, its required fields and their types."""
    text = (raw_text or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
        text = text.strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise errors.ModelError("model output was not JSON", error_class="model_format")
    try:
        data = json.loads(text[start : end + 1])
    except json.JSONDecodeError as exc:
        raise errors.ModelError("model output was not valid JSON", error_class="model_format") from exc
    if not isinstance(data, dict):
        raise errors.ModelError("model output was not an object", error_class="model_format")

    for field, expected in REQUIRED_FIELDS.items():
        if field not in data:
            raise errors.ModelError(f"field {field} missing", error_class="model_format")
        if not isinstance(data[field], expected):
            raise errors.ModelError(f"field {field} had wrong type", error_class="model_format")

    result = {
        "summary": data["summary"].strip()[:600],
        "mission": data["mission"].strip()[:1200],
        "workflow": _clean_list(data["workflow"], field="workflow", low=3, high=7),
        "qualityChecks": _clean_list(data["qualityChecks"], field="qualityChecks", low=2, high=5),
        "guardrails": _clean_list(data["guardrails"], field="guardrails", low=2, high=5),
        "outputSpec": data["outputSpec"].strip()[:1200],
        "firstPrompt": data["firstPrompt"].strip()[:1500],
    }
    for field in ("summary", "mission", "outputSpec", "firstPrompt"):
        if not result[field]:
            raise errors.ModelError(f"field {field} was empty", error_class="model_format")
    return result
