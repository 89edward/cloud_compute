"""다른 사람에게 줄 소스 묶음을 ZIP 하나로 만든다.

    python scripts/make_source_zip.py            # agent-folder-ws-source.zip
    python scripts/make_source_zip.py --out 어디\\무엇.zip

무엇이 들어가고 무엇이 빠지는지를 **여기 한곳에** 적어 둔다. 손으로 압축하면
빠뜨리거나, 더 나쁘게는 넣지 말아야 할 것을 넣게 된다.

빠지는 것은 두 갈래다.

1. **비밀.** `samconfig.toml` 에는 AWS 계정 번호 · 비밀 ARN · 알림 이메일이 들어
   있다. 받는 사람은 `samconfig.toml.example` 을 베껴 자기 값을 적는다.
   묶은 뒤에 실제로 안 들어갔는지 한 번 더 뒤져 보고, 있으면 만들다 만다.
2. **다시 만들 수 있는 것.** `node_modules`(1GB 넘는다) · `.aws-sam` · 캐시.
   `npm install` 과 `sam build` 가 그대로 만들어 준다. 이것만 빼도 1.2GB 가
   1MB 아래로 내려간다.

수업 서류(`문서/`)와 서비스와 무관한 메모는 넣지 않는다. 서비스를 돌리는 데
필요 없고, 받는 사람이 읽을 것도 아니다.
"""

from __future__ import annotations

import argparse
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

#: 묶음에 넣을 것. 여기 적힌 것만 들어간다 (모르는 파일이 딸려 가지 않게).
INCLUDE = [
    "template.yaml",
    "samconfig.toml.example",
    "pytest.ini",
    ".gitignore",
    "README.md",
    "시작하기.md",
    "구조와_사용법.md",
    "AWS_IMPLEMENTATION.md",
    "xterm_js_acp_term.md",
    "src",
    "web",
    "tests",
    "scripts",
    "docs",
    "acp-term",
]

#: 폴더 이름이 이것이면 통째로 건너뛴다.
SKIP_DIRS = {
    "node_modules",
    ".aws-sam",
    ".pytest_cache",
    "__pycache__",
    ".venv",
    ".git",
    ".chat",
    ".idea",
    ".vscode",
}

#: 파일 이름이 이것이면 건너뛴다. 비밀이 들어 있거나, 다시 만들 수 있는 것.
#: `package-lock.json` 은 일부러 남긴다. 80KB 뿐이고, 받는 사람의
#: `npm install` 이 우리와 같은 버전을 받게 해 준다.
SKIP_FILES = {
    "samconfig.toml",
    ".DS_Store",
    "Thumbs.db",
}

#: 확장자가 이것이면 건너뛴다.
SKIP_SUFFIXES = {".zip", ".pyc", ".log", ".tmp", ".bak"}

#: 묶은 뒤 이 조각이 보이면 멈춘다. 비밀이 새어 나간 것이다.
#:
#: 값이 진짜일 때만 걸리게 적는다. `AWS_SECRET_ACCESS_KEY = "testing"` 같은
#: 시험용 가짜까지 막으면, 늘 걸리는 검사가 되어 아무도 보지 않게 된다.
FORBIDDEN = [
    # AWS 계정 번호 (12자리). 묶음에는 들어갈 일이 없다.
    re.compile(rb"\b4640[0-9]{8}\b"),
    re.compile(rb"[A-Za-z0-9._%+-]+@gmail\.com"),
    re.compile(rb"sk-ant-[A-Za-z0-9]"),
    re.compile(rb"AIza[A-Za-z0-9_-]{10}"),
    re.compile(rb"AKIA[0-9A-Z]{16}"),
    # 진짜 비밀 키 값이 붙어 있을 때만.
    re.compile(rb"""secret_access_key["'\s]*[:=]["'\s]*[A-Za-z0-9/+=]{30,}""", re.I),
]


def skip(path: Path) -> bool:
    parts = set(path.relative_to(ROOT).parts)
    if parts & SKIP_DIRS:
        return True
    if path.name in SKIP_FILES:
        return True
    return path.suffix.lower() in SKIP_SUFFIXES


def collect() -> list[Path]:
    found: list[Path] = []
    for entry in INCLUDE:
        target = ROOT / entry
        if not target.exists():
            print(f"  (없음, 건너뜀) {entry}")
            continue
        if target.is_file():
            found.append(target)
            continue
        for path in sorted(target.rglob("*")):
            if path.is_file() and not skip(path):
                found.append(path)
    return found


def check(data: bytes, where: str) -> list[str]:
    hits = []
    for pattern in FORBIDDEN:
        found = pattern.search(data)
        if found:
            hits.append(f"{where}: {found.group(0)[:40]!r}")
    return hits


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=str(ROOT / "agent-folder-ws-source.zip"))
    args = parser.parse_args()

    files = collect()
    if not files:
        print("넣을 파일이 없습니다.")
        return 1

    # 먼저 비밀부터 뒤진다. 만들어 놓고 나서 알면 이미 누군가 가져간 뒤일 수 있다.
    leaks: list[str] = []
    for path in files:
        leaks += check(path.read_bytes(), path.relative_to(ROOT).as_posix())
    if leaks:
        print("비밀이 들어 있어 만들지 않았습니다:")
        for line in leaks:
            print("  -", line)
        return 1

    out = Path(args.out).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for path in files:
            # CRLF 로 읽은 start.cmd 가 LF 로 바뀌지 않게 바이트 그대로 넣는다.
            zf.writestr(path.relative_to(ROOT).as_posix(), path.read_bytes())

    size = out.stat().st_size
    print(f"만들었습니다: {out}")
    print(f"  파일 {len(files)}개 · {size / 1024:.0f}KB")
    print("  뺀 것: samconfig.toml(비밀) · node_modules · .aws-sam · 캐시 · 수업 서류")
    print("  받는 사람은 시작하기.md 를 먼저 읽으면 됩니다.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
