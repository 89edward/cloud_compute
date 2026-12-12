"""X-5 참고 자료 다형식 지원.

여기서 확인하는 것:

- PDF · 워드 · 파워포인트 · 엑셀 · 한글(hwpx) 에서 글자를 뽑는다.
- 확장자를 꾸며도 **내용으로** 형식을 판단한다.
- 실행 파일은 이름을 바꿔도 들어오지 못한다.
- 폴더에는 원본과 글자본이 함께 들어간다.
- AI 프롬프트에 들어가는 분량은 한도 안에서 잘린다.
- 기록(로그)에는 파일 이름도 내용도 남지 않는다.

진짜 docx · pptx · xlsx · hwpx 파일은 ZIP+XML 이므로 테스트 안에서 직접 만든다.
외부 파일에 의존하지 않아야 어느 PC 에서나 같은 결과가 나온다.
"""

from __future__ import annotations

import io
import json
import zipfile

import pytest
from conftest import filled, reference, survey_payload, uploads_event

# --------------------------------------------------------------- 가짜 파일들


def docx_bytes(paragraphs: list[str]) -> bytes:
    body = "".join(
        f"<w:p><w:r><w:t>{line}</w:t></w:r></w:p>" for line in paragraphs
    )
    document = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{body}</w:body></w:document>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", document)
    return buffer.getvalue()


def pptx_bytes(slides: list[list[str]]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        for index, lines in enumerate(slides, start=1):
            text = "".join(f"<a:p><a:r><a:t>{line}</a:t></a:r></a:p>" for line in lines)
            archive.writestr(
                f"ppt/slides/slide{index}.xml",
                '<?xml version="1.0"?>'
                '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
                ' xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
                f"<p:cSld><p:spTree>{text}</p:spTree></p:cSld></p:sld>",
            )
    return buffer.getvalue()


def xlsx_bytes(rows: list[list[str]]) -> bytes:
    shared = [cell for row in rows for cell in row]
    strings = "".join(f"<si><t>{cell}</t></si>" for cell in shared)
    index = 0
    body = ""
    for number, row in enumerate(rows, start=1):
        cells = ""
        for column, _ in enumerate(row):
            letter = chr(ord("A") + column)
            cells += f'<c r="{letter}{number}" t="s"><v>{index}</v></c>'
            index += 1
        body += f'<row r="{number}">{cells}</row>'
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr(
            "xl/sharedStrings.xml",
            '<?xml version="1.0"?>'
            '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            f"{strings}</sst>",
        )
        archive.writestr(
            "xl/worksheets/sheet1.xml",
            '<?xml version="1.0"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            f"<sheetData>{body}</sheetData></worksheet>",
        )
    return buffer.getvalue()


def hwpx_bytes(paragraphs: list[str]) -> bytes:
    body = "".join(f"<hp:p><hp:t>{line}</hp:t></hp:p>" for line in paragraphs)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("mimetype", "application/hwp+zip")
        archive.writestr(
            "Contents/section0.xml",
            '<?xml version="1.0"?>'
            '<hp:sec xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph">'
            f"{body}</hp:sec>",
        )
    return buffer.getvalue()


def pdf_bytes(pages: int = 1) -> bytes:
    """pypdf 가 읽을 수 있는 가장 작은 PDF.

    글자를 그려 넣는 데는 폰트가 필요하고, 폰트를 넣으려면 레이어에 없는 패키지가
    필요하다. 여기서 보려는 것은 "PDF 로 알아보는가 · 글자가 없으면 그렇게
    알려 주는가" 이므로 빈 쪽으로 충분하다.
    """
    pypdf = pytest.importorskip("pypdf")
    writer = pypdf.PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=300, height=300)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\x00IEND\xaeB`\x82"
)
EXE = b"MZ\x90\x00" + b"\x00" * 64


# ----------------------------------------------------------- 형식별 글자 뽑기


@pytest.mark.parametrize(
    "name, data, expected_kind, must_contain",
    [
        ("보고서.docx", docx_bytes(["1장 들어가며", "2장 설계"]), "docx", "2장 설계"),
        ("발표.pptx", pptx_bytes([["표지"], ["본문 한 줄"]]), "pptx", "본문 한 줄"),
        ("표.xlsx", xlsx_bytes([["이름", "점수"], ["홍길동", "90"]]), "xlsx", "홍길동"),
        ("논문.hwpx", hwpx_bytes(["초록", "서론입니다"]), "hwpx", "서론입니다"),
    ],
)
def test_text_is_pulled_out_of_every_office_format(
    agentfolder, name, data, expected_kind, must_contain
):
    found = agentfolder.extract.extract(name, data)
    assert found["kind"] == expected_kind
    assert must_contain in found["text"]
    assert found["text"].startswith(f"# {name} 글자본")


def test_a_pdf_is_read_with_pypdf(agentfolder):
    """내용이 비어 있어도 PDF 로 알아보고, 뽑을 글이 없으면 그렇게 알려 준다."""
    found = agentfolder.extract.extract("빈.pdf", pdf_bytes())
    assert found["kind"] == "pdf"
    # 글자가 없는 PDF(스캔본 등)는 안내만 남고 폴더 만들기는 계속된다.
    assert found["note"] is not None


def test_an_image_is_left_alone(agentfolder):
    """AI 는 그림을 직접 본다. 글자로 바꾸지 않는다."""
    found = agentfolder.extract.extract("사진.png", PNG)
    assert found["kind"] == "png"
    assert found["text"] is None
    assert found["note"] is None


def test_a_plain_text_file_is_its_own_text(agentfolder):
    found = agentfolder.extract.extract("메모.md", "# 제목\n내용".encode("utf-8"))
    assert found["kind"] == "text"
    assert found["text"] is None  # 원본이 곧 글자본이다


# -------------------------------------------------------------- 형식 꾸미기


def test_a_renamed_file_is_judged_by_its_contents(agentfolder):
    """확장자는 믿지 않는다. PDF 라고 이름 붙인 워드는 워드로 본다."""
    found = agentfolder.extract.extract("속임수.pdf", docx_bytes(["진짜는 워드"]))
    assert found["kind"] == "docx"
    assert found["text"] is None
    assert "확장자와 실제 형식이 달라" in found["note"]


def test_an_executable_cannot_sneak_in_under_another_name(agentfolder, object_store, s3):
    """이름 검사와 내용 검사가 둘 다 있다.

    `setup.exe` 는 설문 검사에서 막힌다. `setup.pdf` 로 이름을 바꾸면 설문은
    지나가지만, 제작 단계에서 내용을 보고 버린다.
    """
    assert agentfolder.extract.is_blocked_name("setup.exe")
    assert agentfolder.extract.looks_executable(EXE)

    survey = agentfolder.validation.validate_survey(
        survey_payload(references=[reference("setup.pdf", data=EXE, s3=s3)])
    )
    assert filled(agentfolder, object_store, survey)["references"] == []


# --------------------------------------------------- 폴더에 들어가는 모습


def test_the_folder_gets_the_original_and_the_text_version(agentfolder, object_store, s3):
    data = docx_bytes(["표지", "1장 들어가며"])
    survey = agentfolder.validation.validate_survey(
        survey_payload(references=[reference("보고서.docx", data=data, s3=s3)])
    )
    files = agentfolder.templates.build_files(
        filled(agentfolder, object_store, survey),
        {
            "summary": "요약",
            "mission": "임무",
            "workflow": ["하나"],
            "qualityChecks": ["확인"],
            "guardrails": ["금지"],
            "outputSpec": "형식",
            "firstPrompt": "시작",
        },
        {
            "requestId": "abc123def456789a",
            "version": 1,
            "mode": "ai",
            "createdAt": "2026-12-03T00:00:00Z",
            "modelId": "claude-haiku-5-5",
            "promptVersion": "p1",
            "retentionDays": 30,
        },
    )
    assert files["references/보고서.docx"] == data          # 원본 그대로
    assert "1장 들어가며" in files["references/보고서.docx.md"]  # 글자본

    # GUIDE.md 가 글자본을 먼저 읽으라고 말해 준다 (X-1 과 같은 이유).
    assert "references/보고서.docx.md` 를 먼저 읽는다" in files["GUIDE.md"]

    # ZIP 으로 묶어도 원본 바이트가 상하지 않는다.
    zipped = agentfolder.packaging.build_zip(files)
    assert agentfolder.packaging.read_bytes_from_zip(zipped, "references/보고서.docx") == data


def test_a_missing_upload_does_not_stop_the_folder(agentfolder, object_store):
    """올리기가 끝나지 않았거나 수명이 지난 자료는 빠지고, 나머지는 만들어진다."""
    survey = agentfolder.validation.validate_survey(
        survey_payload(references=[reference("없는것.pdf")])  # s3 에 넣지 않았다
    )
    assert filled(agentfolder, object_store, survey)["references"] == []


# ----------------------------------------------------------- 프롬프트 분량


def test_the_prompt_share_is_truncated(agentfolder, object_store, s3):
    """자료가 길면 프롬프트에는 앞부분만 넣는다. 폴더 안의 글자본은 온전하다."""
    long_text = "클라우드 컴퓨팅 수업 정리입니다. " * 2000
    survey = agentfolder.validation.validate_survey(
        survey_payload(references=[reference("긴것.md", long_text, s3=s3)])
    )
    ref = filled(agentfolder, object_store, survey, prompt_tokens=200)["references"][0]

    assert len(ref["text"]) < len(long_text)
    assert agentfolder.tokens.estimate_tokens(ref["text"]) <= 400
    assert ref["data"].decode("utf-8") == long_text  # 폴더에는 전체가 들어간다


def test_the_prompt_budget_is_shared_across_files(agentfolder, object_store, s3):
    """자료가 여러 개여도 합계가 한도를 넘지 않는다.

    내용은 파일마다 다르게 둔다. 똑같으면 중복으로 빠져 한 개만 남는다.
    """
    survey = agentfolder.validation.validate_survey(
        survey_payload(
            references=[
                reference(f"a{i}.md", f"{i}번 자료 " + "가" * 3000, s3=s3) for i in range(5)
            ]
        )
    )
    refs = filled(agentfolder, object_store, survey, prompt_tokens=300)["references"]
    assert len(refs) == 5
    assert sum(len(r["text"]) for r in refs) <= int(300 * 1.5)


# ----------------------------------------------------------------- 기록


def test_nothing_about_the_files_reaches_the_log(agentfolder, object_store, s3, caplog):
    """개수 · 바이트 · 형식별 개수만 남는다. 이름도 내용도 남지 않는다."""
    secret_name = "비밀_과제계획.docx"
    secret_text = "절대로기록에남으면안되는문장"
    survey = agentfolder.validation.validate_survey(
        survey_payload(references=[reference(secret_name, data=docx_bytes([secret_text]), s3=s3)])
    )
    with caplog.at_level("INFO"):
        filled(agentfolder, object_store, survey)

    written = "\n".join(record.getMessage() for record in caplog.records)
    assert "references_prepared" in written
    assert secret_name not in written
    assert secret_text not in written
    assert "비밀" not in written

    line = json.loads([m for m in written.splitlines() if "references_prepared" in m][0])
    assert line["referenceCount"] == 1
    assert line["referenceKinds"] == {"docx": 1}
    assert line["referenceBytes"] > 0


# ------------------------------------------------------ POST /uploads 경로


def test_the_uploads_route_hands_back_one_signed_post_per_file(app, context, s3):
    response = app.lambda_handler(
        uploads_event([{"name": "보고서.pdf", "size": 1000}, {"name": "표.xlsx", "size": 2000}]),
        context,
    )
    assert response["statusCode"] == 200
    body = json.loads(response["body"])
    assert len(body["uploads"]) == 2
    assert body["expiresInSeconds"] > 0

    # 업로드ID 는 서버가 만든다. **파일마다 다르다.** 한 묶음에 하나만 만들면
    # 설문 검사가 서로 다른 파일을 "같은 파일" 로 본다 (2026-12-04 버그).
    ids = {item["uploadId"] for item in body["uploads"]}
    assert len(ids) == 2
    assert all(len(i) == 32 for i in ids)

    for item in body["uploads"]:
        assert item["url"].startswith("https://")
        assert item["fields"]["key"].startswith("uploads/")
        assert "policy" in item["fields"]


def test_the_signature_carries_the_size_condition(app, context, s3):
    """화면에서 크기를 검사해도 요청은 꾸밀 수 있다. S3 가 직접 거절하게 한다."""
    app.lambda_handler(uploads_event([{"name": "보고서.pdf", "size": 10}]), context)
    assert s3.posts == 1


def test_an_executable_is_refused_before_a_signature_is_made(app, context, s3):
    response = app.lambda_handler(uploads_event([{"name": "setup.exe", "size": 10}]), context)
    assert response["statusCode"] == 400
    assert s3.posts == 0
    message = json.loads(response["body"])["error"]["details"]["fields"][0]["message"]
    assert "실행 파일" in message


def test_the_upload_route_does_not_log_file_names(app, context, s3, caplog):
    with caplog.at_level("INFO"):
        app.lambda_handler(uploads_event([{"name": "비밀_계획.pdf", "size": 1234}]), context)
    written = "\n".join(record.getMessage() for record in caplog.records)
    assert "uploads_issued" in written
    assert "비밀" not in written
    line = json.loads([m for m in written.splitlines() if "uploads_issued" in m][0])
    assert line == {
        "event": "uploads_issued",
        "function": "GenerateFolder",
        "uploadCount": 1,
        "uploadBytes": 1234,
    }


# ------------------------------------------------- 같은 파일 오판정 (2026-12-04)
#
# 증상: 서로 다른 PDF 10개를 올리면 2번째부터 전부 "같은 파일이 두 번 들어
# 있습니다" 로 거절돼 폴더를 만들 수 없었다.
#
# 원인: POST /uploads 가 업로드ID 를 **한 묶음에 하나만** 만들었다. 그래서 한 번에
# 고른 파일이 전부 같은 업로드ID 를 달고 왔고, 설문 검사가 그것을 "같은 파일" 로
# 봤다. 이름도 내용도 다른데 ID 만 같았던 것이다.
#
# 여기 쓰는 가짜 파일은 글 파일이다. PDF · docx 는 만들 때마다 바이트가 조금씩
# 달라질 수 있어(생성 시각 등) "내용이 같다" 를 재는 데 쓰기에 알맞지 않다.


def _note(text: str) -> bytes:
    return text.encode("utf-8")


def test_each_uploaded_file_gets_its_own_id(app, context, s3):
    """파일마다 업로드ID 가 달라야 한다. 이것이 오판정의 진짜 원인이었다."""
    names = [f"{i:02d}-강의자료.pdf" for i in range(10)]
    response = app.lambda_handler(
        uploads_event([{"name": n, "size": 1000 + i} for i, n in enumerate(names)]),
        context,
    )
    assert response["statusCode"] == 200
    uploads = json.loads(response["body"])["uploads"]
    assert len(uploads) == 10

    ids = [u["uploadId"] for u in uploads]
    assert len(set(ids)) == 10, "한 묶음의 파일이 같은 업로드ID 를 받았다"
    assert all(len(i) == 32 for i in ids)
    # 저장 자리도 서로 달라야 한다.
    assert len({u["fields"]["key"] for u in uploads}) == 10


def test_ten_different_files_are_all_accepted(agentfolder):
    """서로 다른 파일 10개 → 하나도 거절되지 않는다. (완료 기준 1)

    버그가 있을 때는 references[0] 만 통과하고 나머지 9개가 모두 걸렸다.
    """
    refs = [
        reference(f"{i:02d}-강의자료.md", data=_note(f"{i}주차 내용"))
        for i in range(10)
    ]
    survey = agentfolder.validation.validate_survey(survey_payload(references=refs))
    assert len(survey["references"]) == 10


def test_the_same_upload_twice_counts_once(agentfolder):
    """같은 업로드ID · 같은 이름이 두 번 → 한 개만 남는다. 거절하지 않는다."""
    once = reference("강의.md", data=_note("같은 자료"))
    survey = agentfolder.validation.validate_survey(
        survey_payload(references=[dict(once), dict(once)])
    )
    assert len(survey["references"]) == 1


def test_same_content_under_two_names_is_kept_once(agentfolder, object_store, s3):
    """내용이 같은 파일 2개 → 1개만 남는다. (완료 기준 2)

    이름도 업로드ID 도 다르므로 설문 검사로는 알 수 없다. 내용을 읽는 제작
    단계에서 가린다.
    """
    same = _note("1주차 클라우드 개요")
    refs = [
        reference("강의자료.md", data=same, s3=s3),
        reference("강의자료-복사본.md", data=same, s3=s3),
        reference("다른자료.md", data=_note("2주차 IAM"), s3=s3),
    ]
    survey = agentfolder.validation.validate_survey(survey_payload(references=refs))
    out = filled(agentfolder, object_store, survey)

    assert len(out["references"]) == 2, "같은 내용이 두 번 들어갔다"
    assert out["referenceDuplicates"] == 1
    kept = [r["originalName"] for r in out["references"]]
    assert kept == ["강의자료.md", "다른자료.md"], "먼저 올린 것을 남긴다"


def test_unreadable_files_are_never_called_duplicates(agentfolder, object_store, s3):
    """내용을 못 읽었거나 비어 있으면 중복으로 판정하지 않는다. (완료 기준 3)

    예전 버그가 이것이었다. 비어 있는 값끼리 같다고 보면 전부 중복이 된다.
    """
    refs = [
        # S3 에 올리지 않았다. 읽을 수 없다.
        reference("못올린1.md", data=_note("ㄱ")),
        reference("못올린2.md", data=_note("ㄴ")),
        reference("읽히는것.md", data=_note("3주차"), s3=s3),
    ]
    survey = agentfolder.validation.validate_survey(survey_payload(references=refs))
    out = filled(agentfolder, object_store, survey)

    # 못 읽은 둘은 빠지지만, 그것은 '중복' 이 아니라 '못 읽음' 이다.
    assert len(out["references"]) == 1
    assert out["referenceDuplicates"] == 0


def test_a_dropped_duplicate_does_not_block_the_folder(agentfolder, object_store, s3):
    """진짜 중복이어도 폴더는 만들어진다. (완료 기준 2)"""
    same = _note("같은 내용")
    refs = [
        reference("가.md", data=same, s3=s3),
        reference("나.md", data=same, s3=s3),
    ]
    survey = agentfolder.validation.validate_survey(survey_payload(references=refs))
    out = filled(agentfolder, object_store, survey)
    files = agentfolder.templates.build_files(out, _instructions(), _meta())

    assert "references/가.md" in files
    assert "references/나.md" not in files


def test_the_duplicate_count_stays_out_of_the_logs(agentfolder, object_store, s3, caplog):
    """중복을 세도 파일 이름 · 내용은 기록에 남기지 않는다."""
    same = _note("같은내용입니다")
    refs = [
        reference("가나다.md", data=same, s3=s3),
        reference("라마바.md", data=same, s3=s3),
    ]
    survey = agentfolder.validation.validate_survey(survey_payload(references=refs))
    with caplog.at_level("INFO"):
        filled(agentfolder, object_store, survey)

    written = chr(10).join(record.getMessage() for record in caplog.records)
    line = json.loads([m for m in written.splitlines() if "references_prepared" in m][0])
    assert line["referenceDuplicates"] == 1
    for secret in ("가나다", "라마바", "같은내용입니다"):
        assert secret not in written


def _instructions() -> dict:
    return {
        "summary": "요약",
        "mission": "임무",
        "workflow": ["하나"],
        "qualityChecks": ["확인"],
        "guardrails": ["금지"],
        "outputSpec": "형식",
        "firstPrompt": "시작",
    }


def _meta() -> dict:
    return {
        "requestId": "a1b2c3d4",
        "version": 1,
        "mode": "ai",
        "createdAt": 1700000000,
        "modelId": "test",
        "promptVersion": "v1",
        "retentionDays": 30,
        "allowedOrigins": ["https://example.cloudfront.net"],
    }


def test_the_whole_path_from_uploads_to_survey_takes_ten_files(app, context, agentfolder):
    """진짜 버그 경로: /uploads 로 받은 ID 를 그대로 설문에 실어 보낸다.

    화면이 하는 일과 같다. 예전에는 여기서 references[1] 부터 전부 거절됐다.
    """
    names = [
        "10-Signal.pdf",
        "09-Pipe-wostr.pdf",
        "darknet-analysis-lecture.pdf",
        "Darknet-System Programming Manual.pdf",
        "producer-consumer-circular-queue.pdf",
        "produccer-consumer-semaphore.pdf",
        "08-Dynamic Memory Management (3).pdf",
        "(배포용)추가 프로그래밍 자료(시스템 프로그래밍) (1).pdf",
        "07-Process Management (2).pdf",
        "06-Threads.pdf",
    ]
    issued = json.loads(
        app.lambda_handler(
            uploads_event([{"name": n, "size": 2000 + i} for i, n in enumerate(names)]),
            context,
        )["body"]
    )["uploads"]

    refs = [
        {"name": slot["name"], "uploadId": slot["uploadId"], "bytes": 2000 + i}
        for i, slot in enumerate(issued)
    ]
    survey = agentfolder.validation.validate_survey(survey_payload(references=refs))
    assert len(survey["references"]) == 10, "설문 검사가 서로 다른 파일을 같은 파일로 봤다"
