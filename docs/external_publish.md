# 결과물을 외부에 게시하지 않게 막기 (Z-3)

> 조사·조치 2026-12-04 · 관련 지시서 `버그수정3_.md` Z-3

## 1. 무슨 일이 있었나

사용자가 워크스페이스 채팅에서 "시험 범위 쉬운 설명 아티팩트 만들어 줘" 라고 했다.
Claude Code 는 결과물을 작업 폴더의 파일이 아니라 **claude.ai 아티팩트로 게시**하고,
답에는 `https://claude.ai/artifact/…` 링크만 남겼다. 결과는 셋이었다.

- 폴더에 파일이 생기지 않아 자동 미리보기(X-2)가 잡을 것이 없었다.
- 사용자가 링크를 눌러 다른 사이트로 떠났다 (Z-2 · Z-1 로 이어졌다).
- 문서를 나눠 게시하느라 도구 호출이 많아 오래 걸렸다 (약 10분).

## 2. 도구 이름은 어떻게 확인했나

짐작하지 않았다. 워크스페이스가 **실제로 실행하는** 프로그램에서 찾았다.

- 실행 명령: `npx -y @agentclientprotocol/claude-agent-acp@0.113.0` (`acp-term/acp.js`)
- 그 패키지가 들고 있는 실행 파일:
  `%LOCALAPPDATA%\AgentFolderMaker\adapters\node_modules\@anthropic-ai\claude-agent-sdk-win32-x64\claude.exe`
- 그 파일 안에 있는 이름: `Artifact` · `ArtifactComments` · `ArtifactData` · `ArtifactCheck`
  (내장 도구 이름이다. MCP 서버가 아니다. 사용자의 Claude Code 에는 연결된 MCP 서버가 없었다.)
- 같은 파일이 `.claude/settings.json` 을 읽는 것도 함께 확인했다.

## 3. 조치

받은 폴더에 `.claude/settings.json` 을 넣는다.

```json
{
  "permissions": {
    "deny": ["Artifact", "ArtifactComments", "ArtifactData", "ArtifactCheck"]
  }
}
```

- 이 폴더 안에서만 효력이 있다. 사용자의 다른 폴더와 다른 도구는 건드리지 않는다.
- 허용 목록(`allow`)은 쓰지 않는다. 사용자가 쓰던 권한을 좁히지 않기 위해서다.
- 사용자가 이 파일을 지우면 그대로 풀린다.
- `.gitignore` 는 `.claude/*` 를 무시하되 이 파일만 남긴다. 폴더를 git 에 올려도
  규칙이 따라간다.

그리고 GUIDE.md 의 "대화 원칙" 에 9번 한 줄을 넣었다. 세 도구가 모두 GUIDE.md 를
읽으므로, 글 안내는 셋 다에 닿는다.

> 아티팩트 · 문서 · 페이지 · 표 같은 결과물은 작업 폴더 안에 파일(`.html` · `.md` 등)로
> 만든다. claude.ai 아티팩트 · 문서 같은 외부 게시 도구는 사용자가 직접 요청할 때만 쓴다.

## 4. Codex 는 어떤가

같은 종류의 **내장** 도구는 없다. 외부에 문서를 만드는 길은 **커넥터**로만 열린다.

- `codex.exe` 안에 커넥터 도구의 승인 문구가 있다:
  `"tool_title": "create_document"`, `"server_name": "codex_apps"`,
  `"template": "Allow {connector_name} to create a document?"`
- 즉 커넥터를 연결한 사용자에게만 있고, **쓸 때마다 사용자에게 묻는다.** 모르는 사이에
  외부에 게시되지는 않는다.
- 끌 수 있는 자리는 `~/.codex/config.toml` 의 플러그인 스위치다
  (`[plugins."documents@openai-primary-runtime"] enabled = true`). 이것은 **사용자 전체
  설정**이고 폴더별 설정이 아니다. 받은 폴더가 사용자의 전역 설정을 바꾸는 것은 옳지
  않으므로 **건드리지 않는다.** Codex 에는 `AGENTS.md`(→ GUIDE.md) 의 글 안내로 둔다.

## 5. Antigravity CLI 는 어떤가

이 PC 에 `agy` 가 설치돼 있지 않아 실행 파일을 직접 들여다보지 못했다. 확인하지 않은
것을 막는 설정을 넣지는 않았다. `GEMINI.md`(→ GUIDE.md) 의 글 안내로 둔다. 발표 PC 에
Antigravity 를 깔면 `agy` 안에서 claude.ai · 외부 게시 도구 이름을 같은 방법으로 찾아
보고, 있으면 그 도구의 프로젝트 설정으로 같이 막는다.

## 6. 확인하는 법

- 단위 테스트: `tests/test_packaging.py` 의 `test_claude_code_cannot_publish_outside_the_folder`
  · `test_the_folder_tells_every_tool_to_make_files_not_web_pages`
  · `test_the_deny_file_survives_being_committed`
- 사람이 하는 확인: 폴더에서 `claude` 를 띄우고 "아티팩트 만들어 줘" 라고 했을 때
  `.html` 또는 `.md` 파일이 폴더에 생기고, 미리보기가 저절로 열리고, 답에 claude.ai
  링크가 없는지 본다.

## 7. 2026-12-05 추가: claude.ai 문서(Claude Docs)도 막는다 (A-1)

**무슨 일이 있었나.** 위 네 이름을 막은 뒤에도, 사용자 PC 에서 "시험 범위를 초보자용
아티팩트로 만들어 줘" 라고 하자 결과물이 **claude.ai 문서**로 게시됐다
("문서를 다 채웠습니다. 문서에서 바로 고치거나 댓글을 달 수 있습니다", 작업 26개).
이 PC 에서 확인할 때는 연결된 커넥터가 없어 드러나지 않았던 길이다.

**무엇인가.** 내장 도구가 아니라 **claude.ai 계정에서 따라오는 커넥터**다. Claude Code
문서(커넥터 절)에 따르면, Claude Docs 를 쓸 수 있는 계정에서는 설정 없이 `/mcp` 에
`claude.ai Claude Docs` 가 나타나고 "다른 사람을 위한 문서"를 요청하면 Claude 가 이것을
쓴다. 끄는 방법으로 `deniedMcpServers` 에 serverName `"claude.ai Claude Docs"` 를 넣거나
`/mcp` 토글을 안내한다. claude.ai 커넥터의 도구 이름은 `mcp__claude_ai_<이름>__<도구>`
꼴이다.

**조치.** `.claude/settings.json` 에 두 가지를 더했다.

```json
{
  "permissions": {
    "deny": ["Artifact", "ArtifactComments", "ArtifactData", "ArtifactCheck",
             "mcp__claude_ai_Claude_Docs"]
  },
  "deniedMcpServers": [{ "serverName": "claude.ai Claude Docs" }]
}
```

- `deniedMcpServers` 는 서버를 아예 안 띄우고, `permissions.deny` 는 혹시 떠도 도구
  호출을 막는다. 두 겹이다.
- 사용자의 **다른** claude.ai 커넥터(Gmail 등)는 막지 않는다. 그래서 커넥터 전체를 끄는
  환경 변수 `ENABLE_CLAUDEAI_MCP_SERVERS=false` 는 쓰지 않았다.
- GUIDE.md 대화 원칙 9번과 "결과물 만들기" 절도 바꿨다 (A-2).

**아직 사람이 확인할 것 (PC 확인).** 새 폴더의 채팅 탭에서 같은 요청을 했을 때
① 답에 claude.ai 링크가 없고 ② `결과물/…html` 이 생기는지 본다. 만약 여전히 문서로
게시되면, 터미널 탭에서 `claude` → `/mcp` 로 그 커넥터의 **실제 표시 이름**을 확인해
이 절과 `templates.py` 의 이름을 맞춘다.
