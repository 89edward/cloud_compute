"""부하 시험 — 사용자가 몰릴 때 어디서 막히는지 숫자로 본다.

    python scripts/load_test.py <API 주소> --concurrency 30 --label before

요청마다 다른 멱등 키로 `POST /folders` 를 동시에 보내고, 응답이 202(접수)면
`GET /folders/{id}` 로 완료될 때까지 따라간다. 200(지금 구조)이면 그 자리에서 끝난다.
어느 구조에서도 "제출부터 다운로드 링크를 받기까지" 를 같은 방식으로 잰다.

결과는 scripts/load_result_<날짜>_<label>.json 으로 남는다.

주의: 실제 생성 AI 를 부른다. 하루 생성 한도를 쓰므로 돌리기 전에 한도를 확인한다.

2026-12-06 부터 접속 주소마다 하루 생성 한도(IpDailyLimit, 기본 50)가 있다. PC 한 대에서
50건 넘게 보내려면 그동안만 samconfig.toml 의 parameter_overrides 에 IpDailyLimit=0 을
넣어 배포하고, 끝나면 되돌린다.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent

SURVEY = {
    "purpose": "exam_prep",
    "task": "다음 주 금요일 클라우드컴퓨팅 기말고사를 준비한다. 범위는 1~12주차 강의자료이고 하루 2시간씩 쓸 수 있다.",
    "level": "beginner",
    "outputFormat": "study_plan",
    "tone": {"language": "ko", "style": "concise"},
    "constraints": "강의자료에 없는 내용은 추측하지 않는다.",
    "tools": ["claude-code"],
}


def _post(url: str, payload: dict, timeout: float) -> tuple[int, dict | str]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url, data=data, method="POST",
        headers={"Content-Type": "application/json; charset=utf-8"},
    )
    return _send(request, timeout)


def _get(url: str, timeout: float, token: str | None = None) -> tuple[int, dict | str]:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return _send(urllib.request.Request(url, method="GET", headers=headers), timeout)


def _send(request: urllib.request.Request, timeout: float) -> tuple[int, dict | str]:
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", "replace")
            return response.status, _maybe_json(raw)
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        return exc.code, _maybe_json(raw)
    except Exception as exc:  # 연결 끊김 · 시간 초과
        return 0, f"{type(exc).__name__}: {exc}"


def _maybe_json(raw: str):
    try:
        return json.loads(raw)
    except Exception:
        return raw[:300]


def _one(api: str, index: int, poll_timeout: float, out: list, retry_429: bool = False) -> None:
    """요청 하나를 끝까지 따라간다.

    retry_429 를 주면 화면이 하는 것과 같이 한도에 걸린 제출을 스스로 다시 보낸다.
    """
    started = time.monotonic()
    record = {
        "index": index,
        "postStatus": None,
        "finalStatus": None,
        "mode": None,
        "seconds": None,
        "polls": 0,
        "postRetries": 0,
        "pollThrottled": 0,
        "error": None,
    }
    key = str(uuid.uuid4())  # 다시 보내도 같은 키. 두 번 만들지 않는다.
    attempts = 0
    while True:
        status, body = _post(f"{api}/folders", {"idempotencyKey": key, "survey": SURVEY}, timeout=70)
        if status != 429 or not retry_429 or attempts >= 2:
            break
        attempts += 1
        record["postRetries"] = attempts
        time.sleep(2.0 + attempts)
    record["postStatus"] = status

    if status not in (200, 202):
        record["error"] = body if isinstance(body, str) else body.get("error", {}).get("code")
        record["seconds"] = round(time.monotonic() - started, 2)
        out.append(record)
        return

    request_id = body.get("requestId") if isinstance(body, dict) else None
    token = body.get("managementToken") if isinstance(body, dict) else None

    # 200 이면 그 자리에서 끝난 것 (지금 구조)
    if status == 200 and isinstance(body, dict) and body.get("status") == "COMPLETED":
        record["finalStatus"] = "COMPLETED"
        record["mode"] = body.get("mode")
        record["seconds"] = round(time.monotonic() - started, 2)
        out.append(record)
        return

    # 202 면 완료될 때까지 따라간다 (바꾼 구조)
    deadline = started + poll_timeout
    while time.monotonic() < deadline:
        time.sleep(2.0)
        record["polls"] += 1
        code, seen = _get(f"{api}/folders/{request_id}", timeout=20, token=token)
        if code == 429:
            record["pollThrottled"] += 1
            continue
        if code != 200 or not isinstance(seen, dict):
            continue
        state = seen.get("status")
        if state == "COMPLETED":
            record["finalStatus"] = "COMPLETED"
            record["mode"] = seen.get("mode")
            break
        if state == "FAILED":
            record["finalStatus"] = "FAILED"
            break
    else:
        record["finalStatus"] = "TIMEOUT"

    if record["finalStatus"] is None:
        record["finalStatus"] = "TIMEOUT"
    record["seconds"] = round(time.monotonic() - started, 2)
    out.append(record)


def run(api: str, concurrency: int, poll_timeout: float, retry_429: bool = False) -> dict:
    out: list[dict] = []
    threads = [
        threading.Thread(target=_one, args=(api, i, poll_timeout, out, retry_429))
        for i in range(concurrency)
    ]
    wall = time.monotonic()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    wall = round(time.monotonic() - wall, 2)

    done = [r for r in out if r["finalStatus"] == "COMPLETED"]
    times = sorted(r["seconds"] for r in done)

    def pick(values: list[float], share: float) -> float | None:
        if not values:
            return None
        return values[min(len(values) - 1, int(len(values) * share))]

    return {
        "concurrency": concurrency,
        "wallSeconds": wall,
        "counts": {
            "completed": len(done),
            "fallback": sum(1 for r in done if r["mode"] == "fallback"),
            "ai": sum(1 for r in done if r["mode"] == "ai"),
            "failed": sum(1 for r in out if r["finalStatus"] == "FAILED"),
            "timeout": sum(1 for r in out if r["finalStatus"] == "TIMEOUT"),
            "post429": sum(1 for r in out if r["postStatus"] == 429),
            "post5xx": sum(1 for r in out if isinstance(r["postStatus"], int) and 500 <= r["postStatus"] < 600),
            "postOther": sum(
                1 for r in out
                if r["postStatus"] not in (200, 202, 429) and not (
                    isinstance(r["postStatus"], int) and 500 <= r["postStatus"] < 600)
            ),
            "pollThrottled": sum(r["pollThrottled"] for r in out),
            "postRetries": sum(r.get("postRetries", 0) for r in out),
        },
        "secondsToLink": {
            "median": round(statistics.median(times), 2) if times else None,
            "p95": pick(times, 0.95),
            "max": times[-1] if times else None,
        },
        "records": sorted(out, key=lambda r: r["index"]),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="사용자가 몰릴 때 어디서 막히는지 잰다.")
    parser.add_argument("api", help="API 주소 (끝의 / 없이)")
    parser.add_argument("--concurrency", type=int, nargs="+", default=[10, 30],
                        help="동시 요청 수. 여러 개를 주면 차례로 돈다 (기본 10 30)")
    parser.add_argument("--label", default="before", choices=["before", "after"])
    parser.add_argument("--poll-timeout", type=float, default=240.0,
                        help="202 를 받은 뒤 완료를 기다리는 한계 (초)")
    parser.add_argument("--rest", type=float, default=20.0, help="단계 사이 쉬는 시간 (초)")
    parser.add_argument("--retry-429", action="store_true",
                        help="화면처럼 한도에 걸린 제출을 스스로 다시 보낸다")
    args = parser.parse_args()

    api = args.api.rstrip("/")
    stages = []
    for n in args.concurrency:
        print(f"\n=== 동시 {n}건 ===", flush=True)
        stage = run(api, n, args.poll_timeout, args.retry_429)
        stages.append(stage)
        counts = stage["counts"]
        link = stage["secondsToLink"]
        print(f"  완료 {counts['completed']}/{n} "
              f"(AI {counts['ai']} · 기본폴더 {counts['fallback']}) "
              f"| 실패 {counts['failed']} · 시간초과 {counts['timeout']}")
        print(f"  POST 429 {counts['post429']} · 5xx {counts['post5xx']} "
              f"· 기타 {counts['postOther']} | 자동 재전송 {counts['postRetries']}")
        print(f"  링크까지(초) 중앙 {link['median']} · 95% {link['p95']} · 최대 {link['max']} "
              f"| 전체 {stage['wallSeconds']}초", flush=True)
        if n != args.concurrency[-1]:
            print(f"  ({args.rest}초 쉼)", flush=True)
            time.sleep(args.rest)

    result = {
        "label": args.label,
        "api": api,
        "ranAt": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "generationsUsed": sum(s["concurrency"] for s in stages),
        "stages": stages,
    }
    day = datetime.now(timezone.utc).strftime("%Y%m%d")
    suffix = "_retry" if args.retry_429 else ""
    path = ROOT / f"load_result_{day}_{args.label}{suffix}.json"
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n저장: {path}")
    print(f"이번에 쓴 생성 횟수: {result['generationsUsed']}건")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
