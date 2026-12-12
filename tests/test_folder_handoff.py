"""압축을 푼 폴더에서 도구 간 인계가 되는 구조인지 확인한다.

여기서 확인하는 것은 폴더의 구조다. 실제 Claude Code / Codex / Gemini CLI를
로그인해 돌려 보는 시험은 로컬 도구 로그인이 필요하므로 README의 미검증 항목에
따로 적어 두었다.
"""

from __future__ import annotations

import io
import re
import zipfile

from conftest import body_of, create_event, survey_payload, settle

SECTIONS = ("목표", "결정", "진행 상황", "다음 할 일")


def _extract(data: bytes, destination):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        archive.extractall(destination)
    return destination


def _read_sections(text: str) -> dict[str, str]:
    """SESSION.md 의 네 항목을 읽는다. 어떤 도구든 같은 방식으로 읽을 수 있어야 한다."""
    found: dict[str, str] = {}
    for name in SECTIONS:
        match = re.search(rf"^## {re.escape(name)}\s*$(.*?)(?=^## |\Z)", text, re.M | re.S)
        if match:
            found[name] = match.group(1).strip()
    return found


def _write_sections(text: str, updates: dict[str, str]) -> str:
    """한 도구가 '저장'했을 때 하는 일: 제목은 그대로 두고 내용만 바꾼다."""
    for name, value in updates.items():
        text = re.sub(
            rf"^(## {re.escape(name)}\s*$)(.*?)(?=^## |\Z)",
            lambda m, v=value: f"{m.group(1)}\n\n{v}\n\n",
            text,
            flags=re.M | re.S,
        )
    return text


def test_the_extracted_folder_has_the_files_each_tool_reads(app, context, s3, tmp_path):
    survey = survey_payload(tools=["claude-code", "codex", "gemini-cli"])
    body = settle(app, context, body_of(app.lambda_handler(create_event(survey=survey), context)))
    folder = _extract(s3.objects[f"requests/{body['requestId']}/v00001/agent-folder.zip"], tmp_path)

    for name in ("GUIDE.md", "SESSION.md", "README.md", ".gitignore", "CLAUDE.md", "AGENTS.md", "GEMINI.md"):
        assert (folder / name).is_file(), f"{name} 가 없습니다"

    for tool_file in ("CLAUDE.md", "AGENTS.md", "GEMINI.md"):
        text = (folder / tool_file).read_text(encoding="utf-8")
        assert "GUIDE.md" in text and "SESSION.md" in text


def test_one_tool_saves_and_another_tool_can_continue_from_session_md(app, context, s3, tmp_path):
    body = settle(app, context, body_of(app.lambda_handler(create_event(), context)))
    folder = _extract(s3.objects[f"requests/{body['requestId']}/v00001/agent-folder.zip"], tmp_path)
    session_path = folder / "SESSION.md"

    # 처음 상태: 네 항목이 모두 있고, 다음 할 일이 비어 있지 않다
    before = _read_sections(session_path.read_text(encoding="utf-8"))
    assert set(before) == set(SECTIONS)
    assert before["다음 할 일"]

    # Claude Code 쪽에서 "저장" 했다고 가정한다
    saved = _write_sections(
        session_path.read_text(encoding="utf-8"),
        {
            "결정": "- 7일 계획으로 간다. 하루 2시간 기준.",
            "진행 상황": "- 1~3주차 요약을 끝냈다.",
            "다음 할 일": "- 4주차 요약부터 이어서 한다.",
        },
    )
    session_path.write_text(saved, encoding="utf-8")

    # Codex 쪽에서 같은 파일을 읽어 이어 간다
    after = _read_sections(session_path.read_text(encoding="utf-8"))
    assert set(after) == set(SECTIONS)
    assert after["다음 할 일"] == "- 4주차 요약부터 이어서 한다."
    assert after["진행 상황"] == "- 1~3주차 요약을 끝냈다."
    assert after["목표"] == before["목표"], "목표는 도구가 바뀌어도 유지된다"
    assert "## 작업 기록" in session_path.read_text(encoding="utf-8")


def test_the_regenerated_version_ships_its_own_folder(app, context, s3, agentfolder):
    from conftest import regenerate_event

    created = settle(app, context, body_of(app.lambda_handler(create_event(), context)))
    app.anthropic_client.behaviours = ["ok"]
    regenerated = settle(
        app,
        context,
        body_of(
            app.lambda_handler(
                regenerate_event(created["requestId"], created["managementToken"]), context
            )
        ),
    )

    first = s3.objects[f"requests/{created['requestId']}/v00001/agent-folder.zip"]
    second = s3.objects[f"requests/{created['requestId']}/v00002/agent-folder.zip"]
    assert first != second
    assert "버전 `1`" in agentfolder.packaging.read_from_zip(first, "GUIDE.md")
    assert "버전 `2`" in agentfolder.packaging.read_from_zip(second, "GUIDE.md")
    assert regenerated["version"] == 2
