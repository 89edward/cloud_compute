"""ZIP 구성과 지침 템플릿."""

from __future__ import annotations

import re
from pathlib import Path

from conftest import GOOD_OUTPUT, filled, reference, survey_payload

# U-1 뒤로 워크스페이스 화면은 폴더가 아니라 사이트가 내려준다.
WEB_WORKSPACE = Path(__file__).resolve().parents[1] / "web" / "workspace"


def screen(name: str) -> str:
    """사이트가 내려주는 화면 파일을 읽는다."""
    return (WEB_WORKSPACE / name).read_text(encoding="utf-8")


def live_code(text: str) -> str:
    """주석을 뺀 실제 코드만 남긴다."""
    return "\n".join(
        line for line in text.splitlines() if not line.lstrip().startswith(("*", "//", "/*"))
    )


def _meta(**overrides):
    meta = {
        "requestId": "abc123def456789a",
        "version": 1,
        "mode": "ai",
        "createdAt": "2026-11-25T00:00:00Z",
        "modelId": "claude-haiku-5-5",
        "promptVersion": "p1",
        "retentionDays": 30,
    }
    meta.update(overrides)
    return meta


def test_zip_contains_the_required_files_for_each_selected_tool(agentfolder, object_store, s3):
    survey = agentfolder.validation.validate_survey(
        survey_payload(
            tools=["claude-code", "codex", "gemini-cli"], references=[reference(s3=s3)]
        )
    )
    files = agentfolder.templates.build_files(
        filled(agentfolder, object_store, survey), dict(GOOD_OUTPUT), _meta()
    )
    data = agentfolder.packaging.build_zip(files)
    names = agentfolder.packaging.list_zip(data)
    assert names == [
        # 결과물을 claude.ai 에 게시하지 말고 폴더에 파일로 만들게 한다 (Z-3).
        ".claude/settings.json",
        ".gitignore",
        "AGENTS.md",
        "CLAUDE.md",
        "GEMINI.md",
        "GUIDE.md",
        "README.md",
        "SESSION.md",
        "acp-term/acp.js",
        "acp-term/chat.js",
        "acp-term/chats.js",
        "acp-term/package.json",
        "acp-term/packages.js",
        "acp-term/preview-server.js",
        "acp-term/preview.js",
        "acp-term/server.js",
        "acp-term/start.cmd",
        "acp-term/test/chat.test.mjs",
        "acp-term/test/chats.test.mjs",
        "acp-term/test/connection.test.mjs",
        "acp-term/test/make-pdf.mjs",
        "acp-term/test/mock-agent.mjs",
        "acp-term/test/preview-server.test.mjs",
        "acp-term/test/preview.test.mjs",
        "acp-term/test/stream.test.mjs",
        "acp-term/test/uploads.test.mjs",
        "acp-term/test/workspace.test.mjs",
        "acp-term/trim.js",
        "acp-term/uploads.js",
        "references/요약.md",
    ]


def test_all_three_tool_files_are_written_whatever_the_survey_picked(agentfolder):
    """고르지 않은 도구의 파일도 넣는다.

    워크스페이스에는 세 AI 버튼이 다 있다. 고른 도구의 파일만 넣으면, 사용자가 다른
    AI로 바꾼 순간 그 AI는 지침 없이 시작하고 이어 하기 시연이 깨진다. 설문의 도구
    선택은 안내 순서에만 쓴다.
    """
    for tools in (
        ["claude-code"],
        ["codex"],
        ["gemini-cli"],
        ["claude-code", "codex", "gemini-cli"],
    ):
        survey = agentfolder.validation.validate_survey(survey_payload(tools=tools))
        files = agentfolder.templates.build_files(survey, dict(GOOD_OUTPUT), _meta())
        for name in ("CLAUDE.md", "AGENTS.md", "GEMINI.md"):
            assert name in files, f"{tools} 를 골랐을 때 {name} 가 없습니다"


def test_claude_and_gemini_files_import_the_guide_on_the_first_two_lines(agentfolder):
    """Claude Code 와 Antigravity CLI 는 `@파일` 로 다른 파일을 끌어와 읽는다.

    Codex 에는 그 문법이 없으므로 AGENTS.md 에는 넣지 않는다.
    """
    survey = agentfolder.validation.validate_survey(survey_payload(tools=["claude-code"]))
    files = agentfolder.templates.build_files(survey, dict(GOOD_OUTPUT), _meta())
    for name in ("CLAUDE.md", "GEMINI.md"):
        assert files[name].splitlines()[:2] == ["@GUIDE.md", "@SESSION.md"], name
    assert not files["AGENTS.md"].startswith("@")

    # X-1: @ 로 이미 들어온 파일을 또 읽으라고 하면 대화마다 파일 읽기가 두 번씩
    # 더 생긴다. 그 도구들에는 "이미 불러왔다" 라고 적는다.
    for name in ("CLAUDE.md", "GEMINI.md"):
        assert "이미 불러왔다" in files[name], name
        assert "를 전부 읽는다" not in files[name], name
    # @ 문법이 없는 Codex 에는 읽으라는 안내가 그대로 있어야 한다.
    assert "`GUIDE.md` 를 전부 읽는다" in files["AGENTS.md"]


def test_the_guide_opens_with_the_conversation_rules(agentfolder):
    """지침 때문에 대화가 답답해지지 않게 적용 조건을 맨 앞에 못박는다.

    이 절이 없으면 "진행 순서"와 "결과 형식"이 모든 요청에 강제로 적용된다. 실제로
    "개념을 설명해 달라"는 질문에 일정표와 286줄짜리 파일이 돌아왔다.
    """
    survey = agentfolder.validation.validate_survey(survey_payload())
    for instructions in (
        dict(GOOD_OUTPUT),
        agentfolder.templates.fallback_instructions(survey),
    ):
        guide = agentfolder.templates.build_files(survey, instructions, _meta())["GUIDE.md"]
        assert "## 대화 원칙 (가장 먼저 지킨다)" in guide
        # 다른 절보다 앞에 있어야 한다.
        assert guide.index("## 대화 원칙") < guide.index("## 0. 이 폴더를 쓰는 방법")
        assert guide.index("## 대화 원칙") < guide.index("## 2. 진행 순서")
        assert "그 질문에 먼저, 채팅으로 바로 답한다" in guide
        assert "사용자가 처음부터 계획을 세워 달라고 할 때만 따른다" in guide
        assert "파일은 사용자가 요청하거나 답이 아주 길 때만 만든다" in guide


def test_the_prompt_does_not_force_a_format_on_every_answer(agentfolder):
    survey = agentfolder.validation.validate_survey(survey_payload())
    system, user = agentfolder.prompts.build_messages(survey)
    assert "참고용이다" in system
    assert "형식을 강제하는 문장을 쓰지 않는다" in system
    assert "사용자가 계획을 요청할 때 쓰는 참고용" in user


def test_tool_files_point_at_the_shared_guide_and_the_save_rule(agentfolder):
    survey = agentfolder.validation.validate_survey(
        survey_payload(tools=["claude-code", "gemini-cli"])
    )
    files = agentfolder.templates.build_files(survey, dict(GOOD_OUTPUT), _meta())
    for name in ("CLAUDE.md", "GEMINI.md"):
        text = files[name]
        assert "GUIDE.md" in text, f"{name} 가 공통 지침을 읽는 방법을 담고 있지 않습니다"
        assert "SESSION.md" in text
        assert '"저장"' in text
        for heading in ("## 목표", "## 결정", "## 진행 상황", "## 다음 할 일"):
            assert heading in text


def test_session_file_has_the_four_sections(agentfolder):
    survey = agentfolder.validation.validate_survey(survey_payload())
    files = agentfolder.templates.build_files(survey, dict(GOOD_OUTPUT), _meta())
    session = files["SESSION.md"]
    for heading in ("## 목표", "## 결정", "## 진행 상황", "## 다음 할 일"):
        assert heading in session
    assert survey["task"] in session


def test_guide_carries_the_users_own_answers(agentfolder):
    survey = agentfolder.validation.validate_survey(
        survey_payload(task="시험 범위는 1~12주차이고 서버리스가 약하다. 하루 두 시간씩 공부할 수 있다.")
    )
    files = agentfolder.templates.build_files(survey, dict(GOOD_OUTPUT), _meta())
    guide = files["GUIDE.md"]
    assert survey["task"] in guide
    assert survey["constraints"] in guide
    assert GOOD_OUTPUT["workflow"][0] in guide
    assert GOOD_OUTPUT["firstPrompt"] in guide


def test_reference_files_are_written_under_a_safe_name(agentfolder, object_store, s3):
    survey = agentfolder.validation.validate_survey(
        survey_payload(references=[reference("../../secret notes.md", "내용", s3=s3)])
    )
    files = agentfolder.templates.build_files(
        filled(agentfolder, object_store, survey), dict(GOOD_OUTPUT), _meta()
    )
    paths = [p for p in files if p.startswith("references/")]
    assert len(paths) == 1
    assert ".." not in paths[0]
    data = agentfolder.packaging.build_zip(files)
    assert agentfolder.packaging.read_from_zip(data, paths[0]) == "내용"


def test_fallback_mode_is_visible_in_the_folder(agentfolder):
    survey = agentfolder.validation.validate_survey(survey_payload())
    instructions = agentfolder.templates.fallback_instructions(survey)
    files = agentfolder.templates.build_files(survey, instructions, _meta(mode="fallback"))
    assert "기본 템플릿" in files["GUIDE.md"]
    assert "fallback" in files["README.md"]
    # the default folder is complete, not a stub
    assert len(instructions["workflow"]) >= 3
    assert survey["constraints"] in " ".join(instructions["guardrails"])


def test_zip_is_byte_stable_for_the_same_input(agentfolder):
    survey = agentfolder.validation.validate_survey(survey_payload())
    files = agentfolder.templates.build_files(survey, dict(GOOD_OUTPUT), _meta())
    assert agentfolder.packaging.build_zip(files) == agentfolder.packaging.build_zip(files)


def test_model_output_is_validated(agentfolder):
    errors = agentfolder.errors
    parsed = agentfolder.prompts.parse_model_output(
        "```json\n" + __import__("json").dumps(GOOD_OUTPUT, ensure_ascii=False) + "\n```"
    )
    assert parsed["summary"] == GOOD_OUTPUT["summary"]

    for bad in ("not json at all", '{"summary": "x"}', '{"summary": 1}'):
        try:
            agentfolder.prompts.parse_model_output(bad)
            raise AssertionError(f"should have been rejected: {bad}")
        except errors.ModelError as exc:
            assert exc.error_class == "model_format"


def test_model_output_list_lengths_are_enforced(agentfolder):
    payload = dict(GOOD_OUTPUT)
    payload["workflow"] = ["하나", "둘"]
    try:
        agentfolder.prompts.parse_model_output(__import__("json").dumps(payload, ensure_ascii=False))
        raise AssertionError("short workflow should have been rejected")
    except agentfolder.errors.ModelError as exc:
        assert "workflow" in str(exc)


def test_object_keys_are_server_decided(agentfolder):
    objects = agentfolder.objects
    key = objects.zip_key("abc123def456789a", 2)
    assert key == "requests/abc123def456789a/v00002/agent-folder.zip"
    assert objects.is_allowed_zip_key(key)
    assert not objects.is_allowed_zip_key("requests/../../other/agent-folder.zip")
    assert not objects.is_allowed_zip_key("requests/abc123def456789a/v00002/input.json")


def test_the_presigned_url_uses_the_regional_s3_endpoint(agentfolder, monkeypatch):
    """서명 URL이 리전 엔드포인트를 써야 한다.

    기본 주소 방식은 레거시 글로벌 호스트(<bucket>.s3.amazonaws.com)를 만들고,
    S3는 그것을 us-east-1 로 보기 때문에 다른 리전으로 서명된 URL을 거부한다:
      AuthorizationQueryParametersError: the region 'ap-northeast-2' is wrong
    실제 배포에서 모든 다운로드 링크가 이것으로 깨졌다.
    """
    from urllib.parse import urlparse

    monkeypatch.setenv("AWS_DEFAULT_REGION", "ap-northeast-2")
    client = agentfolder.objects._client()
    url = client.generate_presigned_url(
        "get_object",
        Params={"Bucket": "test-data-bucket", "Key": "requests/abc123def456789a/v00001/agent-folder.zip"},
        ExpiresIn=900,
    )
    host = urlparse(url).netloc
    assert host.endswith("s3.ap-northeast-2.amazonaws.com"), host
    assert host != "test-data-bucket.s3.amazonaws.com"


# ------------------------------------------------- 로컬 브릿지 (acp-term)


def test_the_zip_ships_the_local_bridge(agentfolder):
    """웹 터미널용 중계 프로그램이 폴더 안에 함께 들어간다."""
    survey = agentfolder.validation.validate_survey(survey_payload())
    files = agentfolder.templates.build_files(survey, dict(GOOD_OUTPUT), _meta())

    for name in ("acp-term/server.js", "acp-term/package.json", "acp-term/start.cmd"):
        assert name in files, name
    assert "ws" in files["acp-term/package.json"]


def test_the_bridge_is_locked_to_the_deployed_origin(agentfolder):
    """허용 출처가 생성 시점에 박혀 나간다. 자리표시자가 남으면 실행이 깨진다."""
    survey = agentfolder.validation.validate_survey(survey_payload())
    meta = _meta(allowedOrigins=["https://example.cloudfront.net"])
    server = agentfolder.templates.build_files(survey, dict(GOOD_OUTPUT), meta)["acp-term/server.js"]

    assert agentfolder.templates.ORIGIN_PLACEHOLDER not in server
    assert '"https://example.cloudfront.net"' in server


def test_the_bridge_keeps_its_three_safety_checks(agentfolder):
    """셸 권한을 넘기는 서버이므로 세 가지는 코드에 남아 있어야 한다."""
    survey = agentfolder.validation.validate_survey(survey_payload())
    server = agentfolder.templates.build_files(survey, dict(GOOD_OUTPUT), _meta())["acp-term/server.js"]

    assert 'listen(PORT, "127.0.0.1")' in server, "외부 기기에서 접속할 수 있으면 안 된다"
    assert "ALLOWED_ORIGINS.includes(origin)" in server, "출처 검사"
    assert 'url.searchParams.get("token") !== TOKEN' in server, "일회용 토큰 검사"
    assert "crypto.randomBytes" in server, "토큰은 실행마다 새로 만든다"


def test_the_readme_explains_the_web_terminal(agentfolder):
    survey = agentfolder.validation.validate_survey(survey_payload())
    readme = agentfolder.templates.build_files(survey, dict(GOOD_OUTPUT), _meta())["README.md"]

    assert "웹 터미널" in readme
    assert "start.cmd" in readme
    assert "AWS 서버를 거치지 않습니다" in readme


def test_node_modules_are_excluded_from_git(agentfolder):
    survey = agentfolder.validation.validate_survey(survey_payload())
    gitignore = agentfolder.templates.build_files(survey, dict(GOOD_OUTPUT), _meta())[".gitignore"]
    assert "acp-term/node_modules/" in gitignore


def test_the_bridge_answers_the_private_network_preflight(agentfolder):
    """HTTPS 사이트에서 127.0.0.1 로 붙으려면 크롬의 프리플라이트에 답해야 한다.

    이 응답이 없으면 WebSocket 업그레이드까지 가지도 못하고 끊긴다.
    실제 배포에서 겪은 증상이라 코드에 남아 있는지 고정한다.
    """
    survey = agentfolder.validation.validate_survey(survey_payload())
    server = agentfolder.templates.build_files(survey, dict(GOOD_OUTPUT), _meta())["acp-term/server.js"]

    assert "Access-Control-Allow-Private-Network" in server
    assert 'request.method === "OPTIONS"' in server
    # 프리플라이트에도 출처 검사는 그대로 적용된다
    assert "ALLOWED_ORIGINS.includes(origin)" in server


def test_the_bridge_no_longer_serves_the_workspace_page(agentfolder):
    """U-1. 화면은 사이트가 내려주고 브릿지는 중계만 한다.

    화면 파일과 화면용 라이브러리를 폴더에서 빼야 폴더가 가벼워지고(U-2), 화면을
    고칠 때 사용자가 폴더를 다시 받지 않아도 된다.
    """
    survey = agentfolder.validation.validate_survey(survey_payload())
    files = agentfolder.templates.build_files(survey, dict(GOOD_OUTPUT), _meta())

    for gone in ("acp-term/workspace.html", "acp-term/workspace.js", "acp-term/workspace.css"):
        assert gone not in files, f"화면 파일이 아직 폴더에 들어간다: {gone}"
    assert not [name for name in files if name.startswith("acp-term/vendor/")], (
        "화면용 라이브러리가 아직 폴더에 들어간다"
    )

    server = files["acp-term/server.js"]
    assert "workspace.html" not in server, "아직 화면 파일을 읽는다"
    assert "__TOKEN__" not in server, "아직 화면에 연결 코드를 박아 넣는다"

    # 브릿지가 내보내는 것은 껍데기 한 장뿐이다. 화면은 사이트에서 받아 와 붙인다.
    assert 'fetch(SITE + "/workspace/"' in server, "껍데기가 사이트 화면을 받아 오지 않는다"
    assert "${SITE}/workspace" in server
    # 껍데기 안에 화면 마크업을 베껴 두면 안 된다. 그러면 사이트를 고쳐도 안 바뀐다.
    for mark in ('data-panel=', 'id="gate-token"', 'class="topbar"'):
        assert mark not in server, f"껍데기가 화면 마크업을 들고 있다: {mark}"

    # 화면은 사이트에 있다.
    assert (WEB_WORKSPACE / "index.html").exists()
    assert 'data-panel="chat"' in screen("index.html")
    assert 'data-panel="term"' in screen("index.html")


def test_the_bridge_shim_needs_no_browser_permission(agentfolder):
    """크롬의 로컬 네트워크 접근 권한을 비켜 가는 길이 살아 있어야 한다.

    HTTPS 사이트에서 ws://127.0.0.1 로 붙으면 크롬이 권한을 묻는다(크롬 147 부터
    WebSocket 도 본다). 사용자가 "차단" 을 누르면 자물쇠에서 되돌리기 전까지 계속
    막힌다. 브릿지가 껍데기 페이지를 내보내면 출처가 같아져 묻지 않는다.

    실제로 배포한 사이트에서 연결이 안 되는 것을 보고 넣었다.
    """
    survey = agentfolder.validation.validate_survey(survey_payload())
    files = agentfolder.templates.build_files(survey, dict(GOOD_OUTPUT), _meta())
    server = files["acp-term/server.js"]

    # 껍데기를 / 에서 내보낸다.
    assert 'pathname === "/" || pathname === "/index.html"' in server
    assert "shimPage()" in server

    # 인라인 스크립트는 해시로만 허용한다. 'unsafe-inline' 을 열면 안 된다.
    assert "sha256-${hash}" in server
    assert "script-src 'unsafe-inline'" not in server

    # 껍데기도 제 CSP 를 달고 나간다.
    assert '"Content-Security-Policy": csp' in server
    for rule in ("default-src 'none'", "object-src 'none'", "frame-ancestors 'none'"):
        assert rule in server, rule

    # 받아 오지 못하면 사이트로 가라고 알려 준다. 빈 화면으로 두지 않는다.
    assert "화면을 사이트에서 받지 못했습니다" in server


def test_start_cmd_opens_the_site_workspace(agentfolder):
    """U-1 9번. start.cmd 는 브릿지를 켜고 사이트 워크스페이스를 연다.

    화면이 사이트에 있으니 주소를 폴더 안에 적어 둬야 한다. 적어 두지 않으면
    사용자가 주소를 외워서 직접 쳐야 한다.
    """
    survey = agentfolder.validation.validate_survey(survey_payload())
    meta = _meta(allowedOrigins=["https://d111111abcdef8.cloudfront.net"])
    files = agentfolder.templates.build_files(survey, dict(GOOD_OUTPUT), meta)
    start = files["acp-term/start.cmd"]

    assert "https://d111111abcdef8.cloudfront.net/workspace" in start
    assert "__WORKSPACE_URL__" not in start, "자리표시자가 그대로 나갔다"

    server = files["acp-term/server.js"]
    # 기본으로 여는 것은 브릿지 주소다. 그 페이지에서는 WebSocket 이 같은 출처라
    # 크롬이 "로컬 네트워크 접근" 을 묻지 않는다. 사이트 주소도 그대로 둔다.
    assert "const bridgeLink = `http://127.0.0.1:${PORT}/`" in server
    assert "const workspaceLink = `${SITE}/workspace`" in server
    assert "if (OPEN_BROWSER) openInBrowser(bridgeLink)" in server
    # 허용 출처와 같은 주소여야 한다. 다르면 브릿지가 그 화면을 거절한다.
    assert "https://d111111abcdef8.cloudfront.net" in server
    # 연결 코드는 주소에 싣지 않는다. 주소는 기록 · 공유에 남는다.
    assert "workspaceLink}?token" not in server
    assert "bridgeLink}?token" not in server


def test_the_site_never_loads_the_bridge_directly(agentfolder):
    """U-1. 사이트 화면이 http://127.0.0.1 을 iframe · img · a 로 부르면 안 된다.

    https 페이지가 http 를 섞어 부르면 브라우저가 막는다. 브릿지로 가는 길은
    WebSocket 하나뿐이다.
    """
    web = WEB_WORKSPACE.parent
    banned = re.compile(r"""(src|href)\s*=\s*["'`][^"'`]*127\.0\.0\.1""", re.I)
    for path in sorted(web.rglob("*")):
        if not path.is_file() or path.suffix not in {".html", ".js", ".css"}:
            continue
        if "vendor" in path.parts:
            continue
        body = live_code(path.read_text(encoding="utf-8"))
        assert not banned.search(body), f"{path.name} 이 브릿지 주소를 직접 불러온다"

    # 브릿지 주소를 쓰는 곳은 WebSocket 한 군데뿐이다.
    script = live_code(screen("workspace.js"))
    assert script.count("127.0.0.1") == 1
    assert "new WebSocket(" in script


def test_the_bridge_work_folder_is_the_folder_above_itself(agentfolder):
    """작업 폴더는 ZIP을 푼 폴더다. acp-term 이 아니다.

    process.cwd() 를 쓰면, acp-term 안에서 도는 start.cmd 때문에 작업 폴더가
    acp-term 으로 잡힌다. 실제 로그에서 그렇게 나왔고, 거기엔 GUIDE.md 가 없어
    도구가 지침 없이 시작했다. 사용자가 매번 `cd ..` 를 해야 했다.
    """
    survey = agentfolder.validation.validate_survey(survey_payload())
    server = agentfolder.templates.build_files(survey, dict(GOOD_OUTPUT), _meta())["acp-term/server.js"]

    assert 'const WORKDIR = path.resolve(__dirname, "..")' in server
    # 주석에는 왜 쓰면 안 되는지 적혀 있으므로 실행되는 줄만 본다.
    code = "\n".join(
        line
        for line in server.splitlines()
        if not line.lstrip().startswith(("//", "*", "/*"))
    )
    assert "process.cwd()" not in code, "실행 위치에 따라 작업 폴더가 달라지면 안 된다"
    # 셸, SESSION.md 감시, 버튼 명령이 모두 같은 작업 폴더를 쓴다.
    assert "cwd: WORKDIR" in server
    assert 'path.join(WORKDIR, "SESSION.md")' in server
    # 작업 폴더가 아닌 곳에서 돌면 바로 알려 준다.
    assert '["GUIDE.md", "SESSION.md"].filter' in server


def test_start_cmd_survives_a_korean_windows_console(agentfolder):
    """한국어 Windows cmd 는 UTF-8 파일을 CP949 로 읽는다.

    실제 증상: 깨진 글자가 명령으로 실행돼 "'쐞移섎?'은(는) 내부 또는 외부 명령 ...",
    "'odules'은(는) ..." 오류가 났다. ASCII 로만 쓰고 chcp 도 함께 넣는다.
    """
    survey = agentfolder.validation.validate_survey(survey_payload())
    start = agentfolder.templates.build_files(survey, dict(GOOD_OUTPUT), _meta())["acp-term/start.cmd"]

    start.encode("ascii")  # 비ASCII 문자가 있으면 여기서 깨진다
    assert "\r\n" in start, "CRLF 로 나가야 한다. cmd 는 LF 만 있으면 goto 라벨에서 깨질 수 있다"
    assert "\n" not in start.replace("\r\n", ""), "LF 만 있는 줄이 섞여 있으면 안 된다"
    commands = [
        line.strip()
        for line in start.splitlines()
        if line.strip() and not line.strip().lower().startswith(("rem", "@echo"))
    ]
    assert commands[0] == "chcp 65001 >nul", commands[:3]
    assert "if not exist node_modules (" in start
    assert "NODE_MAJOR% LSS 18" in start, "Node 18 미만이면 멈춰야 한다"


def test_the_bridge_runs_antigravity_for_gemini(agentfolder):
    """Gemini CLI 는 2026-06-18 부터 개인 구독자에게 서비스되지 않는다.

    후속 도구는 Antigravity CLI(`agy`). 유료 API 키 사용자는 환경변수로 되돌린다.
    """
    survey = agentfolder.validation.validate_survey(survey_payload())
    files = agentfolder.templates.build_files(survey, dict(GOOD_OUTPUT), _meta())

    server = files["acp-term/server.js"]
    # [터미널] 탭의 버튼이 칠 명령. 채팅 탭의 ACP 명령(acp.js)과 환경변수가 다릅니다.
    assert 'process.env.ACP_TERM_GEMINI_CMD || "agy"' in server
    # 화면은 사이트에 있으므로 명령을 미리 박을 수 없다. 붙은 뒤 hello 로 알려 준다.
    assert "geminiCmd: GEMINI_CMD" in server
    assert "control.geminiCmd" in screen("workspace.js")

    guide = files["GUIDE.md"]
    assert "Antigravity CLI" in guide
    assert "`gemini`" not in guide, "일반 사용자에게 gemini 실행을 안내하면 안 된다"
    assert "`agy`" in files["GEMINI.md"]
    assert "폴더를 신뢰할지 물으면" in files["GEMINI.md"]


def test_the_two_bridge_copies_stay_in_sync():
    """개발용 원본과 ZIP에 들어가는 사본은 허용 출처 한 곳만 달라야 한다."""
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    dev = root / "acp-term"
    shipped = root / "src/layers/common/agentfolder/bridge"

    skip = {"node_modules", ".aws-sam"}
    dev_files = {
        q.relative_to(dev).as_posix()
        for q in dev.rglob("*")
        if q.is_file() and not (set(q.relative_to(dev).parts) & skip) and q.name != "package-lock.json"
    }
    shipped_files = {q.relative_to(shipped).as_posix() for q in shipped.rglob("*") if q.is_file()}
    assert dev_files == shipped_files, (
        "브릿지 두 사본의 파일 목록이 다릅니다: " + str(dev_files ^ shipped_files)
    )

    head = "  ? [process.env.ACP_ORIGIN]\n"
    tail = "\n).map((o) => o.replace("

    def without_origins(text: str) -> str:
        start = text.index(head) + len(head)
        end = text.index(tail)
        return text[:start] + "<ORIGINS>" + text[end:]

    dev_server = (dev / "server.js").read_text(encoding="utf-8")
    shipped_server = (shipped / "server.js").read_text(encoding="utf-8")
    assert without_origins(dev_server) == without_origins(shipped_server), (
        "acp-term/server.js 와 bridge/server.js 가 어긋났습니다. 한쪽만 고치지 마세요."
    )
    assert "__ALLOWED_ORIGINS__" in shipped_server
    assert "localhost:5174" not in shipped_server

    # server.js 말고는 한 바이트도 달라서는 안 된다.
    for name in sorted(shipped_files - {"server.js"}):
        assert (dev / name).read_bytes() == (shipped / name).read_bytes(), (
            f"acp-term/{name} 와 bridge/{name} 가 다릅니다. 한쪽만 고치지 마세요."
        )


# ---------------------------------------------------- 채팅 탭 (ACP)


def test_the_zip_ships_the_chat_tab(agentfolder):
    """워크스페이스는 [채팅]과 [터미널] 두 탭이다.

    U-1 뒤로 화면은 사이트에, 그 화면이 쓰는 중계 코드는 폴더에 있다.
    """
    survey = agentfolder.validation.validate_survey(survey_payload())
    files = agentfolder.templates.build_files(survey, dict(GOOD_OUTPUT), _meta())

    for name in ("acp-term/acp.js", "acp-term/chat.js", "acp-term/chats.js"):
        assert name in files, name

    page = screen("index.html")
    assert 'data-panel="chat"' in page and 'data-panel="term"' in page
    # 기존 터미널 기능은 그대로 남아 있어야 한다.
    assert 'id="term"' in page and "vendor/xterm.js" in page
    # 라이브러리는 사이트 안에 둔다. 외부 CDN 에 기대지 않는다.
    for lib in ("xterm.js", "addon-fit.js", "marked.js", "purify.js"):
        assert (WEB_WORKSPACE.parent / "vendor" / lib).exists(), lib


def test_the_site_asks_nothing_from_other_servers(agentfolder):
    """CSP 가 'self' 만 허용한다. 바깥 주소를 적으면 그 자원이 막힌다.

    구글 폰트를 불러오고 있다가 배포 뒤 콘솔에서 막힌 것을 보고 뺐다. 글꼴이
    빠지면 화면만 조금 달라지지만, 스크립트나 스타일이면 기능이 멈춘다. 또
    남의 서버에 요청을 보내지 않는 것이 이 서비스가 설문에 적어 둔 약속이다.
    """
    web = WEB_WORKSPACE.parent
    pages = [web / "index.html", WEB_WORKSPACE / "index.html"]
    for page in pages:
        text = page.read_text(encoding="utf-8")
        # 주석은 빼고 본다. 왜 안 쓰는지 주석으로 적어 두었기 때문이다.
        body = re.sub(r"<!--.*?-->", "", text, flags=re.S)
        for host in ("fonts.googleapis.com", "fonts.gstatic.com", "cdn.jsdelivr.net",
                     "unpkg.com", "cdnjs.cloudflare.com"):
            assert host not in body, f"{page.name} 이 {host} 를 불러온다"


def test_markdown_is_sanitised_before_it_reaches_the_page(agentfolder):
    """답변 안의 HTML 이 그대로 실행되면 연결 코드를 가져갈 수 있다."""
    workspace = screen("workspace.js")

    assert "DOMPurify.sanitize(" in workspace
    assert "marked.parse(" in workspace
    # 정리하지 않은 것을 그대로 넣는 자리가 없어야 한다.
    assert "innerHTML = window.marked" not in workspace
    for tag in ("iframe", "object", "embed"):
        assert tag in workspace, f"{tag} 를 막는 목록에 있어야 한다"


def _chat_message_types(server: str) -> set:
    """server.js 의 CHAT_MESSAGES 안에 적힌 종류."""
    import re

    block = re.search(r"CHAT_MESSAGES = new Set\(\[(.*?)\]\)", server, re.S)
    assert block, "CHAT_MESSAGES 를 찾지 못했습니다"
    return set(re.findall(r'"([a-z_]+)"', block.group(1)))


def test_the_chat_channel_cannot_ask_for_a_shell_command(agentfolder):
    """채팅 탭이 받는 메시지는 정해진 것뿐이다. 셸 실행 타입은 만들지 않았다."""
    survey = agentfolder.validation.validate_survey(survey_payload())
    server = agentfolder.templates.build_files(survey, dict(GOOD_OUTPUT), _meta())["acp-term/server.js"]

    allowed = _chat_message_types(server)
    # 셸로 가는 길은 터미널 탭(i · r)뿐이고, 채팅 목록에는 없다.
    assert not ({"i", "r", "exec", "run", "shell"} & allowed)
    assert "CHAT_MESSAGES.has(message.t)" in server
    # 채팅 메시지가 셸로 바로 들어가는 길이 없어야 한다.
    assert 'message.t === "i" && typeof message.d === "string"' in server


def test_every_chat_message_the_bridge_handles_is_let_through(agentfolder):
    """허용 목록과 chat.js 가 어긋나면 그 기능은 조용히 죽는다 (Z-1, 2026-12-04).

    대화 기록(`chats` · `chat_open` …)이 목록에 빠져 있어서, 화면이 보낸 복원
    요청이 전부 버려졌다. chat.js 는 멀쩡했으므로 chat.js 만 보는 시험으로는
    잡히지 않았다. 두 곳을 맞대어 본다.
    """
    import re

    survey = agentfolder.validation.validate_survey(survey_payload())
    files = agentfolder.templates.build_files(survey, dict(GOOD_OUTPUT), _meta())
    allowed = _chat_message_types(files["acp-term/server.js"])
    # `if (type === "...")` 만 센다. `content.type === "text"` 같은 것은 아니다.
    handled = set(re.findall(r'\(type === "([a-z_]+)"\)', files["acp-term/chat.js"]))

    assert handled, "chat.js 에서 받는 종류를 찾지 못했습니다"
    assert handled <= allowed, (
        "chat.js 는 받는데 server.js 가 버리는 종류: " + str(sorted(handled - allowed))
    )
    # 대화 기록 다섯 가지는 반드시 들어 있어야 한다.
    assert {"chats", "chat_new", "chat_open", "chat_rename", "chat_delete"} <= allowed


def test_the_bridge_keeps_api_keys_from_the_ai_programs(agentfolder):
    """항상 사용자가 로그인한 계정으로 동작해야 한다."""
    survey = agentfolder.validation.validate_survey(survey_payload())
    acp_js = agentfolder.templates.build_files(survey, dict(GOOD_OUTPUT), _meta())["acp-term/acp.js"]

    for key in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY"):
        assert key in acp_js, f"{key} 를 지우는 목록에 있어야 한다"
    assert "delete env[key]" in acp_js
    # 파일 접근은 작업 폴더 안으로만
    assert "function insideWorkdir" in acp_js
    assert "rel.startsWith(\"..\")" in acp_js


def test_switching_saves_first_and_checks_it_actually_changed(agentfolder):
    survey = agentfolder.validation.validate_survey(survey_payload())
    chat = agentfolder.templates.build_files(survey, dict(GOOD_OUTPUT), _meta())["acp-term/chat.js"]

    assert "SESSION.md 규칙대로 저장해" in chat
    assert "다음 할 일" in chat
    assert "after.hash !== before.hash" in chat, "내용이 실제로 바뀌었는지 비교해야 한다"
    # 전환 중에만 SESSION.md 쓰기를 자동 허용한다.
    assert "setAutoAllowSessionWrite(true)" in chat
    assert "setAutoAllowSessionWrite(false)" in chat


def test_chat_history_is_kept_in_the_work_folder(agentfolder):
    survey = agentfolder.validation.validate_survey(survey_payload())
    files = agentfolder.templates.build_files(survey, dict(GOOD_OUTPUT), _meta())
    assert 'CHAT_DIR = ".chat"' in files["acp-term/chat.js"]
    assert ".chat/" in files[".gitignore"], "대화 기록은 git 에 올리지 않는다"


def test_the_acp_commands_are_pinned(agentfolder):
    """npx 로 그때그때 받으면 처음 한 번이 몇 분씩 걸린다. 버전을 박아 둔다."""
    survey = agentfolder.validation.validate_survey(survey_payload())
    files = agentfolder.templates.build_files(survey, dict(GOOD_OUTPUT), _meta())

    acp_js = files["acp-term/acp.js"]
    assert "@agentclientprotocol/claude-agent-acp@" in acp_js
    assert "@agentclientprotocol/codex-acp@" in acp_js
    assert '"gemini-cli": "agy acp"' in acp_js, "Antigravity CLI 의 ACP 실행 방법"
    assert "gemini --acp" not in acp_js.split("*/")[0], "구독 사용자는 구 Gemini CLI 로 응답을 못 받는다"

    package = files["acp-term/package.json"]
    assert "@agentclientprotocol/sdk" in package
    # U-2 뒤로 어댑터는 폴더가 아니라 PC 공용 자리에 받는다. 버전은 acp.js 가 박는다.
    assert "claude-agent-acp" not in package and "codex-acp" not in package
    assert "LOCAL_PACKAGES" in acp_js


# ------------------------------------------------ 채팅창 파일 올리기


def test_uploads_always_land_in_the_reference_folder(agentfolder):
    """메시지에만 실어 보내면 AI 를 바꾼 순간 다음 AI 가 그 자료를 못 본다."""
    survey = agentfolder.validation.validate_survey(survey_payload())
    files = agentfolder.templates.build_files(survey, dict(GOOD_OUTPUT), _meta())

    assert "acp-term/uploads.js" in files
    up = files["acp-term/uploads.js"]
    assert 'REFERENCE_DIR = "references"' in up
    assert "function insideReferences" in up
    # 저장을 건너뛰고 메시지에만 싣는 길이 없어야 한다.
    chat = files["acp-term/chat.js"]
    assert "uploads.saveUpload" in chat


def test_upload_names_cannot_escape_the_folder(agentfolder):
    survey = agentfolder.validation.validate_survey(survey_payload())
    up = agentfolder.templates.build_files(survey, dict(GOOD_OUTPUT), _meta())["acp-term/uploads.js"]

    assert "function safeName" in up
    assert ".pop()" in up, "폴더 구분자를 끊고 마지막 조각만 쓴다"
    assert "MAX_BYTES = 30 * 1024 * 1024" in up, "파일당 30MB"
    # 실행 파일은 받지 않는다.
    for banned in (".exe", ".ps1", ".bat", ".dll"):
        assert f'"{banned}"' not in up, f"{banned} 는 허용 목록에 있으면 안 된다"
    for allowed in (".pdf", ".md", ".txt", ".png", ".py", ".java"):
        assert f'"{allowed}"' in up, allowed


def test_pdfs_get_a_text_companion(agentfolder):
    """Codex 처럼 PDF 를 직접 못 읽는 도구도 글자본은 읽는다.

    U-2 뒤로 pdfjs 는 폴더에 넣지 않는다. 70MB 가 넘어 폴더 크기 목표(65MB)를
    혼자서 넘긴다. 첫 PDF 를 올릴 때 PC 공용 자리에 한 번 받는다.
    """
    survey = agentfolder.validation.validate_survey(survey_payload())
    files = agentfolder.templates.build_files(survey, dict(GOOD_OUTPUT), _meta())
    up = files["acp-term/uploads.js"]

    assert "async function pdfText" in up
    assert 'legacy/build/pdf.mjs' in up
    assert 'packages.ensure(PDF_PACKAGE, PDF_VERSION' in up, "없으면 한 번 받는다"
    assert "글자를 찾지 못했습니다" in up, "스캔본이면 그 사실을 알린다"
    assert "pdfjs-dist" not in files["acp-term/package.json"]


def test_the_message_carries_the_file_paths(agentfolder):
    survey = agentfolder.validation.validate_survey(survey_payload())
    chat = agentfolder.templates.build_files(survey, dict(GOOD_OUTPUT), _meta())["acp-term/chat.js"]

    assert "첨부: ${tick}${file.path}${tick} (글자본: ${tick}${file.textPath}${tick})" in chat
    # 이미지는 받는다고 한 에이전트에게만 그림으로도 보낸다.
    assert "active.acceptsImages" in chat
    assert 'type: "image"' in chat


def test_the_guide_asks_for_reference_paths_in_the_save_rule(agentfolder):
    """자료를 어디서 봤는지 SESSION.md 에 남아야 다음 AI 가 찾아간다."""
    survey = agentfolder.validation.validate_survey(survey_payload())
    files = agentfolder.templates.build_files(survey, dict(GOOD_OUTPUT), _meta())
    for name in ("GUIDE.md", "CLAUDE.md", "AGENTS.md", "GEMINI.md"):
        assert "참고 자료가 있으면" in files[name], name
        assert "references/" in files[name], name


def test_every_shipped_bridge_file_is_text(agentfolder):
    """생성기는 브릿지 파일을 글로 읽는다. 바이너리가 섞이면 생성이 깨진다."""
    survey = agentfolder.validation.validate_survey(survey_payload())
    files = agentfolder.templates.build_files(survey, dict(GOOD_OUTPUT), _meta())
    shipped = [name for name in files if name.startswith("acp-term/")]
    assert shipped, "브릿지 파일이 하나도 없습니다"
    for name in shipped:
        assert isinstance(files[name], str), name


# -------------------------------------------------- 오른쪽 미리보기 패널


def test_the_zip_ships_the_preview_panel(agentfolder):
    survey = agentfolder.validation.validate_survey(survey_payload())
    files = agentfolder.templates.build_files(survey, dict(GOOD_OUTPUT), _meta())

    assert "acp-term/preview.js" in files
    page = screen("index.html")
    # 2026-12-06: 미리보기 창은 미리보기 · 아티팩트 · 자료 세 탭 (SESSION.md · 파일 목록은 숨김)
    for tab in ("preview", "artifacts", "refs"):
        assert f'data-side="{tab}"' in page, tab
    assert 'id="grip"' in page and 'id="fold"' in page, "크기 조절과 접기"


def test_previewed_html_cannot_reach_the_bridge(agentfolder):
    """미리보기 안의 HTML 이 브릿지에 붙으면 셸을 통째로 내주는 셈이다.

    두 겹으로 막는다. allow-same-origin 을 주지 않아 출처가 불투명해지고(브릿지의
    출처 검사가 Origin: null 을 거절한다), srcdoc 을 써서 iframe 주소에 연결 코드가
    실리지 않게 한다.
    """
    workspace = screen("workspace.js")

    assert 'setAttribute("sandbox", "allow-scripts")' in workspace
    # 주석에서 왜 안 되는지 설명하는 줄을 빼고, 실제로 주는 값에 allow-same-origin 이 없어야 한다.
    code = live_code(workspace)
    assert "allow-same-origin" not in code
    assert "srcdoc" in code, "주소 대신 내용을 넣는다"
    # 연결 코드가 iframe 주소에 실리면 안 된다.
    assert "token" not in code.split("renderPreview")[1].split("function toBlob")[0]


def test_preview_files_stay_inside_the_work_folder(agentfolder):
    survey = agentfolder.validation.validate_survey(survey_payload())
    source = agentfolder.templates.build_files(survey, dict(GOOD_OUTPUT), _meta())["acp-term/preview.js"]

    assert "function resolveInside" in source
    assert "realpathSync" in source, "링크로 빠져나가는 것도 막는다"
    assert "MAX_PREVIEW_BYTES" in source
    for skipped in ("node_modules", ".chat", "__pycache__"):
        assert skipped in source, f"{skipped} 는 파일 목록에서 빼야 한다"


def test_the_panel_opens_files_the_ai_touched(agentfolder):
    survey = agentfolder.validation.validate_survey(survey_payload())
    files = agentfolder.templates.build_files(survey, dict(GOOD_OUTPUT), _meta())

    chat = files["acp-term/chat.js"]
    assert 'update.status === "completed"' in chat, "도구가 파일을 쓰고 끝나면 띄운다"
    assert "showFile(p)" in chat
    # 터미널에서 만든 파일도 뜨도록 작업 폴더를 지켜본다.
    server = files["acp-term/server.js"]
    assert "recursive: true" in server
    assert "SKIP_WATCH" in server


def test_the_guide_sends_the_ai_to_the_text_version_first(agentfolder):
    """X-1 · X-5. 원본은 쪽마다 그림으로 읽히는 경우가 있어 훨씬 오래 걸린다.

    원본과 같은 이름 + `.md` 인 글자본을 먼저 보게 한다. 글자본은 폴더를 만들 때
    이미 뽑아 넣는다 (X-5). PDF 뿐 아니라 워드 · 한글 · 파워포인트 · 엑셀도 같다.
    """
    survey = agentfolder.validation.validate_survey(survey_payload())
    files = agentfolder.templates.build_files(survey, dict(GOOD_OUTPUT), _meta())

    guide = files["GUIDE.md"]
    assert "보고서.pdf.md" in guide
    assert "글자본" in guide
    assert "그림 · 표 · 수식이 빠져 있을 때만 원본을 본다" in guide
    # 세 도구 파일 모두 같은 말을 해야 한다. 한 도구만 빠지면 그 도구에서만 느려진다.
    for name in ("CLAUDE.md", "AGENTS.md", "GEMINI.md"):
        assert "보고서.pdf.md" in files[name], name
        assert "글자본" in files[name], name


def test_the_guide_does_not_ask_for_a_save_after_every_answer(agentfolder):
    """X-1. 답마다 SESSION.md 를 쓰면 대화마다 파일 쓰기가 한 번씩 더 생긴다."""
    survey = agentfolder.validation.validate_survey(survey_payload())
    guide = agentfolder.templates.build_files(survey, dict(GOOD_OUTPUT), _meta())["GUIDE.md"]

    assert '"저장"이라고 할 때와 AI 를 바꿀 때만 쓴다' in guide
    assert "답할 때마다 쓰지 않는다" in guide


def test_the_bridge_times_each_turn_without_keeping_the_words(agentfolder):
    """X-1. 어디가 느린지 재려면 기록이 있어야 한다. 대화 내용은 들어가면 안 된다."""
    survey = agentfolder.validation.validate_survey(survey_payload())
    files = agentfolder.templates.build_files(survey, dict(GOOD_OUTPUT), _meta())

    chats = files["acp-term/chats.js"]
    assert 'TIMING_FILE = "timing.log"' in chats
    assert "MAX_TIMING_BYTES" in chats, "기록이 끝없이 커지면 안 된다"

    chat = files["acp-term/chat.js"]
    assert "function recordTiming" in chat
    for field in ("firstChunkMs", "doneMs", "answerChars"):
        assert field in chat, field
    # 남기는 값에 주고받은 글이 없어야 한다.
    body = chat.split("function recordTiming")[1].split("\n  }")[0]
    assert "answer.length" in body, "길이만 남긴다"
    assert "text:" not in body
    assert "paths" not in body


# ------------------------------------------------------------ U-2 폴더 크기

#: `docs/folder_size.md` 에 적힌 측정값. 실제로 깨끗한 폴더에 npm install 한 뒤 쟀다.
MEASURED_FOLDER_MB = 46.0
#: 완료 기준. 참고 자료를 뺀 폴더가 이 값을 넘으면 실패한다.
FOLDER_BUDGET_MB = 65.0


def test_the_zip_itself_stays_tiny(agentfolder):
    """ZIP 과 압축을 푼 직후 크기. 참고 자료는 빼고 본다 (U-2)."""
    survey = agentfolder.validation.validate_survey(
        survey_payload(tools=["claude-code", "codex", "gemini-cli"])
    )
    files = agentfolder.templates.build_files(survey, dict(GOOD_OUTPUT), _meta())
    data = agentfolder.packaging.build_zip(files)

    unpacked = sum(len(body) for path, body in files.items() if not path.startswith("references/"))
    assert len(data) < 1024 * 1024, f"ZIP 이 {len(data)} 바이트"
    assert unpacked < 2 * 1024 * 1024, f"풀면 {unpacked} 바이트"


def test_the_folder_stays_under_65mb_after_the_first_run(agentfolder):
    """첫 실행(`npm install`) 뒤 폴더 크기가 65MB 이하라야 한다 (U-2).

    크기는 ZIP 이 아니라 **설치되는 패키지**가 만든다. 그래서 여기서는 폴더가
    무엇을 설치하는지를 본다. 측정값은 `docs/folder_size.md` 에 있다.

    - 폴더에 남는 패키지: ACP SDK · ws · node-pty 세 개뿐이다.
    - AI 어댑터(@anthropic-ai 410MB · @openai 523MB)와 pdfjs(73MB)는 PC 공용
      자리에 한 번만 받는다. 폴더에는 쌓이지 않는다.
    - node-pty 는 모든 플랫폼의 바이너리를 담고 오므로 설치 직후 이 PC 것만 남긴다.
    """
    import json as _json

    survey = agentfolder.validation.validate_survey(survey_payload())
    files = agentfolder.templates.build_files(survey, dict(GOOD_OUTPUT), _meta())
    meta = _json.loads(files["acp-term/package.json"])

    shipped = sorted({**meta.get("dependencies", {}), **meta.get("optionalDependencies", {})})
    assert shipped == ["@agentclientprotocol/sdk", "node-pty", "ws"], shipped
    assert meta["scripts"]["postinstall"] == "node trim.js"

    # 설치 자리를 폴더 밖으로 옮긴 코드가 실제로 들어 있다.
    packages = files["acp-term/packages.js"]
    assert "AgentFolderMaker" in packages
    assert "LOCALAPPDATA" in packages
    # 주석에는 옛 자리(.adapters)를 설명으로 남겨 두므로 실제 코드만 본다.
    assert ".adapters" not in live_code(files["acp-term/acp.js"]), (
        "폴더 안에 받으면 폴더마다 1GB 가 쌓인다"
    )
    assert ".adapters" not in live_code(packages)

    # 안 쓰는 PTY 바이너리를 지우는 코드.
    trim = files["acp-term/trim.js"]
    assert "prebuilds" in trim
    assert "process.platform}-${process.arch" in trim

    # 측정값이 기준 안에 있고, 문서에 적혀 있다.
    assert MEASURED_FOLDER_MB <= FOLDER_BUDGET_MB
    doc = (WEB_WORKSPACE.parents[1] / "docs" / "folder_size.md").read_text(encoding="utf-8")
    assert "46" in doc and "65MB" in doc, "docs/folder_size.md 에 전·후 값을 적는다"


# ---------------------------------------------------------------------------
# Z-3 (2026-12-04): 결과물은 claude.ai 에 게시하지 말고 작업 폴더에 파일로.
#
# 실제로 난 일: "아티팩트 만들어 줘" 라고 했더니 Claude Code 가 결과물을 claude.ai
# 아티팩트로 게시했다. 폴더에 파일이 없으니 미리보기(X-2)가 잡지 못했고, 사용자는
# 링크를 눌러 다른 사이트로 떠났다.
# ---------------------------------------------------------------------------


def test_the_folder_tells_every_tool_to_make_files_not_web_pages(agentfolder):
    """세 도구 모두 GUIDE.md 를 읽는다. 그 한 줄이 셋 다에 닿는다."""
    rules = agentfolder.templates.CONVERSATION_RULES
    assert "작업 폴더 안에 파일" in rules
    assert "claude.ai" in rules
    assert "외부 게시 도구는 쓰지 않는다" in rules


def test_the_guide_defines_artifacts_as_designed_html(agentfolder):
    """2026-12-05 (A-2): 예시가 없으면 글 문서를, 예시가 있으면 예시를 그대로 베꼈다."""
    rules = agentfolder.templates.CONVERSATION_RULES
    assert "`결과물/` 폴더에 HTML 파일 한 개" in rules
    assert "한 번에 통째로" in rules
    assert "디자인 원칙" in rules and "정해진 틀을 쓰지 않는다" in rules
    assert "그대로 옮기지 않고" in rules
    assert "가져온 점과 새로 정한 점" in rules


def test_claude_code_cannot_publish_outside_the_folder(agentfolder):
    """도구 이름은 짐작한 것이 아니라 실제 실행 파일에서 찾은 네 개다."""
    import json

    settings = json.loads(agentfolder.templates.CLAUDE_SETTINGS)
    deny = settings["permissions"]["deny"]
    assert deny[:4] == ["Artifact", "ArtifactComments", "ArtifactData", "ArtifactCheck"]
    # 허용 목록은 건드리지 않는다. 사용자의 다른 도구를 막으면 안 된다.
    assert set(settings["permissions"]) == {"deny"}


def test_claude_docs_connector_is_blocked_but_other_connectors_are_not(agentfolder):
    """2026-12-05: 사용자 PC 에서 결과물이 claude.ai 문서로 게시됐다 (A-1).

    내장 Artifact 만 막아서는 부족했다. Claude Docs 는 claude.ai 계정에서 따라오는
    커넥터다. 그 서버만 막고, 커넥터 전체나 다른 커넥터는 막지 않는다.
    """
    import json

    settings = json.loads(agentfolder.templates.CLAUDE_SETTINGS)
    deny = settings["permissions"]["deny"]
    assert "mcp__claude_ai_Claude_Docs" in deny
    assert not any(rule.endswith("*") for rule in deny), "와일드카드로 다른 커넥터까지 막지 않는다"
    assert settings["deniedMcpServers"] == [{"serverName": "claude.ai Claude Docs"}]
    assert "ENABLE_CLAUDEAI_MCP_SERVERS" not in agentfolder.templates.CLAUDE_SETTINGS


def test_the_deny_file_survives_being_committed(agentfolder):
    """`.claude/` 를 통째로 무시하면 설정이 폴더와 함께 남지 않는다."""
    ignore = agentfolder.templates.GITIGNORE
    assert "!.claude/settings.json" in ignore
    assert "\n.claude/\n" not in ignore
