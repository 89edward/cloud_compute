"""AI 품질 평가 — 가상 설문 20건 (중간 보고서의 완료 기준).

    python scripts/quality_eval.py <API 주소>

서로 다른 가상 설문 20개로 실제 사이트에 폴더를 만들고, AI 가 만든 지침을 잰다.

  1. 형식 통과   : AI 가 정해진 7개 항목을 모두 채웠는가 (기본 폴더로 대신 주지 않았는가)
                   목표 20건 중 19건 이상
  2. 요구 반영률 : 설문에 적은 요구(할 일의 핵심 · 지켜야 할 것 · 결과 형태 · 언어)가
                   AI 가 쓴 지침 본문에 들어갔는가. 요구마다 "이 말 중 하나라도 있으면 반영"
                   으로 미리 정해 둔 낱말 목록으로 판정한다. 목표 90% 이상
  3. 지침 길이   : 받은 ZIP 안 GUIDE.md 의 줄 수. 목표 200줄 이하

판정은 AI 가 쓴 부분(요약 · 맡은 일 · 진행 순서 · 결과 형식 · 점검 · 지켜야 할 것 ·
첫 프롬프트)만 본다. GUIDE.md 의 "설문 원본" 표에는 설문이 그대로 들어가므로 거기서
찾으면 반영 여부를 알 수 없다.

결과는 화면 표와 scripts/quality_result_<날짜>.json · .md 로 남는다.
실제 AI 를 부르므로 하루 생성 한도를 20건 쓴다.

2026-12-06 부터 접속 주소마다 하루 생성 한도(IpDailyLimit, 기본 50)가 있다. PC 한 대에서
50건 넘게 보내려면 그동안만 samconfig.toml 의 parameter_overrides 에 IpDailyLimit=0 을
넣어 배포하고, 끝나면 되돌린다.
"""

from __future__ import annotations

import argparse
import io
import json
import re
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent

TARGET_FORMAT = 19
TARGET_REFLECT = 0.90
TARGET_LINES = 200
AI_FIELDS = ("summary", "mission", "workflow", "outputSpec", "qualityChecks", "guardrails", "firstPrompt")

# 요구 하나 = (이름, [이 중 하나라도 지침에 있으면 반영]). 대소문자는 가리지 않는다.
CASES = [
    {
        "survey": {"purpose": "exam_prep", "task": "12월 16일 클라우드컴퓨팅 기말고사를 준비한다. 범위는 1~12주차이고 하루 2시간씩 쓸 수 있다.",
                   "level": "beginner", "outputFormat": "study_plan", "tone": {"language": "ko", "style": "concise"},
                   "constraints": "강의자료에 없는 내용은 추측하지 않는다.", "tools": ["claude-code"]},
        "needs": [("시험 범위 1~12주차", ["12주", "1~12", "1-12"]), ("하루 2시간", ["2시간", "두 시간"]),
                  ("강의자료 밖 추측 금지", ["추측", "강의자료에 없는", "자료에 없는"]), ("일정표 형태", ["일정", "일차", "날짜"])],
    },
    {
        "survey": {"purpose": "exam_prep", "task": "운영체제 중간고사 대비로 프로세스 스케줄링과 교착 상태를 집중 복습하고 싶다.",
                   "level": "intermediate", "outputFormat": "qa_set", "tone": {"language": "ko", "style": "formal"},
                   "constraints": "문제마다 정답과 해설을 붙인다.", "tools": ["codex"]},
        "needs": [("스케줄링", ["스케줄링"]), ("교착 상태", ["교착", "데드락", "deadlock"]),
                  ("정답과 해설", ["해설"]), ("예상 문제 형식", ["문제"])],
    },
    {
        "survey": {"purpose": "exam_prep", "task": "토익 시험을 3주 앞두고 리스닝 파트 3, 4 점수를 올리고 싶다. 매일 40분 공부한다.",
                   "level": "beginner", "outputFormat": "checklist", "tone": {"language": "ko", "style": "friendly"},
                   "constraints": "외울 단어는 하루 20개를 넘기지 않는다.", "tools": ["gemini-cli"]},
        "needs": [("3주", ["3주", "21일"]), ("파트 3·4 리스닝", ["파트 3", "part 3", "리스닝", "듣기"]),
                  ("하루 40분", ["40분"]), ("단어 하루 20개 이하", ["20개"]), ("체크리스트", ["체크"])],
    },
    {
        "survey": {"purpose": "exam_prep", "task": "정보처리기사 실기를 준비한다. SQL과 디자인 패턴에서 자주 틀린다.",
                   "level": "intermediate", "outputFormat": "summary", "tone": {"language": "ko", "style": "concise"},
                   "constraints": "기출 연도를 근거로 적는다.", "tools": ["claude-code", "codex"]},
        "needs": [("SQL", ["sql"]), ("디자인 패턴", ["디자인 패턴", "패턴"]), ("기출 근거", ["기출"]), ("요약", ["요약", "정리"])],
    },
    {
        "survey": {"purpose": "research", "task": "국내 전기차 충전 인프라 현황을 조사해서 지역별 격차를 정리하고 싶다.",
                   "level": "intermediate", "outputFormat": "report", "tone": {"language": "ko", "style": "formal"},
                   "constraints": "모든 수치에 출처와 기준 연도를 붙인다.", "tools": ["claude-code"]},
        "needs": [("전기차 충전 인프라", ["충전"]), ("지역별 격차", ["지역"]), ("출처", ["출처"]), ("기준 연도", ["연도", "기준 시점", "기준일"])],
    },
    {
        "survey": {"purpose": "research", "task": "대학생 수면 시간과 학업 성취의 관계에 대한 논문 5편을 비교하고 싶다.",
                   "level": "advanced", "outputFormat": "summary", "tone": {"language": "ko", "style": "concise"},
                   "constraints": "표본 크기와 연구 방법을 반드시 비교한다.", "tools": ["codex"]},
        "needs": [("수면과 학업", ["수면"]), ("논문 5편", ["5편", "논문"]), ("표본 크기", ["표본"]), ("연구 방법", ["연구 방법", "방법론"])],
    },
    {
        "survey": {"purpose": "research", "task": "Compare three serverless databases for a student project: DynamoDB, Firestore, and Supabase.",
                   "level": "intermediate", "outputFormat": "report", "tone": {"language": "en", "style": "formal"},
                   "constraints": "Include monthly cost estimates for 1,000 users.", "tools": ["claude-code"]},
        "needs": [("세 DB 비교", ["dynamodb"]), ("Firestore·Supabase", ["firestore", "supabase"]),
                  ("월 비용", ["cost"]), ("1,000명 기준", ["1,000", "1000"]), ("영어로 작성", ["__english__"])],
    },
    {
        "survey": {"purpose": "research", "task": "동네 카페 창업을 위해 상권 분석 방법과 확인할 지표를 알고 싶다.",
                   "level": "beginner", "outputFormat": "checklist", "tone": {"language": "ko", "style": "friendly"},
                   "constraints": "전문 용어는 처음 나올 때 풀어서 설명한다.", "tools": ["gemini-cli"]},
        "needs": [("카페 창업", ["카페"]), ("상권 분석", ["상권"]), ("확인할 지표", ["지표", "유동"]),
                  ("용어 풀이", ["용어", "풀어"]), ("체크리스트", ["체크"])],
    },
    {
        "survey": {"purpose": "writing", "task": "졸업 프로젝트 결과 보고서의 서론과 관련 연구 장을 쓰고 싶다. 주제는 AI 학습 도우미다.",
                   "level": "intermediate", "outputFormat": "draft", "tone": {"language": "ko", "style": "formal"},
                   "constraints": "한 문단은 5문장을 넘기지 않는다.", "tools": ["claude-code"]},
        "needs": [("서론", ["서론"]), ("관련 연구", ["관련 연구", "선행 연구"]), ("AI 학습 도우미", ["학습 도우미", "학습"]),
                  ("문단 5문장", ["5문장", "다섯 문장"]), ("초안", ["초안"])],
    },
    {
        "survey": {"purpose": "writing", "task": "인턴 지원용 자기소개서 3문항을 다듬고 싶다. 지원 직무는 클라우드 엔지니어다.",
                   "level": "beginner", "outputFormat": "draft", "tone": {"language": "ko", "style": "formal"},
                   "constraints": "문항별 글자 수 제한 700자를 지킨다.", "tools": ["codex"]},
        "needs": [("자기소개서", ["자기소개"]), ("3문항", ["3문항", "문항"]), ("클라우드 엔지니어", ["클라우드"]), ("700자", ["700"])],
    },
    {
        "survey": {"purpose": "writing", "task": "Write a blog post explaining how CDNs work for non-technical readers.",
                   "level": "beginner", "outputFormat": "draft", "tone": {"language": "en", "style": "friendly"},
                   "constraints": "Use one everyday analogy and avoid jargon.", "tools": ["gemini-cli"]},
        "needs": [("CDN", ["cdn"]), ("비전공 독자", ["non-technical", "beginner", "plain"]), ("비유 1개", ["analogy"]),
                  ("전문 용어 피하기", ["jargon"]), ("영어로 작성", ["__english__"])],
    },
    {
        "survey": {"purpose": "writing", "task": "동아리 정기 공연 홍보 글을 인스타그램과 학교 게시판용으로 각각 쓰고 싶다.",
                   "level": "beginner", "outputFormat": "draft", "tone": {"language": "ko", "style": "friendly"},
                   "constraints": "공연 날짜와 장소를 맨 앞에 쓴다.", "tools": ["claude-code"]},
        "needs": [("공연 홍보", ["공연", "홍보"]), ("인스타그램", ["인스타"]), ("학교 게시판", ["게시판"]), ("날짜·장소 맨 앞", ["날짜", "장소"])],
    },
    {
        "survey": {"purpose": "coding", "task": "React로 만든 할 일 앱에 로그인 기능을 붙이고 싶다. 백엔드는 Express다.",
                   "level": "intermediate", "outputFormat": "code", "tone": {"language": "ko", "style": "concise"},
                   "constraints": "비밀번호는 평문으로 저장하지 않는다.", "tools": ["claude-code"]},
        "needs": [("React", ["react"]), ("Express", ["express"]), ("로그인", ["로그인", "인증"]),
                  ("비밀번호 평문 금지", ["평문", "해시", "hash"]), ("코드와 설명", ["코드"])],
    },
    {
        "survey": {"purpose": "coding", "task": "파이썬으로 웹 크롤러를 만들어 뉴스 제목을 매일 CSV로 저장하고 싶다.",
                   "level": "beginner", "outputFormat": "code", "tone": {"language": "ko", "style": "friendly"},
                   "constraints": "사이트의 robots.txt 를 확인하고 요청 간격을 둔다.", "tools": ["codex"]},
        "needs": [("파이썬", ["파이썬", "python"]), ("크롤러", ["크롤"]), ("CSV 저장", ["csv"]),
                  ("robots.txt", ["robots"]), ("요청 간격", ["간격", "지연", "sleep"])],
    },
    {
        "survey": {"purpose": "coding", "task": "C로 작성한 연결 리스트 과제에서 메모리 누수를 찾아 고치고 싶다.",
                   "level": "advanced", "outputFormat": "code", "tone": {"language": "ko", "style": "concise"},
                   "constraints": "valgrind 결과를 근거로 설명한다.", "tools": ["gemini-cli"]},
        "needs": [("C 언어", ["c 언어", "c로", " c ", "malloc"]), ("연결 리스트", ["연결 리스트", "linked"]),
                  ("메모리 누수", ["누수", "leak"]), ("valgrind", ["valgrind"])],
    },
    {
        "survey": {"purpose": "data", "task": "학과 설문 결과 엑셀 파일 300행을 분석해 학년별 만족도 차이를 보고 싶다.",
                   "level": "beginner", "outputFormat": "report", "tone": {"language": "ko", "style": "concise"},
                   "constraints": "그래프마다 무엇을 보여 주는지 한 줄 설명을 단다.", "tools": ["claude-code"]},
        "needs": [("설문 엑셀", ["엑셀", "excel", "설문"]), ("300행", ["300"]), ("학년별 만족도", ["학년"]), ("그래프 설명", ["그래프", "차트"])],
    },
    {
        "survey": {"purpose": "data", "task": "pandas로 서울 지하철 승하차 데이터를 시간대별로 분석하고 싶다.",
                   "level": "intermediate", "outputFormat": "code", "tone": {"language": "ko", "style": "concise"},
                   "constraints": "결측치 처리 방법을 먼저 정한다.", "tools": ["codex"]},
        "needs": [("pandas", ["pandas", "판다스"]), ("지하철 승하차", ["지하철", "승하차"]), ("시간대별", ["시간대"]), ("결측치", ["결측"])],
    },
    {
        "survey": {"purpose": "planning", "task": "4명 팀의 학기 프로젝트 일정을 8주로 나누고 역할을 정하고 싶다.",
                   "level": "beginner", "outputFormat": "study_plan", "tone": {"language": "ko", "style": "concise"},
                   "constraints": "매주 금요일에 점검 회의를 넣는다.", "tools": ["claude-code"]},
        "needs": [("4명 팀", ["4명", "네 명", "팀원"]), ("8주", ["8주"]), ("역할 분담", ["역할"]), ("금요일 점검", ["금요일"])],
    },
    {
        "survey": {"purpose": "planning", "task": "3박 4일 제주 여행 계획을 예산 50만 원 안에서 세우고 싶다.",
                   "level": "beginner", "outputFormat": "checklist", "tone": {"language": "ko", "style": "friendly"},
                   "constraints": "렌터카 없이 대중교통으로 다닌다.", "tools": ["gemini-cli"]},
        "needs": [("3박 4일", ["3박", "4일"]), ("제주", ["제주"]), ("예산 50만 원", ["50만", "예산"]), ("대중교통", ["대중교통", "버스"])],
    },
    {
        "survey": {"purpose": "other", "task": "매일 아침 30분 영어 원서 읽기 습관을 만들고 진행 상황을 기록하고 싶다.",
                   "level": "beginner", "outputFormat": "checklist", "tone": {"language": "ko", "style": "friendly"},
                   "constraints": "하루를 빠져도 다음 날 바로 이어 가게 한다.", "tools": ["claude-code", "codex", "gemini-cli"]},
        "needs": [("아침 30분", ["30분"]), ("원서 읽기", ["원서", "읽기"]), ("진행 기록", ["기록"]), ("빠진 날 이어 가기", ["빠", "이어"])],
    },
]


def _send(request: urllib.request.Request, timeout: float):
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
            return response.status, raw
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()
    except Exception as exc:
        return 0, str(exc).encode()


def _json(raw: bytes):
    try:
        return json.loads(raw.decode("utf-8", "replace"))
    except Exception:
        return {}


def _english(text: str) -> bool:
    letters = re.findall(r"[A-Za-z가-힣]", text)
    if not letters:
        return False
    latin = sum(1 for ch in letters if ch.isascii())
    return latin / len(letters) >= 0.8


def _ai_text(preview: dict) -> str:
    parts = []
    for key in AI_FIELDS:
        value = preview.get(key)
        if isinstance(value, list):
            parts.extend(str(v) for v in value)
        elif value:
            parts.append(str(value))
    return "\n".join(parts)


def _one(api: str, index: int, case: dict, poll_timeout: float, out: list) -> None:
    started = time.monotonic()
    row = {"no": index + 1, "purpose": case["survey"]["purpose"], "language": case["survey"]["tone"]["language"],
           "status": None, "mode": None, "format": False, "needs": [], "guideLines": None, "seconds": None, "error": None}
    body = json.dumps({"idempotencyKey": str(uuid.uuid4()), "survey": case["survey"]}, ensure_ascii=False).encode()
    req = urllib.request.Request(f"{api}/folders", data=body, method="POST",
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    code, raw = _send(req, 70)
    data = _json(raw)
    if code not in (200, 202):
        row["status"] = f"POST {code}"
        row["error"] = (data.get("error") or {}).get("code") if isinstance(data, dict) else None
        out.append(row)
        return
    request_id, token = data.get("requestId"), data.get("managementToken")
    seen = data if data.get("status") == "COMPLETED" else None
    deadline = started + poll_timeout
    while seen is None and time.monotonic() < deadline:
        time.sleep(2.5)
        code, raw = _send(urllib.request.Request(f"{api}/folders/{request_id}", headers={"Authorization": f"Bearer {token}"}), 20)
        got = _json(raw)
        if code == 200 and got.get("status") in ("COMPLETED", "FAILED"):
            seen = got
    row["seconds"] = round(time.monotonic() - started, 1)
    if seen is None:
        row["status"] = "TIMEOUT"
        out.append(row)
        return
    row["status"] = seen.get("status")
    row["mode"] = seen.get("mode")
    preview = seen.get("preview") or {}
    row["format"] = row["status"] == "COMPLETED" and row["mode"] == "ai" and all(preview.get(k) for k in AI_FIELDS)

    text = _ai_text(preview) if row["mode"] == "ai" else ""
    low = text.lower()
    for name, words in case["needs"]:
        if words == ["__english__"]:
            ok = _english(text)
        else:
            ok = any(w.lower() in low for w in words)
        row["needs"].append({"need": name, "ok": ok})

    url = ((seen.get("download") or {}).get("url"))
    if url:
        code, raw = _send(urllib.request.Request(url), 60)
        if code == 200:
            try:
                with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                    name = next(n for n in archive.namelist() if n.endswith("GUIDE.md"))
                    row["guideLines"] = archive.read(name).decode("utf-8", "replace").count("\n") + 1
            except Exception as exc:
                row["error"] = f"zip: {exc}"
    out.append(row)


def main() -> int:
    parser = argparse.ArgumentParser(description="가상 설문 20건으로 AI 지침 품질을 잰다.")
    parser.add_argument("api", help="API 주소 (끝의 / 없이)")
    parser.add_argument("--parallel", type=int, default=4, help="한 번에 보내는 수 (기본 4)")
    parser.add_argument("--poll-timeout", type=float, default=240.0)
    args = parser.parse_args()
    api = args.api.rstrip("/")

    out: list[dict] = []
    print(f"가상 설문 {len(CASES)}건을 보냅니다. 몇 분 걸립니다.\n", flush=True)
    for start in range(0, len(CASES), args.parallel):
        threads = [threading.Thread(target=_one, args=(api, i, CASES[i], args.poll_timeout, out))
                   for i in range(start, min(start + args.parallel, len(CASES)))]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        print(f"  {len(out)}/{len(CASES)} 완료", flush=True)
    out.sort(key=lambda r: r["no"])

    formats = sum(1 for r in out if r["format"])
    need_total = sum(len(r["needs"]) for r in out)
    need_ok = sum(1 for r in out for n in r["needs"] if n["ok"])
    reflect = need_ok / need_total if need_total else 0.0
    lines = [r["guideLines"] for r in out if r["guideLines"]]
    max_lines = max(lines) if lines else None
    times = sorted(r["seconds"] for r in out if r["seconds"])

    print("\n 번호 | 용도       | 언어 | 형식 | 요구 반영 | GUIDE 줄 | 시간(초) | 빠진 요구")
    print("------+------------+------+------+-----------+----------+----------+----------")
    for r in out:
        got = sum(1 for n in r["needs"] if n["ok"])
        miss = ", ".join(n["need"] for n in r["needs"] if not n["ok"]) or "-"
        print(f" {r['no']:>4} | {r['purpose']:<10} | {r['language']:<4} | {'O' if r['format'] else 'X':^4} | "
              f"{got:>2}/{len(r['needs']):<2}      | {str(r['guideLines'] or '-'):>8} | {str(r['seconds'] or '-'):>8} | {miss}"
              + (f"  ({r['status']})" if r["status"] != "COMPLETED" else ""))

    verdict = lambda ok: "달성" if ok else "미달"
    print("\n=== 목표 대비 ===")
    print(f"  형식 통과   {formats}/{len(CASES)}건   (목표 {TARGET_FORMAT}건 이상)  → {verdict(formats >= TARGET_FORMAT)}")
    print(f"  요구 반영률 {reflect*100:.1f}% ({need_ok}/{need_total})   (목표 {TARGET_REFLECT*100:.0f}% 이상)  → {verdict(reflect >= TARGET_REFLECT)}")
    print(f"  지침 길이   최대 {max_lines}줄   (목표 {TARGET_LINES}줄 이하)  → {verdict(max_lines is not None and max_lines <= TARGET_LINES)}")
    if times:
        print(f"  링크까지    중앙 {times[len(times)//2]}초 · 최대 {times[-1]}초")

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    result = {
        "ranAt": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "api": api,
        "targets": {"format": TARGET_FORMAT, "reflect": TARGET_REFLECT, "lines": TARGET_LINES},
        "summary": {"format": formats, "cases": len(CASES), "reflect": round(reflect, 4), "needOk": need_ok,
                    "needTotal": need_total, "maxGuideLines": max_lines},
        "rows": out,
    }
    path = ROOT / f"quality_result_{stamp}.json"
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n저장: {path}")
    print(f"이번에 쓴 생성 횟수: {len(CASES)}건")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
