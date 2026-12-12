"""브릿지가 바뀌면 프로토콜 번호도 올렸는지 확인한다 (A-0, 2026-12-05).

실제로 난 일: 브릿지와 `.claude/settings.json` 을 여러 번 고쳤는데 PROTOCOL_VERSION 은
계속 1 이었다. 사용자는 12-04 에 받은 폴더를 계속 썼고, 화면(사이트)은 최신인데
브릿지와 설정은 옛것이라 고친 내용이 하나도 닿지 않았다. 화면은 번호가 같으니
"폴더가 오래됐습니다" 도 띄우지 못했다.

그래서 브릿지 파일과 폴더 설정의 지문을 `bridge_version.lock` 에 번호와 함께 적어 둔다.
지문이 바뀌었는데 번호가 그대로면 이 시험이 실패한다.

고치는 법: 브릿지 두 사본의 PROTOCOL_VERSION 과 workspace.js 의 NEEDS_PROTOCOL 을
같이 올리고, 아래 명령으로 lock 을 다시 쓴다.

    python tests/test_bridge_version.py --write
"""

from __future__ import annotations

import hashlib
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BRIDGE = ROOT / "src" / "layers" / "common" / "agentfolder" / "bridge"
LOCK = ROOT / "src" / "layers" / "common" / "agentfolder" / "bridge_version.lock"
WORKSPACE_JS = ROOT / "web" / "workspace" / "workspace.js"

sys.path.insert(0, str(ROOT / "src" / "layers" / "common"))


def _fingerprint() -> str:
    from agentfolder import templates

    digest = hashlib.sha256()
    for path in sorted(BRIDGE.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(BRIDGE).as_posix()
        if rel.startswith("test/") or "node_modules" in rel or rel == "package-lock.json":
            continue
        digest.update(rel.encode())
        digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
    digest.update(b"settings.json")
    digest.update(templates.CLAUDE_SETTINGS.encode())
    return digest.hexdigest()


def _bridge_version() -> int:
    text = (BRIDGE / "server.js").read_text(encoding="utf-8")
    return int(re.search(r"const PROTOCOL_VERSION = (\d+);", text).group(1))


def _lock() -> tuple[int, str]:
    version, digest = LOCK.read_text(encoding="utf-8").split()
    return int(version), digest


def test_screen_and_bridge_agree_on_the_number():
    js = WORKSPACE_JS.read_text(encoding="utf-8")
    # 화면이 다 쓰는 번호(FULL)는 브릿지와 같아야 하고, 받아 주는 최소 번호(NEEDS)는
    # 그보다 클 수 없다. 예전 폴더도 쓸 수 있게 NEEDS 는 낮게 둘 수 있다 (2026-12-06).
    screen = int(re.search(r"const FULL_PROTOCOL = (\d+);", js).group(1))
    oldest = int(re.search(r"const NEEDS_PROTOCOL = (\d+);", js).group(1))
    assert oldest <= screen
    dev = int(
        re.search(
            r"const PROTOCOL_VERSION = (\d+);",
            (ROOT / "acp-term" / "server.js").read_text(encoding="utf-8"),
        ).group(1)
    )
    assert screen == _bridge_version() == dev, "화면 · 브릿지 두 사본의 번호가 같아야 한다"


def test_changing_the_bridge_means_a_new_number():
    version, digest = _lock()
    now = _fingerprint()
    if now != digest:
        assert _bridge_version() > version, (
            "브릿지나 폴더 설정이 바뀌었는데 PROTOCOL_VERSION 이 그대로다. "
            "번호를 올리고 `python tests/test_bridge_version.py --write` 로 lock 을 갱신할 것."
        )
        raise AssertionError("번호는 올렸지만 lock 이 옛 지문이다. `--write` 로 갱신할 것.")
    assert version == _bridge_version(), "lock 의 번호와 브릿지 번호가 다르다. `--write` 로 갱신할 것."


if __name__ == "__main__" and "--write" in sys.argv:
    LOCK.write_text(f"{_bridge_version()} {_fingerprint()}\n", encoding="utf-8")
    print(LOCK.read_text(encoding="utf-8").strip())
