"""`.chat/timing.log` 를 읽어 docs/timing.md 에 붙일 표로 만든다 (X-1).

    python scripts/timing_table.py "C:\\내폴더"          # 그 폴더의 기록
    python scripts/timing_table.py "C:\\내폴더" --label "(가) 채팅 탭"

기록에는 주고받은 글이 들어 있지 않다. 시각과 걸린 시간, 도구 종류뿐이다.
브릿지(acp-term/chat.js)가 대화 한 번이 끝날 때마다 한 줄씩 덧붙인다.
"""

from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path


def read_log(folder: Path) -> list[dict]:
    path = folder / ".chat" / "timing.log"
    if not path.exists():
        raise SystemExit(f"{path} 가 없습니다. 워크스페이스에서 대화를 몇 번 해 보세요.")
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        # 전환할 때 자동으로 나가는 말은 사용자가 체감하는 속도가 아니다.
        if row.get("auto"):
            continue
        rows.append(row)
    return rows


def seconds(ms) -> str:
    return "-" if ms is None else f"{ms / 1000:.1f}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", help="워크스페이스 작업 폴더")
    parser.add_argument("--label", default="측정", help="표에 적을 이름")
    args = parser.parse_args()

    rows = read_log(Path(args.folder))
    if not rows:
        raise SystemExit("사용자 대화 기록이 없습니다.")

    print(f"### {args.label}")
    print()
    print("| # | AI | 첫 글자(초) | 전체(초) | 도구 호출 | 답 길이 |")
    print("|---|---|---|---|---|---|")
    for i, row in enumerate(rows, 1):
        kinds: dict[str, int] = {}
        for call in row.get("tools") or []:
            kinds[call.get("kind", "작업")] = kinds.get(call.get("kind", "작업"), 0) + 1
        summary = " · ".join(f"{k} {n}" for k, n in kinds.items()) or "없음"
        print(
            f"| {i} | {row.get('tool') or '-'} | {seconds(row.get('firstChunkMs'))} "
            f"| {seconds(row.get('doneMs'))} | {summary} | {row.get('answerChars', 0)}자 |"
        )

    firsts = [r["firstChunkMs"] for r in rows if isinstance(r.get("firstChunkMs"), (int, float))]
    dones = [r["doneMs"] for r in rows if isinstance(r.get("doneMs"), (int, float))]
    print()
    if firsts:
        print(f"- 첫 글자까지 중앙값 **{statistics.median(firsts) / 1000:.1f}초**")
    if dones:
        print(f"- 전체 중앙값 **{statistics.median(dones) / 1000:.1f}초** ({len(dones)}번)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
