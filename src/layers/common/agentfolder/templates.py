"""The team-authored templates that turn instructions into the ZIP's files.

The same renderer is used for AI output and for the fallback instructions, so a
fallback folder has the same structure as an AI one - only `mode` differs.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import presets

BRIDGE_DIR = Path(__file__).resolve().parent / "bridge"
BRIDGE_PREFIX = "acp-term"
ORIGIN_PLACEHOLDER = "__ALLOWED_ORIGINS__"
WORKSPACE_PLACEHOLDER = "__WORKSPACE_URL__"
# 사이트가 내려주는 워크스페이스 화면의 경로 (U-1).
WORKSPACE_PATH = "/workspace"


def bridge_files(allowed_origins: list[str]) -> dict[str, str]:
    """로컬 브릿지(acp-term) 파일. 허용 출처와 사이트 주소를 채워 넣는다.

    브릿지는 사용자 PC에서 셸을 여는 프로그램이라, 어느 사이트에서 오는 연결을
    받을지 생성 시점에 못박아 둔다. 사용자가 직접 고칠 일이 없게 하기 위함이다.

    워크스페이스 화면은 폴더가 아니라 사이트가 내려준다(U-1). start.cmd 가 열어야
    할 주소도 같은 이유로 생성 시점에 적어 둔다.
    """
    origins = [o for o in allowed_origins if o] or ["http://localhost:5174"]
    workspace_url = origins[0].rstrip("/") + WORKSPACE_PATH
    files: dict[str, str] = {}
    for path in sorted(BRIDGE_DIR.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(BRIDGE_DIR).as_posix()
        # newline="" 가 없으면 파이썬이 CRLF 를 LF 로 바꿔 읽는다. start.cmd 는 CRLF 라야
        # 한국어 Windows cmd 에서 goto 라벨과 괄호 블록이 깨지지 않는다.
        with path.open(encoding="utf-8", newline="") as handle:
            text = handle.read()
        if path.name == "server.js":
            text = text.replace(ORIGIN_PLACEHOLDER, json.dumps(origins, ensure_ascii=False))
        if path.name == "start.cmd":
            text = text.replace(WORKSPACE_PLACEHOLDER, workspace_url)
        files[f"{BRIDGE_PREFIX}/{relative}"] = text
    return files

GUIDE_FILE = "GUIDE.md"
SESSION_FILE = "SESSION.md"
REFERENCE_DIR = "references"

SAVE_RULE = (
    '사용자가 "저장"이라고 말하면 ' + SESSION_FILE + " 의 네 항목(목표 · 결정 · 진행 상황 · 다음 할 일)을 "
    "지금 상태로 갱신하고, 무엇을 적었는지 한 줄로 알린다. 작업에 쓴 참고 자료가 있으면 "
    "그 경로(`" + REFERENCE_DIR + "/...`)를 결정 또는 진행 상황에 함께 적는다."
)

# GUIDE.md 맨 앞에 박아 두는 고정 문구. AI가 쓰는 부분이 아니다.
#
# 실제 사용 기록에서, 이 절이 없으면 아래 "진행 순서"와 "결과 형식"이 모든 요청에
# 강제로 적용됐다. "포인터 개념을 알려 달라"는 질문에 7일 일정표와 286줄짜리 파일이
# 돌아왔고, 사용자가 같은 요청을 다시 해야 했다. 지침을 지우는 대신 적용 조건을
# 못박는다.
CONVERSATION_RULES = """## 대화 원칙 (가장 먼저 지킨다)

1. 사용자의 지금 요청이 최우선이다. 질문을 받으면 그 질문에 먼저, 채팅으로 바로 답한다.
2. 아래 "진행 순서"는 사용자가 처음부터 계획을 세워 달라고 할 때만 따른다.
3. "결과 형식"은 사용자가 결과물(계획표, 보고서 등)을 만들어 달라고 할 때만 쓴다. 보통 질문은 짧고 분명하게 답한다.
4. 파일은 사용자가 요청하거나 답이 아주 길 때만 만든다. 만들면 채팅에 핵심을 요약하고 파일 이름을 알린다.
5. 정보가 부족하면 꼭 필요한 질문 1~2개만 한다. 나머지는 합리적으로 가정하고, 가정한 내용을 한 줄로 밝힌 뒤 진행한다.
6. 처음 대화에서는 지금 상태(SESSION.md의 다음 할 일)를 한두 줄로 말하고 무엇을 도와줄지 묻는다.
7. `references/` 에 원본과 같은 이름 + `.md` 인 파일(글자본)이 있으면 **그것을 먼저 읽는다.** PDF · 워드 · 한글 · 파워포인트 · 엑셀이 그렇다(`보고서.pdf` → `보고서.pdf.md`). 그림 · 표 · 수식이 빠져 있을 때만 원본을 본다. 원본은 쪽마다 그림으로 읽히는 경우가 있어 훨씬 오래 걸린다. 그림 파일(`.png` 등)은 글자본이 없으니 원본을 본다.
8. SESSION.md 는 사용자가 "저장"이라고 할 때와 AI 를 바꿀 때만 쓴다. 답할 때마다 쓰지 않는다.
9. 결과물은 아래 "결과물 만들기"대로 작업 폴더 안에 파일로 만든다. claude.ai 아티팩트 · 문서 같은 외부 게시 도구는 쓰지 않는다. 사용자가 그런 곳에 올려 달라고 하면 이 폴더에서는 막혀 있다고 한 줄로 알리고, 폴더 안 HTML 로 만들지 묻는다.

## 결과물 만들기

- 사용자가 "아티팩트", "페이지", "시각적으로", "보기 편하게", "정리해서 보여 줘"라고 하면 **`결과물/` 폴더에 HTML 파일 한 개**로 만든다. "md로", "문서로", "글로"라고 할 때만 `.md` 로 만든다.
- HTML 은 파일 하나로 완결한다. CSS · JS 는 파일 안에 넣고, 외부 글꼴 · 라이브러리 · 이미지 주소는 쓰지 않는다.
- 파일은 **한 번에 통째로** 쓴다. 섹션마다 나눠 여러 번 쓰지 않는다.
- 다 만든 뒤 답은 3문장 이내로 한다. 무엇을 만들었는지, 파일 이름, 확인할 점만 쓴다. 내용을 답에 다시 적지 않는다.

**디자인 원칙** (정해진 틀을 쓰지 않는다)

- 먼저 **누가, 어떻게 쓰는 결과물인지** 정한다. 예: 시험 전날 훑어보기, 한 단계씩 따라 하기, 비교해서 고르기. 그 쓰임에 맞게 구성과 배치를 새로 설계한다.
- 읽는 사람의 수준(아래 "사용자 수준")에 맞춘다. 초보자면 용어를 풀고, 그림 · 예시를 먼저 보여 준다.
- 내용에 맞는 표현을 고른다. 순서는 단계로, 비교는 표로, 흐름 · 구조는 상자와 화살표(인라인 SVG 또는 CSS)로, 외울 것은 요약 카드로, 연습은 답 가리기(`<details>`)로.
- 색은 의미가 있을 때만 쓰고, 같은 의미에는 같은 색을 쓴다.
- 첫 화면에서 "무엇이고, 어디부터 보면 되는지"가 보이게 한다.
- 글자는 16px 이상으로 하고, 휴대폰 폭에서도 깨지지 않게 한다.

**예시를 받았을 때**

- 예시는 원하는 수준과 분위기의 참고로만 쓴다. 구성 · 배치 · 색 · 문구를 그대로 옮기지 않고 지금 내용에 맞게 새로 설계한다.
- 사용자가 "똑같이", "이 디자인 그대로"라고 할 때만 따른다.
- 답에 **예시에서 가져온 점과 새로 정한 점**을 한 줄로 적는다."""


def _bullets(items: list[str]) -> str:
    return "\n".join(f"- {item}" for item in items) if items else "- (없음)"


def _numbered(items: list[str]) -> str:
    return "\n".join(f"{i}. {item}" for i, item in enumerate(items, 1)) if items else "1. (없음)"


def fallback_instructions(survey: dict[str, Any]) -> dict[str, Any]:
    """Default instructions used when the model call cannot be completed."""
    preset = presets.purpose(survey["purpose"])
    level_line = presets.LEVELS[survey["level"]]
    output_line = presets.OUTPUT_FORMATS[survey["outputFormat"]]
    style_line = presets.STYLES[survey["tone"]["style"]]
    language_line = presets.LANGUAGES[survey["tone"]["language"]]

    workflow = list(preset["default_steps"]) + [
        f"결과는 {output_line} 형태로 정리하고, 끝나면 {SESSION_FILE} 를 갱신한다.",
    ]
    return {
        "summary": (
            f"{preset['label']} 용도의 기본 지침입니다. AI 생성에 실패해 팀이 작성한 기본 템플릿으로 만들었습니다."
        ),
        "mission": (
            f"사용자의 목표: {survey['task']}\n"
            f"작업 초점: {preset['focus']}\n"
            f"상대 수준: {level_line}\n"
            f"답변 언어와 말투: {language_line} / {style_line}"
        ),
        "workflow": workflow[:7],
        "qualityChecks": [
            "요청한 결과 형태와 분량을 지켰는지 확인한다.",
            "확인하지 않은 내용을 사실처럼 쓰지 않았는지 확인한다.",
            f"작업이 끝나면 {SESSION_FILE} 의 네 항목이 최신인지 확인한다.",
        ],
        "guardrails": list(preset["guardrails"]) + [f"준수사항: {survey['constraints']}"],
        "outputSpec": f"{output_line} 형태로 {language_line}, {style_line} 로 작성한다.",
        "firstPrompt": (
            f"{GUIDE_FILE} 와 {SESSION_FILE} 를 먼저 읽고, 지금 할 일을 세 줄로 정리해서 보여줘. "
            f"그다음 첫 단계부터 시작해 줘. 목표는 다음과 같아: {survey['task']}"
        ),
    }


def _survey_table(survey: dict[str, Any]) -> str:
    preset = presets.purpose(survey["purpose"])
    tool_labels = ", ".join(presets.tool_name(t) for t in survey["tools"])
    references = survey.get("references") or []
    reference_cell = (
        ", ".join(f"{REFERENCE_DIR}/{r['fileName']}" for r in references) if references else "없음"
    )
    rows = [
        ("용도", preset["label"]),
        ("구체적 작업", survey["task"]),
        ("사용자 수준", presets.LEVELS[survey["level"]]),
        ("결과 형태", presets.OUTPUT_FORMATS[survey["outputFormat"]]),
        (
            "말투 · 언어",
            f"{presets.LANGUAGES[survey['tone']['language']]} / {presets.STYLES[survey['tone']['style']]}",
        ),
        ("준수사항", survey["constraints"]),
        ("참고 자료", reference_cell),
        ("선택한 도구", tool_labels),
    ]
    body = "\n".join("| {} | {} |".format(k, v.replace("|", "/")) for k, v in rows)
    return "| 항목 | 내용 |\n|---|---|\n" + body


def _reference_line(ref: dict[str, Any]) -> str:
    """GUIDE.md 의 참고 자료 한 줄. 글자본이 있으면 그것부터 읽으라고 쓴다."""
    line = f"- `{REFERENCE_DIR}/{ref['fileName']}` (원래 이름: {ref['originalName']})"
    if ref.get("textFile"):
        line += f" · 글자본 `{REFERENCE_DIR}/{ref['fileName']}.md` 를 먼저 읽는다"
    note = ref.get("note")
    if note:
        line += f" · {note}"
    return line


def render_guide(survey: dict[str, Any], instructions: dict[str, Any], meta: dict[str, Any]) -> str:
    references = survey.get("references") or []
    reference_section = (
        "\n".join(_reference_line(r) for r in references) if references else "- 없음"
    )
    mode_line = (
        "AI가 설문에 맞춰 생성한 지침입니다."
        if meta.get("mode") == "ai"
        else "AI 생성에 실패해 팀이 작성한 기본 템플릿으로 만든 지침입니다. 내용을 직접 다듬어 쓰세요."
    )
    return f"""# 공통 작업 지침 (GUIDE.md)

> {mode_line}
> 요청 번호 `{meta.get('requestId', '-')}` · 버전 `{meta.get('version', '-')}` · 생성 방식 `{meta.get('mode', '-')}`
> 생성 시각 `{meta.get('createdAt', '-')}`

{CONVERSATION_RULES}

## 0. 이 폴더를 쓰는 방법

1. Claude Code · Codex · Antigravity CLI 중 쓰려는 도구를 이 폴더에서 실행한다. 세 도구 파일이
   모두 들어 있어 도구를 바꿔도 된다.
2. 도구는 자기 이름의 파일을 먼저 읽는다. 그 파일이 이 `GUIDE.md` 를 읽으라고 지시한다.
3. 작업 상태는 모든 도구가 `{SESSION_FILE}` 하나를 함께 쓴다. 도구를 바꿔도 이어서 작업할 수 있다.

## 1. 맡은 일

{instructions['mission']}

## 2. 진행 순서

{_numbered(instructions['workflow'])}

## 3. 결과 형식

{instructions['outputSpec']}

## 4. 끝내기 전 점검

{_bullets(instructions['qualityChecks'])}

## 5. 지켜야 할 것

{_bullets(instructions['guardrails'])}

## 6. 상태 저장 규칙

{SAVE_RULE}

- `{SESSION_FILE}` 의 네 항목은 지우지 않고 갱신한다. 지난 기록은 맨 아래 작업 기록에 한 줄로 남긴다.
- 작업을 시작할 때는 항상 `{SESSION_FILE}` 를 먼저 읽고 "다음 할 일"부터 이어 간다.

## 7. 참고 자료

{reference_section}

## 8. 설문 원본

{_survey_table(survey)}

## 9. 첫 프롬프트

아래 문장을 도구에 그대로 붙여 넣으면 시작할 수 있습니다.

```text
{instructions['firstPrompt']}
```
"""


_TOOL_RUN_HINT = {
    "claude-code": "이 폴더에서 `claude` 를 실행하면 Claude Code가 `CLAUDE.md` 를 자동으로 읽습니다.",
    "codex": "이 폴더에서 `codex` 를 실행하면 Codex가 `AGENTS.md` 를 자동으로 읽습니다.",
    "gemini-cli": (
        "이 폴더에서 `agy` 를 실행하면 Antigravity CLI가 `GEMINI.md` 를 자동으로 읽습니다. "
        "처음 실행할 때 폴더를 신뢰할지 물으면 신뢰를 고르세요. 신뢰하지 않으면 지침 파일을 읽지 않습니다."
    ),
}

# Claude Code 와 Antigravity CLI 는 `@파일` 로 다른 파일을 끌어와 읽는다. Codex 에는 그
# 문법이 없어서 AGENTS.md 는 글 안내만으로 GUIDE.md 를 읽게 한다.
#
# Antigravity CLI 가 `@` 를 지원하는지는 공식 문서에 적혀 있지 않다(2026-11 확인).
# 그래서 GEMINI.md 에는 `@` 두 줄과 글 안내를 함께 넣는다. 둘 중 하나는 반드시 통한다.
_IMPORT_SYNTAX_TOOLS = ("claude-code", "gemini-cli")


def render_tool_file(tool: str, survey: dict[str, Any], instructions: dict[str, Any]) -> str:
    label = presets.tool_name(tool)
    others = [presets.TOOLS[t]["file"] for t in presets.TOOLS if t != tool]
    shared_note = (
        "\n- 같은 폴더의 "
        + ", ".join("`" + o + "`" for o in others)
        + f" 는 다른 도구용 안내입니다. 내용은 `{GUIDE_FILE}` 와 같으니 중복해서 읽지 않습니다."
        if others
        else ""
    )
    auto_loads = tool in _IMPORT_SYNTAX_TOOLS
    imports = f"@{GUIDE_FILE}\n@{SESSION_FILE}\n\n" if auto_loads else ""
    # 맨 위의 @ 줄로 두 파일이 이미 들어와 있다. 또 읽으라고 하면 대화마다 파일
    # 읽기가 두 번씩 더 생겨 답이 그만큼 늦어진다 (X-1).
    first_steps = (
        f"1. 이 파일 맨 위에서 `{GUIDE_FILE}` 와 `{SESSION_FILE}` 를 이미 불러왔다. "
        "다시 읽지 말고 그 내용대로 바로 시작한다.\n"
        f'2. `{SESSION_FILE}` 의 "다음 할 일"부터 이어 간다. 비어 있으면 처음부터 시작한다.\n'
        if auto_loads
        else (
            f"1. 같은 폴더의 `{GUIDE_FILE}` 를 전부 읽는다. 작업 지침의 원본은 그 파일 하나다.\n"
            f'2. 같은 폴더의 `{SESSION_FILE}` 를 읽고 "다음 할 일"부터 이어 간다. '
            "비어 있으면 처음부터 시작한다.\n"
        )
    )
    return f"""{imports}# {label} 작업 안내

## 먼저 할 일

{first_steps}3. `{REFERENCE_DIR}/` 폴더가 있으면 그 안의 파일을 참고 자료로 읽는다. 원본과 같은 이름
   + `.md` 인 글자본이 있으면(`보고서.pdf` → `보고서.pdf.md`) 그것을 먼저 읽고, 그림 · 표 ·
   수식이 빠져 있을 때만 원본을 본다.{shared_note}

{_TOOL_RUN_HINT.get(tool, '')}

## 한 줄 요약

{instructions['summary']}

## 상태 저장 규칙

{SAVE_RULE}

`{SESSION_FILE}` 에 쓸 때는 다음 네 항목의 제목을 그대로 유지한다.

- `## 목표` - 무엇을 끝내려는지
- `## 결정` - 확정한 선택과 그 이유
- `## 진행 상황` - 지금까지 한 일
- `## 다음 할 일` - 바로 이어서 할 일

다른 도구도 같은 파일을 읽는다. 이 도구만 아는 축약어나 경로를 쓰지 않고, 누가 읽어도 이어서
작업할 수 있게 쓴다.

## 지켜야 할 것

{_bullets(instructions['guardrails'])}
"""


def render_session(survey: dict[str, Any], meta: dict[str, Any]) -> str:
    return f"""# 작업 상태 (SESSION.md)

이 파일은 Claude Code · Codex · Antigravity CLI가 함께 쓰는 작업 상태 기록입니다.
항목 제목은 바꾸지 말고 내용만 갱신하세요.

## 목표

{survey['task']}

## 결정

- (아직 없음)

## 진행 상황

- 폴더를 받았습니다. 아직 작업을 시작하지 않았습니다.

## 다음 할 일

- `{GUIDE_FILE}` 의 "진행 순서" 1번부터 시작합니다.

## 작업 기록

| 시각 | 도구 | 한 줄 요약 |
|---|---|---|
| {meta.get('createdAt', '-')} | - | 폴더 생성 (요청 {meta.get('requestId', '-')} 버전 {meta.get('version', '-')}) |
"""


# 설치와 로그인 안내. 사이트의 "AI 준비하기" 화면(web/setup.js)과 같은 문구여야 한다.
# tests/test_template.py 의 test_readme_login_matches_the_site 가 둘을 비교한다.
#
# 2026-11 공식 문서 확인:
#   Claude Code  code.claude.com/docs/en/setup
#   Codex        github.com/openai/codex
#   Antigravity  antigravity.google/docs  (설치 명령은 Quickstart 의 CLI 탭)
LOGIN_SECTION = """## 로그인

평소 쓰는 구독 계정으로 로그인해서 씁니다. 로그인 정보는 생성 사이트로 보내지지 않습니다.
각 AI 회사 화면에서 직접 로그인합니다. 화면에 나오는 로그인 코드는 다른 사람과 공유하지 마세요.

PowerShell 은 **일반 권한**으로 엽니다. 관리자로 열면 작업 위치가 `C:\\WINDOWS\\system32` 가 되고,
엉뚱한 폴더를 신뢰할지 묻습니다.

| | Claude | ChatGPT | Gemini |
|---|---|---|---|
| 연결 도구 | Claude Code | Codex | Antigravity CLI |
| 필요한 구독 | Pro · Max · Team · Enterprise (무료 플랜은 불가) | Plus · Pro · Business · Edu · Enterprise | 개인 Google 계정 Free · Pro · Ultra (Workspace 계정 불가) |
| Windows 설치 | `irm https://claude.ai/install.ps1 \\| iex` | `powershell -ExecutionPolicy ByPass -c "irm https://chatgpt.com/codex/install.ps1 \\| iex"` | `irm https://antigravity.google/cli/install.ps1 \\| iex` |
| 설치 확인 | `claude --version` | `codex --version` | `agy --version` |
| 로그인 | `claude` 실행 → 브라우저에서 로그인 · 승인 | `codex` 실행 → **Sign in with ChatGPT** 선택 | `agy` 실행 → 개인 Google 계정으로 로그인 |
| 공식 안내 | code.claude.com/docs/en/setup | github.com/openai/codex | antigravity.google/docs |

- 로그인 뒤 폴더를 신뢰할지 물으면 **이 작업 폴더에서만 신뢰**를 고릅니다. 다른 곳은 거절하세요.
- Node.js 로 설치하려면 Claude Code 는 Node 22 이상이 필요합니다
  (`npm install -g @anthropic-ai/claude-code`, Codex 는 `npm install -g @openai/codex`).
- Gemini CLI(`gemini`)는 2026-06-18 부터 개인 구독자에게 서비스되지 않습니다. Antigravity CLI(`agy`)를 쓰세요.

| 증상 | 해결 |
|---|---|
| `'claude' 용어가 ... 인식되지 않습니다` | 설치 후 창을 모두 닫고 새 PowerShell 을 엽니다 |
| `ENOSPC: no space left on device` | `npm cache clean --force`, `%TEMP%` 비우기, `cleanmgr` 로 정리 후 재시도 |
| `이 시스템에서 스크립트를 실행할 수 없으므로` | `claude.cmd` 처럼 `.cmd` 를 붙여 실행하거나 위 설치 명령을 그대로 씁니다 |
| 신뢰 질문에 `C:\\WINDOWS\\system32` 가 나옴 | 거절하고 일반 권한 PowerShell 로 다시 엽니다 |
| 로그인 브라우저가 안 열림 | 화면에 찍힌 주소를 복사해 브라우저에 붙여 넣습니다 |
| "구독에 포함되지 않음" 류 오류 | 위 표의 "필요한 구독" 을 확인합니다 |"""


def render_readme(survey: dict[str, Any], meta: dict[str, Any]) -> str:
    # U-1 · U-3: 워크스페이스 화면은 폴더가 아니라 사이트가 내려준다. 주소는
    # 폴더를 만들 때 정해지므로 여기서 적어 둔다.
    origins = [o for o in (meta.get("allowedOrigins") or []) if o] or ["http://localhost:5174"]
    workspace_url = origins[0].rstrip("/") + WORKSPACE_PATH
    tool_rows = "\n".join(
        "| {} | `{}` | {} |".format(
            presets.tool_name(t), presets.TOOLS[t]["file"], _TOOL_RUN_HINT.get(t, "")
        )
        for t in presets.ordered_tools(survey["tools"])
    )
    return f"""# 에이전트 작업 폴더

요청 번호 `{meta.get('requestId', '-')}` · 버전 `{meta.get('version', '-')}` · 생성 방식 `{meta.get('mode', '-')}`

## PC에서 쓰는 순서

1. 이 ZIP을 원하는 위치에 풀고, 폴더 전체를 작업 폴더로 삼습니다.
2. 쓰려는 도구를 설치하고 로그인합니다. 아래 "로그인" 절을 그대로 따라가면 됩니다.
3. **그 폴더 안에서** 도구를 실행합니다. 도구가 자기 이름의 파일을 읽고, 그 파일이 `{GUIDE_FILE}` 로 안내합니다.
4. 작업을 멈출 때 도구에게 "저장"이라고 말하면 `{SESSION_FILE}` 가 갱신됩니다.
5. 다른 도구로 바꿔도 같은 폴더에서 실행하면 `{SESSION_FILE}` 를 읽고 이어서 작업합니다.

## 워크스페이스로 쓰기 (선택)

터미널 창을 따로 띄우지 않고 브라우저에서 바로 쓸 수 있습니다.

**화면은 이 폴더가 아니라 사이트가 내려줍니다.** 이 폴더의 `{BRIDGE_PREFIX}` 는
그 화면과 이 PC 를 잇는 중계 프로그램입니다. 화면이 사이트에 있으니 고칠 것이
생기면 사이트만 바뀌고, 폴더는 받은 그대로 쓸 수 있습니다.

1. Node.js 18 이상을 설치합니다. (<https://nodejs.org>)
2. 이 폴더의 `{BRIDGE_PREFIX}/start.cmd` 를 더블클릭합니다. (macOS · Linux 는
   `cd {BRIDGE_PREFIX} && npm install && node server.js`)
3. 창에 **연결 코드 6자리**가 뜨고 브라우저가 열립니다.
4. 그 코드를 화면에 넣으면 연결됩니다.
5. 화면 위에서 쓸 AI 를 고르면 그 AI 와 바로 대화할 수 있습니다.

### 주소는 둘인데 화면은 하나입니다

| 주소 | 언제 |
|---|---|
| `http://127.0.0.1:18888/` | **기본.** `start.cmd` 가 이 주소를 엽니다 |
| {workspace_url} | 사이트에서 바로 열고 싶을 때 |

둘 다 **같은 화면**입니다. 화면 파일은 어느 쪽이든 사이트에서 옵니다. 첫 번째
주소에서는 중계 프로그램이 그 화면을 받아 와 보여 주기 때문에 브라우저가 아무
것도 묻지 않습니다.

두 번째 주소로 들어가면 브라우저가 **"로컬 네트워크의 기기에 접근"** 을 물을 수
있습니다. 허용하면 됩니다. 실수로 **차단**을 눌렀다면 주소창 자물쇠에서 되돌리거나,
그냥 첫 번째 주소를 쓰세요.

### 연결 프로그램은 PC 에 한 번만 설치됩니다

AI 와 이어 주는 연결 프로그램(어댑터)과 PDF 글자 뽑기 라이브러리는 **이 폴더가
아니라** 아래 자리에 설치됩니다.

    %LOCALAPPDATA%\\AgentFolderMaker\\adapters\\

- 폴더를 여러 개 받아도 **같은 자리를 함께 씁니다.** 두 번째 폴더부터는 설치를
  기다리지 않습니다.
- 이 자리를 지워도 괜찮습니다. 다음 실행 때 다시 받습니다.
- 설치가 안 되면 `npx -y` 로 그때그때 받아 띄웁니다. 조금 느리지만 동작합니다.
- 이 폴더 자체는 첫 실행 뒤에도 **65MB 이하**입니다.

왼쪽에는 탭이 두 개 있습니다.

| 탭 | 하는 일 |
|---|---|
| 채팅 | 말풍선으로 대화합니다. 파일을 만들거나 고칠 때는 **허용 · 거절**을 묻습니다 |
| 터미널 | 지금까지처럼 명령을 직접 칩니다. 로그인과 문제 해결은 여기서 하세요 |

오른쪽 패널에도 탭이 세 개 있습니다. 너비는 가운데를 끌어 바꾸고, `▸` 로 접을 수 있습니다.

| 탭 | 하는 일 |
|---|---|
| 미리보기 | AI 가 파일을 만들거나 고치면 **자동으로 열립니다**. `.md` 는 서식대로, 그림과 PDF 는 그대로 보여 줍니다 |
| SESSION.md | 지금 작업 상태 |
| 파일 목록 | 작업 폴더의 파일. 누르면 미리보기에 뜹니다 |

미리보기의 HTML 은 격리된 틀(`iframe sandbox`) 안에서 열립니다. 그 안의 스크립트는
이 페이지나 `{BRIDGE_PREFIX}` 에 접근할 수 없습니다.

위쪽 AI 버튼으로 도구를 바꾸면 **지금 AI 에게 먼저 저장을 시키고**, `{SESSION_FILE}` 가
실제로 바뀐 것을 확인한 뒤 새 AI 가 "다음 할 일"부터 이어 갑니다. 저장이 안 되면 어떻게
할지 묻습니다. 화면의 이전 대화는 지우지 않습니다.

채팅 기록은 이 폴더의 `.chat/` 에 날짜별로 남습니다. 다시 보기용이고 AI 에게 자동으로
넘기지 않습니다.

### 자료 올리기

채팅창에 파일을 **끌어다 놓거나** 왼쪽 `＋` 버튼으로 고르면 됩니다. 올린 파일은 언제나
이 폴더의 `{REFERENCE_DIR}/` 에 보관되고, 보내는 메시지에 그 경로가 붙습니다.

폴더에 남기 때문에 **AI 를 바꿔도 같은 자료를 계속 쓸 수 있습니다.** 채팅창에 올린 PDF 는
글자를 뽑아 `{REFERENCE_DIR}/<이름>.pdf.md` 도 함께 만듭니다. PDF 를 직접 못 읽는 도구도
이 글자본은 읽습니다. 스캔한 PDF 처럼 글자가 없으면 그 사실을 알리고 원본만 둡니다.

파일 하나에 30MB 까지, 글·문서·이미지만 받습니다. 실행 파일은 받지 않습니다.

워드 · 한글 · 파워포인트 · 엑셀은 **설문에서** 올려 주세요. 사이트가 글자를 뽑아
`{REFERENCE_DIR}/<이름>.md` 글자본까지 폴더에 넣어 드립니다.

`{BRIDGE_PREFIX}` 는 이 PC에서만 도는 중계 프로그램입니다. `127.0.0.1` 에서만 받고,
허용된 사이트 주소와 실행할 때마다 바뀌는 연결 코드가 맞아야 붙습니다.
**대화 내용과 파일은 브라우저와 이 PC 사이에서만 오가고 AWS 서버를 거치지 않습니다.**

{LOGIN_SECTION}

## 도구별 시작 파일

세 도구 파일이 모두 들어 있습니다. 설문에서 고른 도구가 위에 있지만, 아래 도구로 바꿔도
같은 `{GUIDE_FILE}` 와 `{SESSION_FILE}` 를 읽고 이어서 작업합니다.

| 도구 | 읽는 파일 | 실행 |
|---|---|---|
{tool_rows}

## 폴더 구성

| 파일 | 역할 |
|---|---|
| `{GUIDE_FILE}` | 공통 작업 지침. 내용의 원본 |
| `{SESSION_FILE}` | 도구가 함께 쓰는 작업 상태 |
| 도구별 `.md` | 각 도구가 자동으로 읽는 짧은 안내 |
| `{REFERENCE_DIR}/` | 설문에서 올린 참고 자료 (없으면 폴더도 없음) |
| `{BRIDGE_PREFIX}/` | 웹 터미널용 로컬 중계 프로그램 (선택) |
| `.gitignore` | 작업 중 생기는 파일 제외 목록 |

## 다시 받기

이 폴더는 생성 화면에서 다시 받을 수 있습니다. 요청 번호와 **관리 토큰**이 필요합니다.
관리 토큰은 ZIP에 들어 있지 않습니다. 발급 화면에서 복사해 둔 값을 쓰세요.
보관 기한은 생성일로부터 {meta.get('retentionDays', 30)}일입니다.

다운로드 링크는 15분이 지나면 만료됩니다. 만료된 뒤에는 조회 화면에서 같은 버전의 새 링크를 받으세요.
"""


#: Claude Code 의 프로젝트 설정. 외부 게시 도구를 이 폴더에서만 막는다 (Z-3).
#
# 왜 막는가 (2026-12-04에 실제로 난 일):
#   사용자가 "시험 범위 쉬운 설명 아티팩트 만들어 줘" 라고 했더니, Claude Code 가
#   결과물을 작업 폴더의 파일이 아니라 claude.ai 아티팩트로 **게시**했다. 그래서
#   (1) 폴더에 파일이 없어 워크스페이스 미리보기가 잡지 못했고, (2) 사용자는 답에
#   붙은 링크로 다른 사이트에 가야 했고, (3) 문서를 쪽마다 나눠 게시하느라 도구
#   호출이 많아 10분이 걸렸다.
#
# 도구 이름은 짐작하지 않았다. 워크스페이스가 실제로 실행하는 어댑터
# (`@agentclientprotocol/claude-agent-acp` 가 들고 있는 claude 실행 파일)에서
# 찾은 네 이름이다. 그 파일이 `.claude/settings.json` 을 읽는 것도 같이 확인했다.
#
# 사용자의 다른 도구는 건드리지 않는다. 이 파일은 받은 폴더 안에서만 효력이 있고,
# 사용자가 지우면 그대로 풀린다.
#
# 2026-12-05 추가 (A-1): 위 네 이름만 막았더니, 사용자 PC 에서는 결과물이
# **claude.ai 문서(Claude Docs)** 로 게시됐다. 이것은 내장 도구가 아니라 claude.ai 계정에서
# 따라오는 커넥터다. Claude Code 문서: claude.ai 계정으로 로그인하면 "claude.ai Claude Docs"
# 가 설정 없이 /mcp 에 나타나고, 끄려면 deniedMcpServers 에 serverName
# "claude.ai Claude Docs" 를 넣거나 /mcp 토글을 쓴다. claude.ai 커넥터 도구 이름은
# `mcp__claude_ai_<이름>__<도구>` 꼴이라 permissions.deny 에 서버 이름
# `mcp__claude_ai_Claude_Docs` 를 넣으면 그 서버의 도구 호출이 모두 막힌다. 둘 다 넣는다.
# 사용자의 다른 커넥터(Gmail 등)는 막지 않는다. 그래서 커넥터 전체를 끄는
# ENABLE_CLAUDEAI_MCP_SERVERS=false 는 쓰지 않았다.
CLAUDE_SETTINGS = """{
  "permissions": {
    "deny": [
      "Artifact",
      "ArtifactComments",
      "ArtifactData",
      "ArtifactCheck",
      "mcp__claude_ai_Claude_Docs"
    ]
  },
  "deniedMcpServers": [
    { "serverName": "claude.ai Claude Docs" }
  ]
}
"""


GITIGNORE = """# 작업 중 생기는 파일
.DS_Store
Thumbs.db
*.log
*.tmp

# 도구 캐시 (설정 파일은 폴더와 함께 남긴다)
.claude/*
!.claude/settings.json
.codex/
.gemini/
.venv/
node_modules/
__pycache__/

# 웹 터미널 중계 프로그램이 설치하는 패키지
acp-term/node_modules/
acp-term/package-lock.json
acp-term/.adapters/

# 워크스페이스 채팅 기록 (다시 보기용. AI 에게 자동으로 넘기지 않습니다)
.chat/

# 개인 정보가 들어갈 수 있는 파일
.env
.env.*
secrets.*
"""


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def build_files(
    survey: dict[str, Any], instructions: dict[str, Any], meta: dict[str, Any]
) -> dict[str, str]:
    """Return {path inside the ZIP: text}. The server decides every path."""
    files: dict[str, str] = {
        GUIDE_FILE: render_guide(survey, instructions, meta),
        SESSION_FILE: render_session(survey, meta),
        "README.md": render_readme(survey, meta),
        ".gitignore": GITIGNORE,
        # 결과물을 claude.ai 에 게시하지 말고 이 폴더에 파일로 만들게 한다 (Z-3).
        ".claude/settings.json": CLAUDE_SETTINGS,
    }
    files.update(bridge_files(meta.get("allowedOrigins") or []))
    # 설문의 도구 선택은 안내 순서에만 쓴다. 세 도구 파일은 언제나 모두 넣는다.
    for tool in presets.TOOLS:
        files[presets.TOOLS[tool]["file"]] = render_tool_file(tool, survey, instructions)
    # X-5: 원본을 그대로 넣고, 글자본이 있으면 `<이름>.md` 로 함께 넣는다.
    # `references.prepare` 를 거치지 않은 설문(기본 폴더 미리보기 등)에는
    # `data` 가 없다. 그때는 넣을 원본이 없으므로 건너뛴다.
    for ref in survey.get("references") or []:
        body = ref.get("data")
        if body is None:
            continue
        files[f"{REFERENCE_DIR}/{ref['fileName']}"] = body
        text_file = ref.get("textFile")
        if text_file:
            files[f"{REFERENCE_DIR}/{ref['fileName']}.md"] = text_file
    return files


def build_preview(
    survey: dict[str, Any], instructions: dict[str, Any], files: dict[str, str]
) -> dict[str, Any]:
    """Small, safe-to-display summary returned by both APIs."""
    return {
        "summary": instructions["summary"],
        "mission": instructions["mission"],
        "workflow": instructions["workflow"],
        "qualityChecks": instructions["qualityChecks"],
        "guardrails": instructions["guardrails"],
        "outputSpec": instructions["outputSpec"],
        "firstPrompt": instructions["firstPrompt"],
        "files": sorted(files.keys()),
        # 고른 도구가 앞. 세 도구 파일이 다 있으니 화면도 셋을 다 보여 준다.
        "tools": presets.ordered_tools(survey["tools"]),
        "selectedTools": survey["tools"],
    }
