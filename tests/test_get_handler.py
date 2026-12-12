"""GET /folders/{requestId} - 재조회."""

from __future__ import annotations

from conftest import (
    body_of,
    create_event,
    get_event,
    reference,
    regenerate_event,
    settle,
    survey_payload,
)


def _created(app, context):
    """접수(202) 한 뒤 제작까지 돌린다. 조회 시험의 출발점."""
    response = app.lambda_handler(create_event(), context)
    assert response["statusCode"] == 202
    body = body_of(response)
    token = body["managementToken"]
    return body["requestId"], token, settle(app, context, body)


def test_lookup_returns_the_latest_completed_version_with_a_fresh_link(app, get_app, context):
    request_id, token, created = _created(app, context)

    response = get_app.lambda_handler(get_event(request_id, token), context)
    body = body_of(response)

    assert response["statusCode"] == 200
    assert body["status"] == "COMPLETED"
    assert body["version"] == 1
    assert body["isFallback"] is False
    assert body["preview"]["files"] == created["preview"]["files"]
    assert body["download"]["expiresInSeconds"] == 900
    assert f"requests/{request_id}/v00001/agent-folder.zip" in body["download"]["url"]
    assert body["versions"] == [
        {
            "version": 1,
            "status": "COMPLETED",
            "mode": "ai",
            "isFallback": False,
            "createdAt": body["versions"][0]["createdAt"],
            "completedAt": body["versions"][0]["completedAt"],
        }
    ]


def test_lookup_does_not_call_the_model(app, get_app, context):
    request_id, token, _ = _created(app, context)
    calls_after_create = app.anthropic_client.call_count

    for _ in range(3):
        assert get_app.lambda_handler(get_event(request_id, token), context)["statusCode"] == 200

    assert app.anthropic_client.call_count == calls_after_create == 1


def test_an_expired_link_is_replaced_by_a_new_one_for_the_same_version(app, get_app, context):
    request_id, token, created = _created(app, context)
    first_url = created["download"]["url"]

    # The browser's 15 minute URL has run out; the record itself is still there.
    again = body_of(get_app.lambda_handler(get_event(request_id, token), context))

    assert again["version"] == created["version"]
    assert f"requests/{request_id}/v00001/agent-folder.zip" in again["download"]["url"]
    assert again["download"]["url"] != first_url, "만료된 링크를 그대로 돌려주지 않는다"
    assert again["download"]["fileName"] == created["download"]["fileName"]
    assert again["download"]["expiresInSeconds"] == 900


def test_a_wrong_token_is_rejected(app, get_app, context):
    request_id, _, _ = _created(app, context)
    response = get_app.lambda_handler(get_event(request_id, "wrong-token"), context)
    assert response["statusCode"] == 401
    assert body_of(response)["error"]["code"] == "invalid_token"


def test_a_missing_authorization_header_is_rejected(app, get_app, context):
    request_id, _, _ = _created(app, context)
    response = get_app.lambda_handler(get_event(request_id, None), context)
    assert response["statusCode"] == 401


def test_an_unknown_request_is_not_found(get_app, context):
    response = get_app.lambda_handler(get_event("0123456789abcdef01", "any-token"), context)
    assert response["statusCode"] == 404


def test_an_expired_record_is_gone(app, get_app, context, table):
    request_id, token, _ = _created(app, context)
    table.items[(f"REQ#{request_id}", "META")]["expiresAt"] = 1

    response = get_app.lambda_handler(get_event(request_id, token), context)
    assert response["statusCode"] == 410
    assert body_of(response)["error"]["code"] == "expired"


def test_an_expired_version_row_is_gone_even_before_the_ttl_sweep(app, get_app, context, table):
    request_id, token, _ = _created(app, context)
    table.items[(f"REQ#{request_id}", "V#00001")]["expiresAt"] = 1

    response = get_app.lambda_handler(get_event(request_id, token, version=1), context)
    assert response["statusCode"] == 410


def test_an_earlier_version_can_still_be_downloaded_after_a_regenerate(app, get_app, context):
    request_id, token, _ = _created(app, context)
    app.anthropic_client.behaviours = ["ok"]
    regenerated = settle(
        app, context, body_of(app.lambda_handler(regenerate_event(request_id, token), context))
    )
    assert regenerated["version"] == 2

    latest = body_of(get_app.lambda_handler(get_event(request_id, token), context))
    assert latest["version"] == 2
    assert latest["latestVersion"] == 2
    assert [v["version"] for v in latest["versions"]] == [1, 2]

    old = body_of(get_app.lambda_handler(get_event(request_id, token, version=1), context))
    assert old["version"] == 1
    assert old["status"] == "COMPLETED"
    assert f"requests/{request_id}/v00001/agent-folder.zip" in old["download"]["url"]


def test_an_unknown_version_is_not_found(app, get_app, context):
    request_id, token, _ = _created(app, context)
    response = get_app.lambda_handler(get_event(request_id, token, version=7), context)
    assert response["statusCode"] == 404


def test_a_bad_version_value_is_rejected(app, get_app, context):
    request_id, token, _ = _created(app, context)
    event = get_event(request_id, token)
    event["queryStringParameters"] = {"version": "../../etc"}
    response = get_app.lambda_handler(event, context)
    assert response["statusCode"] == 400


def test_a_processing_version_returns_status_only(app, get_app, context, table):
    request_id, token, _ = _created(app, context)
    row = table.items[(f"REQ#{request_id}", "V#00001")]
    row["status"] = "PROCESSING"

    body = body_of(get_app.lambda_handler(get_event(request_id, token), context))
    assert body["status"] == "PROCESSING"
    assert "download" not in body
    assert "preview" not in body
    assert "처리 중" in body["message"]


def test_a_fallback_version_is_flagged_in_the_lookup(app, get_app, context):
    app.anthropic_client.behaviours = ["overloaded", "overloaded"]
    created = settle(app, context, body_of(app.lambda_handler(create_event(), context)))
    assert created["isFallback"] is True

    body = body_of(
        get_app.lambda_handler(get_event(created["requestId"], created["managementToken"]), context)
    )
    assert body["isFallback"] is True
    assert body["mode"] == "fallback"
    # 접수 응답에는 결과가 없으므로, 기본 폴더로 끝났다는 설명은 조회가 한다.
    assert "기본 폴더" in body["notice"]


def test_only_the_recorded_key_is_signed(app, get_app, context, table):
    """클라이언트가 보낸 키로 서명하지 않는다 - 기록된 키만 서명한다."""
    request_id, token, _ = _created(app, context)
    row = table.items[(f"REQ#{request_id}", "V#00001")]
    row["zipKey"] = "requests/other-request/v00001/agent-folder.zip"

    response = get_app.lambda_handler(get_event(request_id, token), context)
    assert response["statusCode"] == 404, "다른 요청의 키는 서명 대상이 아니다"


def test_the_lookup_response_only_echoes_an_allowed_origin(app, get_app, context):
    request_id, token, _ = _created(app, context)
    event = get_event(request_id, token)
    event["headers"]["origin"] = "https://attacker.example"
    response = get_app.lambda_handler(event, context)
    assert "Access-Control-Allow-Origin" not in response["headers"]


def test_the_lookup_never_writes_to_the_table(app, get_app, context, table):
    request_id, token, _ = _created(app, context)
    table.calls.clear()
    get_app.lambda_handler(get_event(request_id, token), context)
    assert set(table.calls) <= {"get_item", "query"}, "조회 함수는 쓰기 호출을 하지 않는다"


def test_a_dynamodb_outage_is_not_reported_as_an_unhandled_error(app, get_app, context, table, monkeypatch):
    request_id, token, _ = _created(app, context)

    from botocore.exceptions import ClientError

    def boom(**kwargs):
        raise ClientError(
            {"Error": {"Code": "InternalServerError", "Message": "try again"}}, "GetItem"
        )

    monkeypatch.setattr(table, "get_item", boom)
    response = get_app.lambda_handler(get_event(request_id, token), context)

    assert response["statusCode"] == 503
    assert body_of(response)["error"]["code"] == "dependency_failed"


def test_a_dropped_duplicate_is_explained_on_the_result_screen(app, get_app, context, s3):
    """내용이 같은 자료를 빼고 만들었으면 결과 화면이 그렇게 말한다.

    거절하지 않는다. 폴더는 정상으로 만들어지고 안내만 붙는다 (2026-12-04).
    """
    same = "1주차 클라우드 개요".encode("utf-8")
    survey = survey_payload(
        references=[
            reference("강의자료.md", data=same, s3=s3),
            reference("강의자료-복사본.md", data=same, s3=s3),
        ]
    )
    created = settle(app, context, body_of(app.lambda_handler(create_event(survey), context)))

    body = body_of(
        get_app.lambda_handler(get_event(created["requestId"], created["managementToken"]), context)
    )
    assert body["status"] == "COMPLETED", "중복 때문에 폴더 만들기가 막혔다"
    assert "같은 파일 1개" in body["notice"]


def test_no_notice_when_every_file_is_different(app, get_app, context, s3):
    """서로 다른 자료만 올리면 중복 안내가 뜨지 않는다."""
    survey = survey_payload(
        references=[
            reference("가.md", data="1주차".encode("utf-8"), s3=s3),
            reference("나.md", data="2주차".encode("utf-8"), s3=s3),
        ]
    )
    created = settle(app, context, body_of(app.lambda_handler(create_event(survey), context)))

    body = body_of(
        get_app.lambda_handler(get_event(created["requestId"], created["managementToken"]), context)
    )
    assert body["status"] == "COMPLETED"
    assert "같은 파일" not in (body.get("notice") or "")
