"""설문 검사와 입력 한도."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from conftest import ROOT, reference, survey_payload


def test_accepts_a_complete_survey(agentfolder):
    survey = agentfolder.validation.validate_survey(survey_payload())
    assert survey["tools"] == ["claude-code", "codex"]
    assert survey["references"] == []


def test_task_must_be_between_20_and_500_chars(agentfolder):
    errors = agentfolder.errors
    with pytest.raises(errors.ValidationError) as short:
        agentfolder.validation.validate_survey(survey_payload(task="너무 짧음"))
    assert [f["field"] for f in short.value.details["fields"]] == ["task"]

    with pytest.raises(errors.ValidationError) as long:
        agentfolder.validation.validate_survey(survey_payload(task="가" * 501))
    assert "500자 이하" in long.value.details["fields"][0]["message"]


def test_at_least_one_tool_is_required(agentfolder):
    with pytest.raises(agentfolder.errors.ValidationError) as none_selected:
        agentfolder.validation.validate_survey(survey_payload(tools=[]))
    assert none_selected.value.details["fields"][0]["field"] == "tools"

    with pytest.raises(agentfolder.errors.ValidationError):
        agentfolder.validation.validate_survey(survey_payload(tools=["cursor"]))


def test_every_invalid_answer_is_reported_at_once(agentfolder):
    with pytest.raises(agentfolder.errors.ValidationError) as excinfo:
        agentfolder.validation.validate_survey(
            {
                "purpose": "nope",
                "task": "짧다",
                "level": "wizard",
                "outputFormat": "haiku",
                "tone": {"language": "kr", "style": "shouty"},
                "constraints": "",
                "tools": [],
            }
        )
    fields = {f["field"] for f in excinfo.value.details["fields"]}
    assert fields == {
        "purpose",
        "task",
        "level",
        "outputFormat",
        "tone.language",
        "tone.style",
        "constraints",
        "tools",
    }


def test_references_keep_their_name_and_upload_id(agentfolder):
    """X-5: 설문에는 업로드ID 와 이름만 온다. 내용은 오지 않는다."""
    first = reference("정리 노트.md")
    second = reference("발표자료.pptx", data=b"PK\x03\x04fake")
    survey = agentfolder.validation.validate_survey(
        survey_payload(references=[first, second])
    )
    assert [r["fileName"] for r in survey["references"]] == ["정리_노트.md", "발표자료.pptx"]
    assert [r["uploadId"] for r in survey["references"]] == [first["uploadId"], second["uploadId"]]
    # 본문은 설문을 타고 오지 않는다.
    assert all("text" not in r and "data" not in r for r in survey["references"])


def test_every_format_is_accepted_except_executables(agentfolder):
    """PDF · 한글 · 그림은 받는다. 실행 파일은 이름을 바꿔도 안 받는다."""
    allowed = ["보고서.pdf", "논문.hwp", "표.xlsx", "사진.png", "메모.md"]
    survey = agentfolder.validation.validate_survey(
        survey_payload(references=[reference(name) for name in allowed])
    )
    assert len(survey["references"]) == len(allowed)

    with pytest.raises(agentfolder.errors.ValidationError) as excinfo:
        agentfolder.validation.validate_survey(
            survey_payload(references=[reference("setup.exe")])
        )
    assert "실행 파일" in excinfo.value.details["fields"][0]["message"]


def test_a_made_up_upload_id_is_refused(agentfolder):
    """업로드ID 는 서버가 만든 32자리 16진수만 받는다."""
    forged = {"name": "note.md", "uploadId": "../../requests/abc", "bytes": 10}
    with pytest.raises(agentfolder.errors.ValidationError) as excinfo:
        agentfolder.validation.validate_survey(survey_payload(references=[forged]))
    assert excinfo.value.details["fields"][0]["field"] == "references[0]"

    short = {"name": "note.md", "uploadId": "abc123", "bytes": 10}
    with pytest.raises(agentfolder.errors.ValidationError):
        agentfolder.validation.validate_survey(survey_payload(references=[short]))


def test_references_are_capped_by_count_size_and_total(agentfolder):
    limits = {"count": 3, "bytes": 2 * 1024 * 1024, "total": 3 * 1024 * 1024}

    with pytest.raises(agentfolder.errors.ValidationError) as too_many:
        agentfolder.validation.validate_survey(
            survey_payload(references=[reference(f"a{i}.md") for i in range(4)]),
            limits=limits,
        )
    assert too_many.value.details["fields"][0]["field"] == "references"

    with pytest.raises(agentfolder.errors.ValidationError) as too_big:
        agentfolder.validation.validate_survey(
            survey_payload(references=[reference("big.pdf", size=2 * 1024 * 1024 + 1)]),
            limits=limits,
        )
    assert "2MB 이하" in too_big.value.details["fields"][0]["message"]

    with pytest.raises(agentfolder.errors.ValidationError) as too_much:
        agentfolder.validation.validate_survey(
            survey_payload(
                references=[reference(f"a{i}.pdf", size=1024 * 1024 + 1) for i in range(3)]
            ),
            limits=limits,
        )
    assert "합계" in too_much.value.details["fields"][0]["message"]


def test_the_same_upload_listed_twice_counts_once(agentfolder):
    """같은 자리를 여러 번 적어 한 파일을 여러 개로 세게 하지 못한다.

    예전에는 거절했다. 지금은 조용히 한 개만 남긴다. 사용자가 실수로 같은 파일을
    두 번 고른 것 때문에 폴더를 못 만들 이유가 없다 (2026-12-04).
    """
    one = reference("note.md")
    survey = agentfolder.validation.validate_survey(
        survey_payload(references=[{**one}, {**one}])
    )
    assert len(survey["references"]) == 1


def test_duplicate_reference_names_do_not_collide(agentfolder):
    survey = agentfolder.validation.validate_survey(
        survey_payload(references=[reference("note.md", "first"), reference("note.md", "second")])
    )
    names = [r["fileName"] for r in survey["references"]]
    assert names == ["note.md", "note-2.md"]


def test_reference_paths_are_stripped_to_a_bare_filename(agentfolder):
    survey = agentfolder.validation.validate_survey(
        survey_payload(references=[reference("../../etc/passwd.txt", "x")])
    )
    name = survey["references"][0]["fileName"]
    assert "/" not in name and ".." not in name
    assert name.endswith(".txt")


def test_the_upload_request_is_checked_before_a_signature_is_issued(agentfolder):
    """POST /uploads 는 서명을 만들기 전에 이름 · 크기 · 개수 · 합계를 본다."""
    limits = {"count": 3, "bytes": 1024, "total": 2048}
    out = agentfolder.validation.check_upload_request(
        {"files": [{"name": "a.pdf", "size": 100}, {"name": "b.hwp", "size": 200}]}, limits
    )
    assert [item["fileName"] for item in out] == ["a.pdf", "b.hwp"]

    for payload, expected in [
        ({"files": []}, "올릴 파일이 없습니다."),
        ({"files": [{"name": "x.exe", "size": 10}]}, "실행 파일"),
        ({"files": [{"name": "x.pdf", "size": 1025}]}, "1KB 이하"),
        ({"files": [{"name": f"a{i}.pdf", "size": 10} for i in range(4)]}, "최대 3개"),
        ({"files": [{"name": f"a{i}.pdf", "size": 1000} for i in range(3)]}, "합계"),
        ({"files": [{"name": "x.pdf"}]}, "크기를 알 수 없습니다"),
    ]:
        with pytest.raises(agentfolder.errors.ValidationError) as excinfo:
            agentfolder.validation.check_upload_request(payload, limits)
        messages = " ".join(f["message"] for f in excinfo.value.details["fields"])
        assert expected in messages, (payload, messages)


def test_the_limits_come_from_the_config(agentfolder, monkeypatch):
    monkeypatch.setenv("REFERENCE_MAX_COUNT", "2")
    monkeypatch.setenv("REFERENCE_MAX_BYTES", "4096")
    monkeypatch.setenv("REFERENCE_TOTAL_BYTES", "8192")
    cfg = agentfolder.config.load()
    assert agentfolder.validation.reference_limits(cfg) == {
        "count": 2,
        "bytes": 4096,
        "total": 8192,
    }


def test_input_over_6000_tokens_returns_shrink_guidance(agentfolder):
    """자료 글자본이 붙은 설문(제작 단계의 모습)이 한도를 넘으면 줄이는 법을 돌려준다."""
    big_text = "클라우드 " * 4000  # well past the budget
    survey = agentfolder.validation.validate_survey(
        survey_payload(references=[reference("long.md")])
    )
    survey["references"][0]["text"] = big_text
    prompt = agentfolder.prompts.full_input_text(survey)
    with pytest.raises(agentfolder.errors.InputTooLargeError) as excinfo:
        agentfolder.validation.check_input_budget(prompt, survey, 6000)
    details = excinfo.value.details
    assert details["estimatedTokens"] > details["maxTokens"] == 6000
    assert any("참고 자료" in hint for hint in details["hints"])
    assert excinfo.value.status == 413


def test_a_normal_survey_stays_well_under_budget(agentfolder):
    survey = agentfolder.validation.validate_survey(survey_payload(references=[reference()]))
    prompt = agentfolder.prompts.full_input_text(survey)
    assert agentfolder.validation.check_input_budget(prompt, survey, 6000) < 3000


def test_idempotency_key_format(agentfolder):
    assert agentfolder.tokens.valid_idempotency_key("0123456789abcdef0123")
    assert agentfolder.tokens.valid_idempotency_key("5f8c1b2e-5a3d-4c7b-9e1f-2a3b4c5d6e7f")
    assert not agentfolder.tokens.valid_idempotency_key("short")
    assert not agentfolder.tokens.valid_idempotency_key("has spaces and symbols !!")


def test_tokens_are_stored_only_as_hashes(agentfolder):
    token = agentfolder.tokens.new_management_token()
    digest = agentfolder.tokens.hash_token(token)
    assert token not in digest and len(digest) == 64
    assert agentfolder.tokens.token_matches(token, digest)
    assert not agentfolder.tokens.token_matches(token + "x", digest)


def test_web_options_match_presets(agentfolder):
    """web/options.js 의 선택지가 서버 프리셋과 같은지 확인한다."""
    text = Path(ROOT / "web" / "options.js").read_text(encoding="utf-8")
    payload = agentfolder.presets.options_payload()

    for group, entries in payload.items():
        for key in entries:
            quoted = f'"{key}"' if "-" in key or key[0].isdigit() else key
            assert re.search(rf"(^|\s){re.escape(quoted)}:", text, re.M), (
                f"web/options.js 에 {group}.{key} 가 없습니다"
            )


# ------------------------------------------- 사이트 안내와 폴더 README 일치


def _setup_js() -> str:
    return Path(ROOT / "web" / "setup.js").read_text(encoding="utf-8")


def test_the_survey_shows_the_subscription_name_first(agentfolder):
    """일반 구독자가 "Claude Code" 만 보고 자기와 무관하다고 넘기지 않게 한다."""
    text = Path(ROOT / "web" / "options.js").read_text(encoding="utf-8")
    for key, entry in agentfolder.presets.TOOLS.items():
        assert f'"{entry["label"]}"' in text, f"web/options.js 의 {key} 이름이 다릅니다"
    labels = [e["label"] for e in agentfolder.presets.TOOLS.values()]
    assert labels == [
        "Claude (Claude Code로 연결)",
        "ChatGPT (Codex로 연결)",
        "Gemini (Antigravity CLI로 연결)",
    ]


def test_the_site_no_longer_tells_anyone_to_install_gemini_cli(agentfolder):
    """2026-06-18 부터 개인 구독자는 Gemini CLI 로 응답을 받지 못한다."""
    for name in ("setup.js", "examples.js", "options.js", "index.html"):
        text = Path(ROOT / "web" / name).read_text(encoding="utf-8")
        for banned in ("install -g @google/gemini-cli", "gemini --version"):
            assert banned not in text, f"web/{name} 에 {banned} 가 남아 있습니다"
    setup = _setup_js()
    assert "agy --version" in setup
    assert "https://antigravity.google/cli/install.ps1" in setup
    assert agentfolder.presets.TOOLS["gemini-cli"]["command"] == "agy"


def test_the_setup_screen_matches_the_folder_readme(agentfolder):
    """사이트 "AI 준비하기" 와 폴더 README 의 "로그인" 절이 어긋나면 안 된다."""
    setup = _setup_js()
    # 마크다운 표 안에서는 파이프를 \| 로 쓴다. 명령을 비교하려면 되돌려야 한다.
    login = agentfolder.templates.LOGIN_SECTION.replace("\\|", "|")

    assert login.startswith("## 로그인")
    # 두 곳에 같은 명령이 적혀 있어야 한다.
    for command in (
        "irm https://claude.ai/install.ps1 | iex",
        "irm https://antigravity.google/cli/install.ps1 | iex",
        "npm install -g @anthropic-ai/claude-code",
        "npm install -g @openai/codex",
        "claude --version",
        "codex --version",
        "agy --version",
    ):
        assert command in setup, f"setup.js 에 {command} 가 없습니다"
        assert command in login, f"README 로그인 절에 {command} 가 없습니다"

    for docs in ("code.claude.com/docs/en/setup", "github.com/openai/codex", "antigravity.google/docs"):
        assert docs in setup and docs in login, docs

    # 두 곳 모두 로그인 정보가 이 서비스로 오지 않는다고 밝힌다.
    # 사이트에서는 그 문장이 화면(index.html)과 카드(app.js)에 들어 있다.
    site = setup + Path(ROOT / "web" / "index.html").read_text(encoding="utf-8")
    site += Path(ROOT / "web" / "app.js").read_text(encoding="utf-8")
    for text in (site, login):
        assert "로그인 정보는" in text
        assert "보내지지 않습니다" in text
    assert "무료 플랜" in login and "Workspace" in login


def test_the_setup_screen_does_not_guess_install_sizes():
    """세 공식 문서 모두 설치 용량을 밝히지 않는다. 추측값을 쓰지 않는다."""
    setup = _setup_js()
    assert "측정 예정" in setup
    assert not re.search(r"\d+\s*(MB|GB)\s*\(설치", setup), "측정하지 않은 용량이 적혀 있습니다"


def test_the_setup_screen_has_what_the_feedback_asked_for():
    setup = _setup_js()
    html = Path(ROOT / "web" / "index.html").read_text(encoding="utf-8")

    # 세 진입점: 상단 메뉴 · 설문 · 결과 화면
    assert html.count('data-view="setup"') >= 2, "상단 메뉴와 설문에서 열려야 한다"
    assert 'id="view-setup"' in html
    assert "AI 준비하기 열기" in Path(ROOT / "web" / "app.js").read_text(encoding="utf-8")

    # 실제로 겪은 증상이 문제 해결 표에 있어야 한다
    for symptom in (
        "인식되지 않습니다",
        "ENOSPC",
        "스크립트를 실행할 수 없으므로",
        "system32",
        "Gemini CLI",
    ):
        assert symptom in setup, symptom
    assert "일반 권한" in html, "관리자 PowerShell 경고"
