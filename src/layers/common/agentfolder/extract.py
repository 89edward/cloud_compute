"""참고 자료에서 AI 가 읽을 글자를 뽑는다 (X-5).

사용자가 올린 PDF · 한글 · 워드 · 발표 자료 · 표에서 글자만 뽑아
`<원래 이름>.md` 글자본을 만든다. 원본은 그대로 ZIP 에 들어가고, 글자본은
AI 가 먼저 읽는 파일이다. 브릿지 업로드(P1-2)와 같은 이름 규칙이다.

**확장자를 믿지 않는다.** 파일 앞부분의 서명(magic bytes)으로 실제 형식을 본다.
확장자만 `.pdf` 로 바꾼 글자 파일은 글자 뽑기를 건너뛰고 원본만 넣는다.

**글자를 못 뽑아도 폴더 만들기는 실패시키지 않는다.** 스캔본 PDF, 암호 걸린
문서, 깨진 파일이 들어와도 글자본 맨 위에 사정을 적고 넘어간다.

왜 표준 라이브러리로 뽑는가
---------------------------
DOCX · PPTX · XLSX · HWPX 는 모두 ZIP 안에 XML 이 든 형식이다. 그래서
`zipfile` + `xml.etree` 만으로 글자를 뽑을 수 있다. python-docx · python-pptx 는
`lxml`(C 확장)을 끌고 오는데, Windows 에서 `sam build` 를 하면 Lambda(arm64) 에서
돌지 않는 휠이 들어간다. 그 위험을 지려고 라이브러리를 더하는 것보다, 같은 결과를
내는 표준 라이브러리 쪽이 낫다고 보았다.

PDF(`pypdf`)와 HWP(`olefile`)는 표준 라이브러리로 안 되고, 둘 다 순수 파이썬이라
휠 문제가 없다.
"""

from __future__ import annotations

import io
import re
import zipfile
from typing import Any
from xml.etree import ElementTree

# --------------------------------------------------------------- 받지 않는 것

# 더블클릭하면 실행되는 파일. 이것만 거절하고 나머지는 모두 받는다.
BLOCKED_SUFFIXES = (
    ".exe", ".msi", ".bat", ".cmd", ".com", ".scr", ".ps1",
    ".vbs", ".wsf", ".lnk", ".dll", ".jar", ".reg",
)

# ------------------------------------------------------------------ 한도

#: 글자본 하나에 담는 최대 글자 수. 넘으면 앞부분만 넣고 맨 위에 적는다.
MAX_TEXT_CHARS = 2_000_000
#: PDF 에서 읽는 최대 쪽 수.
MAX_PDF_PAGES = 500
#: XLSX 시트 하나에서 읽는 최대 행 수.
MAX_SHEET_ROWS = 1_000

TRUNCATED_NOTE = "> 자료가 길어 앞부분만 뽑았습니다. 전체는 원본 파일을 보세요.\n\n"
FAILED_NOTE = "> 글자를 뽑지 못했습니다. 원본 파일을 직접 보세요.\n\n"
PARTIAL_HWP_NOTE = "> 한글 파일에서 앞부분만 뽑았습니다. 전체는 원본을 보세요.\n\n"

# --------------------------------------------------------------- 형식 알아내기

#: 파일 앞 서명으로 알아내는 형식. 확장자는 참고만 한다.
_ZIP_MAGIC = b"PK\x03\x04"
_OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_IMAGE_MAGIC = {
    b"\x89PNG\r\n\x1a\n": "png",
    b"\xff\xd8\xff": "jpeg",
    b"GIF87a": "gif",
    b"GIF89a": "gif",
}


def is_blocked_name(name: str) -> bool:
    """실행 파일 확장자인지 본다."""
    return str(name or "").lower().endswith(BLOCKED_SUFFIXES)


def looks_executable(data: bytes) -> bool:
    """Windows 실행 파일(MZ) · ELF 서명인지 본다. 확장자를 바꿔도 걸린다."""
    return data[:2] == b"MZ" or data[:4] == b"\x7fELF"


def _zip_kind(data: bytes) -> str:
    """ZIP 안을 들여다보고 어떤 문서인지 가린다."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as bundle:
            names = set(bundle.namelist())
    except Exception:  # noqa: BLE001
        return "zip"
    if any(n.startswith("word/") for n in names):
        return "docx"
    if any(n.startswith("ppt/") for n in names):
        return "pptx"
    if any(n.startswith("xl/") for n in names):
        return "xlsx"
    if any(n.startswith("Contents/") for n in names) or "mimetype" in names:
        return "hwpx"
    return "zip"


def sniff(data: bytes) -> str:
    """파일 앞부분으로 실제 형식을 알아낸다.

    돌려주는 값: pdf · docx · pptx · xlsx · hwpx · hwp · png · jpeg · gif ·
    webp · zip · text · binary
    """
    if not data:
        return "binary"
    if data[:5] == b"%PDF-":
        return "pdf"
    if data[:8] == _OLE_MAGIC:
        return "hwp"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    for magic, kind in _IMAGE_MAGIC.items():
        if data[: len(magic)] == magic:
            return kind
    if data[:4] == _ZIP_MAGIC:
        return _zip_kind(data)
    # 글자 파일인지 본다. 널 바이트가 있으면 글자가 아니다.
    if b"\x00" in data[:8192]:
        return "binary"
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return "binary"
    return "text"


def suffix_of(name: str) -> str:
    text = str(name or "")
    dot = text.rfind(".")
    return text[dot:].lower() if dot >= 0 else ""


#: 확장자가 이 중 하나면 "원본이 곧 글자" 라서 글자본을 만들지 않는다.
TEXT_SUFFIXES = {
    ".md", ".txt", ".csv", ".tsv", ".json", ".xml", ".yml", ".yaml", ".log",
    ".c", ".h", ".cpp", ".cc", ".hpp", ".py", ".java", ".js", ".mjs", ".cjs",
    ".ts", ".tsx", ".jsx", ".css", ".html", ".htm", ".sql", ".sh", ".r",
    ".go", ".rs", ".kt", ".swift", ".rb", ".php", ".ini", ".toml", ".cfg",
}

#: 글자본을 만들 수 있는 형식.
EXTRACTABLE = {"pdf", "docx", "pptx", "xlsx", "hwpx", "hwp"}


# --------------------------------------------------------------- 글자 뽑기


def _clip(text: str) -> tuple[str, bool]:
    """너무 길면 앞부분만 남긴다."""
    if len(text) <= MAX_TEXT_CHARS:
        return text, False
    return text[:MAX_TEXT_CHARS], True


def _tidy(text: str) -> str:
    """빈 줄이 끝없이 이어지지 않게 다듬는다."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+\n", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _from_pdf(data: bytes) -> tuple[str, bool]:
    from pypdf import PdfReader  # 레이어에 넣는 순수 파이썬 패키지

    reader = PdfReader(io.BytesIO(data))
    if getattr(reader, "is_encrypted", False):
        try:
            reader.decrypt("")
        except Exception:  # noqa: BLE001
            raise ValueError("암호가 걸린 PDF 입니다.")
    pages = reader.pages[:MAX_PDF_PAGES]
    cut = len(reader.pages) > MAX_PDF_PAGES
    out = []
    for number, page in enumerate(pages, 1):
        try:
            body = page.extract_text() or ""
        except Exception:  # noqa: BLE001
            body = ""
        if body.strip():
            out.append(f"## {number}쪽\n\n{body.strip()}")
    return "\n\n".join(out), cut


def _xml_text(blob: bytes, tags: tuple[str, ...], breaks: tuple[str, ...] = ()) -> list[str]:
    """XML 에서 주어진 태그의 글자만 차례대로 모은다.

    태그 이름은 네임스페이스를 떼고 비교한다. `w:t` 든 `a:t` 든 `t` 로 본다.
    """
    try:
        root = ElementTree.fromstring(blob)
    except ElementTree.ParseError:
        return []
    out: list[str] = []
    for node in root.iter():
        local = node.tag.rsplit("}", 1)[-1]
        if local in tags and node.text:
            out.append(node.text)
        elif local in breaks:
            out.append("\n")
    return out


def _from_docx(data: bytes) -> tuple[str, bool]:
    with zipfile.ZipFile(io.BytesIO(data)) as bundle:
        names = [n for n in bundle.namelist() if n == "word/document.xml"]
        if not names:
            raise ValueError("문서 본문을 찾지 못했습니다.")
        blob = bundle.read(names[0])
    # w:t 는 글자, w:p 는 문단 끝, w:tab 은 표 칸 구분.
    pieces = _xml_text(blob, ("t",), ("p", "br", "tab"))
    return _tidy("".join(pieces)), False


def _from_pptx(data: bytes) -> tuple[str, bool]:
    out: list[str] = []
    with zipfile.ZipFile(io.BytesIO(data)) as bundle:
        slides = sorted(
            n for n in bundle.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)
        )
        slides.sort(key=lambda n: int(re.search(r"(\d+)", n.rsplit("/", 1)[-1]).group(1)))
        for number, name in enumerate(slides, 1):
            body = _tidy("".join(_xml_text(bundle.read(name), ("t",), ("p", "br"))))
            notes_name = f"ppt/notesSlides/notesSlide{number}.xml"
            notes = ""
            if notes_name in bundle.namelist():
                notes = _tidy("".join(_xml_text(bundle.read(notes_name), ("t",), ("p", "br"))))
            if not body and not notes:
                continue
            block = [f"## {number}번 슬라이드"]
            if body:
                block.append(body)
            if notes:
                block.append(f"**발표자 메모**\n\n{notes}")
            out.append("\n\n".join(block))
    return "\n\n".join(out), False


def _shared_strings(bundle: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in bundle.namelist():
        return []
    try:
        root = ElementTree.fromstring(bundle.read("xl/sharedStrings.xml"))
    except ElementTree.ParseError:
        return []
    out = []
    for item in root:
        pieces = [node.text or "" for node in item.iter() if node.tag.endswith("}t")]
        out.append("".join(pieces))
    return out


def _from_xlsx(data: bytes) -> tuple[str, bool]:
    out: list[str] = []
    cut = False
    with zipfile.ZipFile(io.BytesIO(data)) as bundle:
        strings = _shared_strings(bundle)
        sheets = sorted(
            n for n in bundle.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)
        )
        sheets.sort(key=lambda n: int(re.search(r"(\d+)", n.rsplit("/", 1)[-1]).group(1)))
        for number, name in enumerate(sheets, 1):
            try:
                root = ElementTree.fromstring(bundle.read(name))
            except ElementTree.ParseError:
                continue
            rows: list[str] = []
            for row in root.iter():
                if not row.tag.endswith("}row"):
                    continue
                if len(rows) >= MAX_SHEET_ROWS:
                    cut = True
                    break
                cells = []
                for cell in row:
                    kind = cell.get("t")
                    value = ""
                    for child in cell:
                        if child.tag.endswith("}v"):
                            value = child.text or ""
                        elif child.tag.endswith("}is"):
                            value = "".join(
                                node.text or "" for node in child.iter() if node.tag.endswith("}t")
                            )
                    if kind == "s" and value.isdigit():
                        index = int(value)
                        value = strings[index] if index < len(strings) else ""
                    cells.append(value)
                while cells and not cells[-1]:
                    cells.pop()
                if cells:
                    rows.append(" | ".join(cells))
            if rows:
                out.append(f"## {number}번 시트\n\n" + "\n".join(rows))
    return "\n\n".join(out), cut


def _from_hwpx(data: bytes) -> tuple[str, bool]:
    out: list[str] = []
    with zipfile.ZipFile(io.BytesIO(data)) as bundle:
        sections = sorted(
            n for n in bundle.namelist() if re.search(r"section\d+\.xml$", n, re.I)
        )
        for name in sections:
            # 한글 HWPX 본문도 글자는 `t` 태그에 들어 있다.
            out.append(_tidy("".join(_xml_text(bundle.read(name), ("t",), ("p",)))))
    body = _tidy("\n\n".join(piece for piece in out if piece))
    if not body:
        raise ValueError("본문을 찾지 못했습니다.")
    return body, False


def _from_hwp(data: bytes) -> tuple[str, bool]:
    import olefile  # 레이어에 넣는 순수 파이썬 패키지

    with olefile.OleFileIO(io.BytesIO(data)) as ole:
        if not ole.exists("PrvText"):
            raise ValueError("미리보기 글자가 없습니다.")
        raw = ole.openstream("PrvText").read()
    # PrvText 는 UTF-16LE 미리보기다. 문서 앞부분만 들어 있다.
    return _tidy(raw.decode("utf-16-le", errors="ignore")), True


_READERS = {
    "pdf": _from_pdf,
    "docx": _from_docx,
    "pptx": _from_pptx,
    "xlsx": _from_xlsx,
    "hwpx": _from_hwpx,
    "hwp": _from_hwp,
}


def extract(name: str, data: bytes) -> dict[str, Any]:
    """파일 하나를 보고 무엇을 ZIP 에 넣을지 정한다.

    돌려주는 것::

        {
          "kind": "pdf",            # 실제로 알아낸 형식
          "text": "…" 또는 None,    # 글자본 내용 (없으면 None)
          "note": "…" 또는 None,    # 사용자에게 보여 줄 안내
          "truncated": False,
        }
    """
    kind = sniff(data)
    suffix = suffix_of(name)

    # 확장자가 글자 파일이고 실제로도 글자면 원본이 곧 글자본이다.
    if kind == "text" and suffix in TEXT_SUFFIXES:
        return {"kind": "text", "text": None, "note": None, "truncated": False}

    if kind not in EXTRACTABLE:
        if kind in {"png", "jpeg", "gif", "webp"}:
            # AI 가 그림을 직접 볼 수 있다. 글자로 바꾸지 않는다.
            return {"kind": kind, "text": None, "note": None, "truncated": False}
        note = (
            f"{name}: 글자를 뽑지 못해 원본만 넣었습니다."
            if suffix not in TEXT_SUFFIXES
            else None
        )
        return {"kind": kind, "text": None, "note": note, "truncated": False}

    # 확장자와 실제 형식이 다르면 알려 주고 글자 뽑기는 건너뛴다.
    expected = {
        ".pdf": "pdf", ".docx": "docx", ".pptx": "pptx",
        ".xlsx": "xlsx", ".hwpx": "hwpx", ".hwp": "hwp",
    }.get(suffix)
    if expected and expected != kind:
        return {
            "kind": kind,
            "text": None,
            "note": f"{name}: 확장자와 실제 형식이 달라 원본만 넣었습니다.",
            "truncated": False,
        }

    try:
        body, cut = _READERS[kind](data)
    except Exception as error:  # noqa: BLE001
        # 스캔본 · 암호 · 손상. 폴더 만들기는 계속한다.
        return {
            "kind": kind,
            "text": FAILED_NOTE + f"({error})\n",
            "note": f"{name}: 글자를 뽑지 못했습니다. 원본을 직접 보세요.",
            "truncated": False,
        }

    body = _tidy(body)
    if not body:
        return {
            "kind": kind,
            "text": FAILED_NOTE,
            "note": f"{name}: 글자가 없는 자료입니다(스캔본일 수 있습니다). 원본을 직접 보세요.",
            "truncated": False,
        }

    body, clipped = _clip(body)
    head = f"# {name} 글자본\n\n"
    if kind == "hwp":
        head += PARTIAL_HWP_NOTE
    if cut or clipped:
        head += TRUNCATED_NOTE
    return {
        "kind": kind,
        "text": head + body + "\n",
        "note": None,
        "truncated": bool(cut or clipped),
    }
