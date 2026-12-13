"""구성도를 그립니다 (문서/구성도_arch.png).

왜 스크립트인가: 구성도는 구조가 바뀔 때마다 같이 바뀌어야 합니다. 그림판으로
고치면 다음 사람이 다시 그리기 어렵고, 바뀐 내용이 빠지기 쉽습니다. 코드로 두면
한 줄만 고쳐 다시 그릴 수 있습니다.

    python scripts/arch_diagram.py

Pillow 와 Windows 기본 한글 글꼴(맑은 고딕)만 씁니다.
"""

from __future__ import annotations

import pathlib
import sys

from PIL import Image, ImageDraw, ImageFont

SLASH = chr(92)

OUT = pathlib.Path(__file__).resolve().parents[1] / "문서" / "구성도_arch.png"

W, H = 2300, 1560
BG = "white"

BLUE = "#2f6fb8"
BLUE_FILL = "#dce9f7"
GREY = "#6b7785"
RED = "#c0392b"
RED_FILL = "#fdecea"
GREEN = "#1e7a4d"
GREEN_FILL = "#f0f8f3"
INK = "#1b2733"

FONTS = [
    r"C:\Windows\Fonts\malgunbd.ttf",
    r"C:\Windows\Fonts\malgun.ttf",
]
# Windows 가 아닐 때 (리눅스 점검 환경) 쓰는 한글 글꼴
FONTS_ALT = [
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
]


def font(size: int, bold: bool = False):
    for paths in (FONTS, FONTS_ALT):
        try:
            return ImageFont.truetype(paths[0] if bold else paths[1], size)
        except OSError:
            continue
    return ImageFont.load_default()


F_TITLE = font(40, True)
F_BOX = font(30, True)
F_SUB = font(25)
F_EDGE = font(23)
F_NOTE = font(27, True)


def text(draw, xy, body, fnt, fill=INK, anchor="mm"):
    draw.text(xy, body, font=fnt, fill=fill, anchor=anchor)


def box(draw, rect, title, lines=(), *, accent=False, danger=False, width=3):
    """둥근 상자 하나. 제목 한 줄 + 설명 여러 줄."""
    outline = RED if danger else BLUE
    fill = RED_FILL if danger else (BLUE_FILL if accent else "white")
    draw.rounded_rectangle(rect, radius=14, outline=outline, fill=fill, width=width)
    x0, y0, x1, y1 = rect
    cx = (x0 + x1) / 2
    body = list(lines)
    block = 38 + 32 * len(body)
    top = (y0 + y1) / 2 - block / 2 + 19
    text(draw, (cx, top), title, F_BOX, fill=RED if danger else INK)
    for i, line in enumerate(body):
        text(draw, (cx, top + 36 + 32 * i), line, F_SUB, fill=GREY)


def path(draw, points, label="", *, color=GREY, two_way=False, label_at=None, dashed=False):
    """꺾은선 하나와 끝의 화살촉. label_at 은 글을 놓을 (x, y) 다."""
    for a, b in zip(points, points[1:]):
        if dashed:
            _dashed_line(draw, a, b, color)
        else:
            draw.line([a, b], fill=color, width=4)
    _head(draw, points[-2], points[-1], color)
    if two_way:
        _head(draw, points[1], points[0], color)
    if label and label_at:
        text(draw, label_at, label, F_EDGE, fill=color, anchor="lm")


def _dashed_line(draw, a, b, color, dash=16, gap=10):
    import math

    length = math.hypot(b[0] - a[0], b[1] - a[1])
    if length == 0:
        return
    ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
    pos = 0.0
    while pos < length:
        end = min(pos + dash, length)
        draw.line(
            [(a[0] + ux * pos, a[1] + uy * pos), (a[0] + ux * end, a[1] + uy * end)],
            fill=color,
            width=4,
        )
        pos = end + gap


def _head(draw, start, end, color):
    import math

    angle = math.atan2(end[1] - start[1], end[0] - start[0])
    size = 16
    points = [
        end,
        (end[0] - size * math.cos(angle - 0.45), end[1] - size * math.sin(angle - 0.45)),
        (end[0] - size * math.cos(angle + 0.45), end[1] - size * math.sin(angle + 0.45)),
    ]
    draw.polygon(points, fill=color)


def dashed_rect(draw, rect, color, radius=22, dash=18, gap=12, width=4):
    """점선 테두리. Pillow 에는 점선이 없어 직접 그립니다."""
    x0, y0, x1, y1 = rect
    for x in range(int(x0) + radius, int(x1) - radius, dash + gap):
        draw.line([(x, y0), (min(x + dash, x1 - radius), y0)], fill=color, width=width)
        draw.line([(x, y1), (min(x + dash, x1 - radius), y1)], fill=color, width=width)
    for y in range(int(y0) + radius, int(y1) - radius, dash + gap):
        draw.line([(x0, y), (x0, min(y + dash, y1 - radius))], fill=color, width=width)
        draw.line([(x1, y), (x1, min(y + dash, y1 - radius))], fill=color, width=width)


def draw_all():
    image = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(image)

    # ------------------------------------------------------------- AWS 영역
    dashed_rect(d, (330, 30, 2270, 860), BLUE)
    text(d, (360, 72), "AWS 클라우드 (서버리스, 서울 리전) · 접수와 제작을 나눈다 · 2026-12-06 최종 배포본", F_TITLE, fill=BLUE, anchor="lm")

    box(d, (30, 255, 290, 395), "사용자", ["브라우저"])
    text(d, (30, 425), "설문 · 참고 자료 · 조회", F_SUB, fill=GREY, anchor="lm")

    box(d, (390, 120, 790, 265), "CloudFront", ["웹용 S3 (화면)", "설문 화면 + 워크스페이스 화면"])
    box(d, (390, 300, 790, 430), "API Gateway", ["HTTP API · 4개 경로", "제출 3 · 조회 1"])
    box(d, (390, 500, 790, 640), "비공개 S3", ["설문 JSON · 참고 자료 원본", "결과 ZIP"])
    box(d, (870, 290, 1270, 440), "generate-folder",
        ["설문 검사 · 202 접수", "하루 한도 (사람별 · 전체)"], accent=True)
    box(d, (870, 500, 1270, 630), "DynamoDB", ["요청 상태 · 버전 · 한도 카운터"])
    box(d, (870, 700, 1270, 820), "get-folder", ["토큰 확인 · 상태 · 버전 조회", "15분 링크 (AI 호출 없음)"], accent=True)
    box(d, (1320, 690, 1650, 810), "CloudWatch · X-Ray", ["로그 · 지표 · 경보 5개"])
    box(d, (1330, 300, 1620, 430), "SQS 대기열", ["제작 대기"])
    box(d, (1330, 500, 1620, 620), "DLQ", ["끝내 못 만든 것"], danger=True)
    box(d, (1690, 280, 2140, 450), "build-folder",
        ["AI 호출 · 글자 뽑기 · ZIP 조립", "메모리 1.5GB · 동시 0~20 자동"], accent=True)
    box(d, (1690, 120, 2140, 240), "Secrets Manager", ["Gemini 키 · Claude 키 (이 함수만 읽기)"])
    box(d, (1690, 505, 2140, 625), "생성 AI API", ["① Gemini 3.8 Flash (기본)", "② 실패 시 Claude Haiku 5.5"])
    box(d, (1690, 680, 2140, 810), "실패 처리", ["AI마다 대기 후 1회 재시도", "둘 다 실패하면 기본 폴더"], danger=True)

    # ----------------------------------------------------------------- 선
    path(d, [(390, 190), (300, 300)], "화면 (HTTPS)", label_at=(110, 205))
    path(d, [(290, 340), (390, 350)], two_way=True)
    path(d, [(790, 350), (870, 350)], "접수", label_at=(800, 318))
    path(d, [(870, 420), (795, 505)], "설문 저장", label_at=(700, 462))
    path(d, [(1070, 440), (1070, 500)], "기록", two_way=True, label_at=(1090, 470))
    path(d, [(1270, 350), (1330, 350)], "넣기", label_at=(1272, 318))
    path(d, [(1475, 430), (1475, 500)], "3회 실패", color=RED, label_at=(1495, 465))
    path(d, [(1620, 350), (1690, 350)], "꺼냄", label_at=(1628, 318))
    path(d, [(1915, 280), (1915, 240)], "키 조회", label_at=(1935, 262))
    path(d, [(1915, 450), (1915, 505)], "설문 · 지침", two_way=True, label_at=(1935, 478))
    path(d, [(1915, 625), (1915, 680)], color=RED)
    path(d, [(1660, 450), (1660, 665), (700, 665), (700, 645)], "ZIP 저장", label_at=(1350, 642))
    path(d, [(1150, 440), (1150, 472), (1295, 472), (1295, 750), (1320, 750)])
    text(d, (1340, 838), "지표 · 로그 (세 함수 모두)", F_EDGE, fill=INK, anchor="lm")
    # 조회: API Gateway → get-folder → DynamoDB 읽기 · S3 ZIP 서명 링크
    path(d, [(790, 400), (830, 400), (830, 760), (870, 760)], "조회", label_at=(838, 560))
    path(d, [(1070, 700), (1070, 634)], "읽기", label_at=(1090, 685))
    path(d, [(870, 800), (760, 800), (760, 645)], "서명 링크", label_at=(770, 830))

    # 참고 자료는 브라우저가 S3 로 바로 올린다 (X-5)
    path(d, [(160, 445), (160, 780), (600, 780), (600, 645)], color=GREEN)
    text(d, (180, 812), "참고 자료는 브라우저가 S3 로 바로 올린다 (서명 10분)",
         F_EDGE, fill=GREEN, anchor="lm")

    # --------------------------------------------------- 경계선과 다운로드
    d.line([(30, 910), (2270, 910)], fill=GREY, width=3)
    text(d, (W / 2, 955),
         "대화 내용 · 첨부 파일 · 터미널 입출력은 이 선을 넘지 않는다. AWS를 거치지 않는다.",
         F_NOTE, fill=GREEN)
    path(d, [(480, 645), (480, 1115)], color=GREY)
    text(d, (500, 880), "ZIP 다운로드 (15분 링크)", F_EDGE, fill=INK, anchor="lm")

    # ------------------------------------------------------------ 내 PC 영역
    dashed_rect(d, (30, 1000, 2270, 1520), GREEN)
    text(d, (530, 1050), "내 PC · 사용자 계정으로 폴더를 쓴다",
         F_TITLE, fill=GREEN, anchor="lm")

    box(d, (70, 1115, 560, 1330), "작업 폴더",
        ["GUIDE.md · SESSION.md", "CLAUDE/AGENTS/GEMINI.md",
         "references/ (원본 + 글자본)", "acp-term/ · 첫 실행 뒤 65MB 이하"])
    box(d, (620, 1115, 1100, 1330), "acp-term 브릿지",
        ["127.0.0.1:18888 (미리보기 18889)", "연결 코드 6자리 · 동시 1개", "WebSocket + ACP + PTY"], accent=True)
    box(d, (1160, 1115, 1690, 1330), "브라우저 워크스페이스",
        ["사이트에서 열림 (/workspace)", "내 PC 브릿지와 WebSocket 연결",
         "[채팅] 탭 · [터미널] 탭 · 미리보기"])
    box(d, (1750, 1115, 2230, 1330), "공식 프로그램",
        ["Claude Code · Codex", "Antigravity CLI (구 Gemini CLI)"])

    path(d, [(560, 1220), (620, 1220)], two_way=True)
    path(d, [(1100, 1220), (1160, 1220)], two_way=True)
    path(d, [(1690, 1220), (1750, 1220)], two_way=True)
    text(d, (590, 1360), "읽기 · 쓰기", F_EDGE, fill=GREY)
    text(d, (1130, 1360), "ws://127.0.0.1", F_EDGE, fill=GREY)
    text(d, (1720, 1360), "ACP · PTY", F_EDGE, fill=GREY)

    # 화면은 사이트에서 온다 (U-1). 선을 길게 끌지 않고 짧게 가리킨다.
    path(d, [(1425, 1000), (1425, 1115)], color=BLUE, dashed=True)
    text(d, (1450, 1050), "화면은 사이트(CloudFront)가 내려준다", F_EDGE, fill=BLUE, anchor="lm")

    # PC 공용 설치 자리 (U-2)
    d.rounded_rectangle((620, 1390, 2230, 1490), radius=14, outline=GREEN, fill=GREEN_FILL, width=3)
    text(d, (1425, 1420),
         "연결 프로그램은 PC 에 한 번만:  %LOCALAPPDATA%" + SLASH + "AgentFolderMaker" + SLASH + "adapters" + SLASH,
         F_BOX, fill=GREEN)
    text(d, (1425, 1458),
         "폴더를 여러 개 받아도 같은 자리를 함께 쓴다. 두 번째 폴더부터는 설치를 기다리지 않는다.",
         F_SUB, fill=GREY)

    return image


def main() -> int:
    global OUT
    if len(sys.argv) > 1:
        OUT = pathlib.Path(sys.argv[1])
    image = draw_all()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    image.save(OUT)
    print(f"그렸습니다: {OUT}  ({OUT.stat().st_size // 1024}KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
