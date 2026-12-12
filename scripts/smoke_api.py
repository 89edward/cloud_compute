"""배포한 API를 끝에서 끝까지 한 번 확인하는 스크립트.

    python scripts/smoke_api.py https://abc123.execute-api.ap-northeast-2.amazonaws.com/prod

하는 일:
  1. POST /folders      - 설문 제출, 요청 번호·관리 토큰·다운로드 URL 받기
  2. 같은 멱등 키로 재제출 - 같은 버전이 돌아오고 AI를 다시 부르지 않는지 확인
  3. GET  /folders/{id} - 새 다운로드 URL 발급, 틀린 토큰은 401 인지 확인
  4. POST /folders/{id}/regenerate - 새 버전 생성, 이전 버전도 여전히 받히는지 확인
  5. 두 ZIP을 내려받아 파일 구성 확인

표준 라이브러리만 씁니다. 관리 토큰은 화면에 전체를 찍지 않습니다.
"""

from __future__ import annotations

import io
import json
import time
import sys
import urllib.error
import urllib.request
import uuid
import zipfile
from typing import Any

SURVEY = {
    "purpose": "exam_prep",
    "task": "다음 주 금요일 클라우드컴퓨팅 기말고사를 준비한다. 범위는 1~12주차이고 하루 2시간 쓸 수 있다.",
    "level": "beginner",
    "outputFormat": "study_plan",
    "tone": {"language": "ko", "style": "concise"},
    "constraints": "강의자료에 없는 내용은 추측하지 않는다.",
    "references": [],
    "tools": ["claude-code", "codex"],
}


def call(
    base: str, path: str, *, method: str = "GET", token: str | None = None, body: Any = None
) -> tuple[int, dict[str, Any]]:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    request = urllib.request.Request(base.rstrip("/") + path, data=data, method=method)
    if data:
        request.add_header("Content-Type", "application/json")
    if token:
        request.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(request, timeout=70) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        raw = error.read().decode("utf-8", "replace")
        try:
            return error.code, json.loads(raw)
        except json.JSONDecodeError:
            return error.code, {"raw": raw[:400]}


def download_names(url: str) -> list[str]:
    with urllib.request.urlopen(url, timeout=60) as response:
        data = response.read()
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return sorted(archive.namelist())


def wait_done(base: str, request_id: str, token: str, limit: float = 180.0) -> tuple[str, dict]:
    """접수(202) 한 요청이 끝날 때까지 조회로 따라간다.

    제작은 대기열을 거쳐 뒤에서 일어난다. 화면이 하는 일과 같은 방식이다.
    """
    deadline = time.monotonic() + limit
    seen: dict = {}
    while time.monotonic() < deadline:
        time.sleep(2.0)
        status, seen = call(base, f"/folders/{request_id}", token=token)
        if status != 200:
            continue
        if seen.get("status") in ("COMPLETED", "FAILED"):
            return seen.get("status", ""), seen
    return "TIMEOUT", seen


def check(label: str, ok: bool, detail: str = "") -> bool:
    print(f"  [{'OK ' if ok else 'NG '}] {label}{(' - ' + detail) if detail else ''}")
    return ok


def main(base: str) -> int:
    results: list[bool] = []
    key = uuid.uuid4().hex

    print("1. POST /folders")
    status, created = call(base, "/folders", method="POST", body={"idempotencyKey": key, "survey": SURVEY})
    results.append(check("202 접수", status == 202, f"HTTP {status}"))
    if status != 202:
        print(json.dumps(created, ensure_ascii=False, indent=2)[:1000])
        return 1
    request_id = created["requestId"]
    token = created["managementToken"]
    print(f"      요청 번호 {request_id} / 관리 토큰 {token[:6]}… (길이 {len(token)})")
    results.append(check("접수 상태 PROCESSING", created.get("status") == "PROCESSING"))
    results.append(check("접수에는 링크가 없다", "download" not in created))

    print("1-2. 만들어질 때까지 조회로 따라가기")
    final_status, created = wait_done(base, request_id, token)
    results.append(check("완료됨", final_status == "COMPLETED", final_status))
    if final_status != "COMPLETED":
        print(json.dumps(created, ensure_ascii=False, indent=2)[:800])
        return 1
    results.append(check("생성 방식", created["mode"] in ("ai", "fallback"), created["mode"]))
    results.append(check("미리보기 포함", bool(created.get("preview", {}).get("files"))))
    results.append(check("다운로드 URL 15분", created["download"]["expiresInSeconds"] == 900))
    results.append(check("토큰이 URL에 없다", token not in created["download"]["url"]))

    print("2. 같은 멱등 키로 재제출 (중복 제출)")
    status, replay = call(base, "/folders", method="POST", body={"idempotencyKey": key, "survey": SURVEY})
    results.append(check(
        "같은 버전 (끝났으면 결과와 함께 200)",
        status in (200, 202) and replay.get("version") == created["version"],
        f"HTTP {status}",
    ))
    results.append(check("멱등 응답 표시", bool(replay.get("idempotentReplay"))))

    print("3. GET /folders/{requestId}")
    # 서명 URL 은 초 단위 시각을 담는다. 같은 초에 두 번 만들면 문자열이 같으므로
    # 1초를 띄우고 비교해야 "조회할 때마다 새로 서명한다" 를 실제로 확인할 수 있다.
    time.sleep(1.1)
    status, looked_up = call(base, f"/folders/{request_id}", token=token)
    results.append(check("200 응답", status == 200, f"HTTP {status}"))
    results.append(check("새 다운로드 URL", looked_up["download"]["url"] != created["download"]["url"]))
    results.append(check(
        "저장된 키만 서명한다",
        f"/v{created['version']:05d}/agent-folder.zip" in looked_up["download"]["url"],
    ))
    results.append(check("같은 버전", looked_up["version"] == created["version"]))
    results.append(check("fallback 여부 포함", "isFallback" in looked_up))

    status, _ = call(base, f"/folders/{request_id}", token="wrong-token-value")
    results.append(check("틀린 토큰은 401", status == 401, f"HTTP {status}"))
    status, _ = call(base, "/folders/00000000000000dead", token=token)
    results.append(check("없는 요청은 404", status == 404, f"HTTP {status}"))

    print("4. POST /folders/{requestId}/regenerate")
    edited = dict(SURVEY, task=SURVEY["task"] + " 서버리스와 IAM을 특히 약하게 느낀다.")
    status, regenerated = call(
        base,
        f"/folders/{request_id}/regenerate",
        method="POST",
        token=token,
        body={"idempotencyKey": uuid.uuid4().hex, "survey": edited},
    )
    results.append(check(
        "새 버전 접수", status == 202 and regenerated.get("version") == created["version"] + 1, f"HTTP {status}"
    ))
    if status == 202:
        again, regenerated = wait_done(base, request_id, token)
        results.append(check("새 버전 완료", again == "COMPLETED", again))

    status, old = call(base, f"/folders/{request_id}?version={created['version']}", token=token)
    results.append(check("이전 버전 조회", status == 200 and old["version"] == created["version"], f"HTTP {status}"))

    print("5. ZIP 내려받기")
    try:
        new_names = download_names(regenerated["download"]["url"])
        old_names = download_names(old["download"]["url"])
        expected = {"GUIDE.md", "SESSION.md", "README.md", ".gitignore", "CLAUDE.md", "AGENTS.md"}
        results.append(check("새 버전 파일 구성", expected <= set(new_names), ", ".join(new_names)))
        results.append(check("이전 버전도 내려받힌다", expected <= set(old_names)))
    except Exception as error:  # noqa: BLE001
        results.append(check("ZIP 내려받기", False, str(error)[:120]))

    print()
    passed = sum(1 for r in results if r)
    print(f"{passed}/{len(results)} 항목 통과")
    print(f"요청 번호 {request_id} - 화면에서 같은 토큰으로 조회해 볼 수 있습니다.")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        raise SystemExit(2)
    raise SystemExit(main(sys.argv[1]))
