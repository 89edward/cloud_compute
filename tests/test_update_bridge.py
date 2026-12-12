"""예전 폴더 업데이트 스크립트 점검 (2026-12-06).

update_bridge.ps1 은 사용자 PC 의 Windows PowerShell 5.1 에서 돈다. 여기서 실행은 못 하므로
5.1 에서 깨지는 흔한 실수만 막는다.
"""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "update_bridge.ps1"
PUBLISH = ROOT / "scripts" / "publish_web.ps1"
BRIDGE = ROOT / "src" / "layers" / "common" / "agentfolder" / "bridge"


def test_script_has_bom_for_korean_on_51():
    assert SCRIPT.read_bytes().startswith(b"\xef\xbb\xbf")


def test_script_avoids_ps7_only_syntax():
    text = SCRIPT.read_text(encoding="utf-8-sig")
    code = "\n".join(line.split("#", 1)[0] for line in text.splitlines())
    assert "??" not in code
    assert "?." not in code
    assert "utf8NoBOM" not in code
    assert not re.search(r"\s\?\s[^:]+\s:\s", code), "삼항 연산자는 5.1 에 없다"
    assert "-UseBasicParsing" in code


def test_script_keeps_user_data():
    text = SCRIPT.read_text(encoding="utf-8-sig")
    # acp-term 안 파일만 바꾸고, 자료 · 대화 기록 폴더는 건드리지 않는다.
    removes = re.findall(r"Remove-Item\s+(\S+)", text)
    assert removes == ["$temp"], removes
    for line in text.splitlines():
        if "Copy-Item" in line:
            dest = re.findall(r"\(Join-Path (\$\w+)", line)[-1]
            assert dest in ("$acp", "$backup"), line
    assert '"acp-term"' in text and "__ALLOWED_ORIGINS__" in text


def test_publish_uploads_bridge_and_update_script():
    text = PUBLISH.read_text(encoding="utf-8-sig")
    assert "update_bridge.ps1" in text and "files.txt" in text
    assert (BRIDGE / "server.js").read_text(encoding="utf-8").count("__ALLOWED_ORIGINS__") == 1
