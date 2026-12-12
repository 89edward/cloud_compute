"""POST /folders 와 POST /folders/{requestId}/regenerate."""

from __future__ import annotations

import json

from conftest import (
    FakeContext,
    body_of,
    create_event,
    freeze_version_started,
    reference,
    regenerate_event,
    settle,
    survey_payload,
)


def _create(app, context, **kwargs):
    """접수한 뒤 제작까지 돌려, 끝난 폴더의 내용을 함께 돌려준다.

    접수는 202 다. 폴더는 대기열을 거쳐 build-folder 가 만든다.
    """
    response = app.lambda_handler(create_event(**kwargs), context)
    status = response["statusCode"]
    body = body_of(response)
    if status == 202:
        body = settle(app, context, body)
    return status, body


def _accept_only(app, context, **kwargs):
    """제작은 돌리지 않고 접수 응답만 본다."""
    response = app.lambda_handler(create_event(**kwargs), context)
    return response["statusCode"], body_of(response)


# ----------------------------------------------------------------- 정상 생성


def test_submitting_the_survey_returns_a_zip_a_token_and_a_preview(app, context, s3, table):
    status, body = _create(app, context)

    assert status == 202
    assert body["status"] == "COMPLETED"
    assert body["mode"] == "ai" and body["isFallback"] is False
    assert body["version"] == 1
    assert len(body["managementToken"]) > 20
    assert body["download"]["expiresInSeconds"] == 900
    assert body["download"]["url"].startswith("https://")
    assert "GUIDE.md" in body["preview"]["files"]
    assert "CLAUDE.md" in body["preview"]["files"] and "AGENTS.md" in body["preview"]["files"]

    zip_key = f"requests/{body['requestId']}/v00001/agent-folder.zip"
    assert zip_key in s3.objects
    assert f"requests/{body['requestId']}/v00001/input.json" in s3.objects
    assert app.anthropic_client.call_count == 1

    row = table.items[(f"REQ#{body['requestId']}", "V#00001")]
    assert row["status"] == "COMPLETED"
    assert row["zipKey"] == zip_key
    assert row["modelId"] == "claude-haiku-5-5"
    assert row["promptVersion"] == "p1"
    assert row["expiresAt"] > 0


def test_the_zip_holds_every_tool_file_and_the_users_request(app, context, s3, agentfolder):
    """Gemini 만 골랐어도 세 도구 파일이 다 들어간다 (도구를 바꿔도 이어 하기)."""
    survey = survey_payload(
        tools=["gemini-cli"], task="졸업 과제 발표 자료를 만들고 대본을 쓴다. 발표는 10분이고 청중은 비전공자다."
    )
    status, body = _create(app, context, survey=survey)
    assert status == 202

    data = s3.objects[f"requests/{body['requestId']}/v00001/agent-folder.zip"]
    names = agentfolder.packaging.list_zip(data)
    for name in ("CLAUDE.md", "AGENTS.md", "GEMINI.md"):
        assert name in names
    guide = agentfolder.packaging.read_from_zip(data, "GUIDE.md")
    assert survey["task"] in guide
    assert "SESSION.md" in agentfolder.packaging.read_from_zip(data, "GEMINI.md")
    # 고른 도구가 미리보기 앞에 온다. 셋을 다 보여 주되 순서는 설문대로.
    assert body["preview"]["tools"][0] == "gemini-cli"
    assert sorted(body["preview"]["tools"]) == ["claude-code", "codex", "gemini-cli"]


def test_the_management_token_is_only_stored_as_a_hash(app, context, table):
    status, body = _create(app, context)
    assert status == 202
    meta = table.items[(f"REQ#{body['requestId']}", "META")]
    assert "tokenHash" in meta and len(meta["tokenHash"]) == 64
    dumped = json.dumps(list(table.items.values()), ensure_ascii=False)
    assert body["managementToken"] not in dumped


def test_the_token_never_appears_in_the_download_url(app, context):
    status, body = _create(app, context)
    assert status == 202
    assert body["managementToken"] not in body["download"]["url"]


# ------------------------------------------------------------- 입력 오류 경로


def test_an_invalid_survey_returns_the_fields_to_fix_without_calling_the_model(app, context):
    status, body = _create(app, context, survey=survey_payload(task="짧음", tools=[]))
    assert status == 400
    assert body["error"]["code"] == "invalid_survey"
    assert {f["field"] for f in body["error"]["details"]["fields"]} == {"task", "tools"}
    assert app.anthropic_client.call_count == 0


def test_an_oversized_input_is_rejected_with_shrink_guidance(app, context, monkeypatch):
    """413 길이 살아 있는지 본다.

    X-5 뒤로 참고 자료 본문은 설문을 타고 오지 않는다(업로드ID 만 온다). 설문 글은
    항목마다 500자 상한이 있어 기본 한도 6000토큰을 넘길 수 없다. 그래서 한도를
    낮춰서 본다. 자료 분량은 제작 단계에서 잘라 넣는다
    (`references.PROMPT_TOKEN_BUDGET`).
    """
    monkeypatch.setattr(app._DEPS.cfg, "max_input_tokens", 50)
    status, body = _create(app, context, survey=survey_payload())
    assert status == 413
    assert body["error"]["code"] == "input_too_large"
    assert body["error"]["details"]["hints"]
    assert app.anthropic_client.call_count == 0


def test_a_missing_idempotency_key_is_rejected(app, context):
    event = create_event()
    event["body"] = json.dumps({"survey": survey_payload()}, ensure_ascii=False)
    response = app.lambda_handler(event, context)
    assert response["statusCode"] == 400
    assert body_of(response)["error"]["details"]["fields"][0]["field"] == "idempotencyKey"


# --------------------------------------------------------------- 멱등 · 복구


def test_a_duplicate_submit_returns_the_same_version_without_a_second_model_call(app, context):
    key = "duplicate-submit-key-0001"
    first_status, first = _create(app, context, idempotency_key=key)
    app.anthropic_client.behaviours = ["ok"]
    second_status, second = _create(app, context, idempotency_key=key)

    # 접수는 202, 이미 끝난 것을 다시 물으면 결과와 함께 200.
    assert first_status == 202 and second_status == 200
    assert second["requestId"] == first["requestId"]
    assert second["version"] == first["version"] == 1
    assert second["idempotentReplay"] is True
    assert second.get("managementTokenReturned") is False
    assert app.anthropic_client.call_count == 1, "중복 제출로 모델이 다시 호출되면 이중 과금입니다"


def test_a_retry_while_the_first_run_is_still_processing_returns_202(app, context, table):
    """아직 만드는 중이면 오류 대신 같은 접수 결과를 돌려준다.

    예전에는 409 였다. 대기열 구조에서는 "처리 중" 이 정상이고, 화면은 조회로
    따라가면 된다. 사용자에게 오류를 보일 이유가 없다.
    """
    key = "still-processing-key-0001"
    status, body = _create(app, context, idempotency_key=key)
    assert status == 202
    # 아직 안 끝난 것처럼 되돌려 둔다
    table.items[(f"REQ#{body['requestId']}", "V#00001")]["status"] = "PROCESSING"

    app.anthropic_client.behaviours = ["ok"]
    retry = app.lambda_handler(create_event(idempotency_key=key), context)
    retry_body = body_of(retry)
    assert retry["statusCode"] == 202
    assert retry_body["status"] == "PROCESSING"
    assert retry_body["idempotentReplay"] is True
    assert retry_body["version"] == body["version"]
    assert app.anthropic_client.call_count == 1, "다시 눌러도 AI 를 또 부르지 않는다"


def test_a_long_stuck_request_is_recovered_on_the_next_retry(app, context, table, s3):
    key = "stuck-request-key-000001"
    status, body = _create(app, context, idempotency_key=key)
    assert status == 202
    request_id = body["requestId"]
    table.items[(f"REQ#{request_id}", "V#00001")]["status"] = "PROCESSING"
    freeze_version_started(table, request_id, 1, seconds_ago=600)

    app.anthropic_client.behaviours = ["ok"]
    status, recovered = _create(app, context, idempotency_key=key)

    assert status == 202
    assert recovered["version"] == 1, "복구는 같은 버전을 다시 만든다"
    assert recovered["recovered"] is True
    assert recovered["status"] == "COMPLETED"
    assert app.anthropic_client.call_count == 2
    assert f"requests/{request_id}/v00001/agent-folder.zip" in s3.objects


def test_a_claim_left_without_a_version_is_carried_on_by_the_next_retry(app, context, table):
    """첫 실행이 멱등 키만 남기고 죽은 경우를 재시도가 이어받는다."""
    key = "claim-without-version-001"
    table.items[(f"IDEM#{key}", "IDEM")] = {
        "pk": f"IDEM#{key}",
        "sk": "IDEM",
        "requestId": "0123456789abcdef01",
        "version": 0,
        "createdAt": 0,
        "expiresAt": 2 ** 31,
    }

    status, body = _create(app, context, idempotency_key=key)

    assert status == 202 and body["status"] == "COMPLETED"
    assert body["managementToken"], "새 요청이므로 토큰을 발급한다"
    assert table.items[(f"IDEM#{key}", "IDEM")]["requestId"] == body["requestId"]


def test_a_claim_pointing_at_a_missing_version_row_does_not_dead_end(app, context, table):
    key = "claim-missing-row-00001"
    table.items[(f"IDEM#{key}", "IDEM")] = {
        "pk": f"IDEM#{key}",
        "sk": "IDEM",
        "requestId": "0123456789abcdef01",
        "version": 3,
        "createdAt": 0,
        "expiresAt": 2 ** 31,
    }

    status, body = _create(app, context, idempotency_key=key)

    assert status == 202 and body["version"] == 1
    assert app.anthropic_client.call_count == 1


# ------------------------------------------------------------------ fallback


def test_two_model_failures_fall_back_to_the_default_folder(app, context, table, s3, agentfolder):
    app.anthropic_client.behaviours = ["overloaded", "overloaded"]
    status, body = _create(app, context)

    assert status == 202, "AI가 실패해도 폴더는 받을 수 있어야 한다"
    assert body["mode"] == "fallback" and body["isFallback"] is True
    assert body["download"]["url"]
    assert app.anthropic_client.call_count == 2, "총 호출은 2회를 넘지 않는다"

    row = table.items[(f"REQ#{body['requestId']}", "V#00001")]
    assert row["mode"] == "fallback" and row["isFallback"] is True
    assert row["errorClass"] == "model_unavailable"
    assert row["modelId"] == "-"

    data = s3.objects[row["zipKey"]]
    guide = agentfolder.packaging.read_from_zip(data, "GUIDE.md")
    assert "기본 템플릿" in guide
    assert survey_payload()["task"] in guide


def test_a_malformed_response_is_retried_once_and_then_succeeds(app, context):
    app.anthropic_client.behaviours = ["bad_json", "ok"]
    status, body = _create(app, context)
    assert status == 202
    assert body["mode"] == "ai"
    assert app.anthropic_client.call_count == 2


def test_a_truncated_response_counts_as_a_format_error(app, context):
    app.anthropic_client.behaviours = ["truncated", "ok"]
    status, body = _create(app, context)
    assert status == 202 and body["mode"] == "ai"
    assert app.anthropic_client.call_count == 2


def test_a_permanent_model_error_is_not_retried(app, context, table):
    app.anthropic_client.behaviours = ["auth"]
    status, body = _create(app, context)
    assert status == 202 and body["mode"] == "fallback"
    assert app.anthropic_client.call_count == 1, "권한 오류는 재시도하지 않는다"
    assert table.items[(f"REQ#{body['requestId']}", "V#00001")]["errorClass"] == "model_auth"


def test_no_time_left_skips_the_model_and_still_returns_a_folder(app, table):
    app.anthropic_client.behaviours = ["ok"]
    status, body = _create(app, FakeContext(remaining_ms=9000))  # 8s is reserved for saving
    assert status == 202 and body["mode"] == "fallback"
    assert app.anthropic_client.call_count == 0
    assert table.items[(f"REQ#{body['requestId']}", "V#00001")]["errorClass"] == "model_time_budget"


def test_the_forced_error_switch_produces_a_fallback(app, context, monkeypatch):
    monkeypatch.setenv("FORCE_MODEL_ERROR", "transient")
    status, body = _create(app, context)
    assert status == 202 and body["isFallback"] is True
    assert app.anthropic_client.call_count == 0


def test_a_dynamodb_outage_is_not_reported_as_an_unhandled_error(app, context, table, monkeypatch):
    """의존 서비스 실패는 입력 오류와도, 알 수 없는 오류와도 구분해 기록한다."""
    from botocore.exceptions import ClientError

    def boom(**kwargs):
        raise ClientError(
            {"Error": {"Code": "ProvisionedThroughputExceededException", "Message": "slow down"}},
            "PutItem",
        )

    monkeypatch.setattr(table, "put_item", boom)
    status, body = _create(app, context)

    assert status == 503
    assert body["error"]["code"] == "dependency_failed"
    assert app.anthropic_client.call_count == 0, "DB가 죽었는데 모델을 부르면 안 된다"


# ------------------------------------------------------------- 저장 실패 경로


def test_a_zip_upload_failure_is_recorded_as_a_processing_failure(app, context, s3, table):
    """ZIP 을 못 올리면 제작이 실패하고 버전이 FAILED 로 남는다.

    접수는 이미 끝났으므로 사용자는 202 를 받는다. 실패는 조회로 알게 된다.
    """
    s3.put_failures.add("agent-folder.zip")
    status, body = _create(app, context)

    assert status == 202, "접수는 성공한다. 제작이 실패할 뿐이다"
    rows = [v for (pk, sk), v in table.items.items() if sk.startswith("V#")]
    assert len(rows) == 1
    assert rows[0]["status"] == "FAILED" and rows[0]["errorClass"] == "storage_put"


def test_a_failed_version_can_be_retried_with_the_same_key(app, context, s3, table):
    key = "retry-after-storage-fail-1"
    s3.put_failures.add("agent-folder.zip")
    # 접수는 되고 제작이 실패해 버전이 FAILED 로 남는다.
    first_status, first = _create(app, context, idempotency_key=key)
    assert first_status == 202
    assert table.items[(f"REQ#{first['requestId']}", "V#00001")]["status"] == "FAILED"

    s3.put_failures.clear()
    app.anthropic_client.behaviours = ["ok"]
    status, body = _create(app, context, idempotency_key=key)
    assert status == 202 and body["version"] == 1 and body["status"] == "COMPLETED"


# ------------------------------------------------------------------ 일일 한도


def test_the_daily_limit_blocks_further_generation(app, context):
    app._deps().cfg.daily_generation_limit = 1
    app.anthropic_client.behaviours = ["ok", "ok"]

    first_status, _ = _create(app, context)
    second_status, second = _create(app, context)

    assert first_status == 202
    assert second_status == 429
    assert second["error"]["code"] == "daily_limit"
    assert app.anthropic_client.call_count == 1


# -------------------------------------------------------------------- 재생성


def test_regenerate_creates_a_new_version_and_keeps_the_old_one(app, context, s3, table):
    status, first = _create(app, context)
    assert status == 202
    request_id, token = first["requestId"], first["managementToken"]

    app.anthropic_client.behaviours = ["ok"]
    response = app.lambda_handler(regenerate_event(request_id, token), context)
    second = settle(app, context, body_of(response))

    assert response["statusCode"] == 202
    assert second["requestId"] == request_id
    assert second["version"] == 2
    assert "managementToken" not in second, "재생성은 토큰을 다시 발급하지 않는다"
    assert f"requests/{request_id}/v00001/agent-folder.zip" in s3.objects
    assert f"requests/{request_id}/v00002/agent-folder.zip" in s3.objects
    assert table.items[(f"REQ#{request_id}", "V#00001")]["status"] == "COMPLETED"
    assert table.items[(f"REQ#{request_id}", "META")]["latestVersion"] == 2


def test_regenerate_with_a_wrong_token_is_rejected(app, context):
    status, first = _create(app, context)
    assert status == 202
    response = app.lambda_handler(
        regenerate_event(first["requestId"], "definitely-not-the-token"), context
    )
    assert response["statusCode"] == 401
    assert body_of(response)["error"]["code"] == "invalid_token"
    assert app.anthropic_client.call_count == 1


def test_regenerate_without_an_authorization_header_is_rejected(app, context):
    status, first = _create(app, context)
    assert status == 202
    event = regenerate_event(first["requestId"], "x")
    event["headers"].pop("authorization")
    response = app.lambda_handler(event, context)
    assert response["statusCode"] == 401


def test_regenerate_for_an_unknown_request_is_not_found(app, context):
    response = app.lambda_handler(regenerate_event("0123456789abcdef01", "token"), context)
    assert response["statusCode"] == 404


def test_regenerate_validates_the_edited_survey(app, context):
    status, first = _create(app, context)
    assert status == 202
    response = app.lambda_handler(
        regenerate_event(first["requestId"], first["managementToken"], survey=survey_payload(task="짧음")),
        context,
    )
    assert response["statusCode"] == 400
    assert app.anthropic_client.call_count == 1


def test_a_duplicate_regenerate_does_not_create_two_versions(app, context, table):
    status, first = _create(app, context)
    assert status == 202
    request_id, token = first["requestId"], first["managementToken"]
    key = "regen-duplicate-key-00001"

    app.anthropic_client.behaviours = ["ok", "ok"]
    one = settle(
        app, context,
        body_of(app.lambda_handler(regenerate_event(request_id, token, idempotency_key=key), context)),
    )
    two = body_of(app.lambda_handler(regenerate_event(request_id, token, idempotency_key=key), context))

    assert one["version"] == two["version"] == 2
    assert two["idempotentReplay"] is True
    assert table.items[(f"REQ#{request_id}", "META")]["latestVersion"] == 2
    assert app.anthropic_client.call_count == 2  # one for v1, one for v2


def test_an_expired_request_cannot_be_regenerated(app, context, table):
    status, first = _create(app, context)
    assert status == 202
    table.items[(f"REQ#{first['requestId']}", "META")]["expiresAt"] = 1
    response = app.lambda_handler(regenerate_event(first["requestId"], first["managementToken"]), context)
    assert response["statusCode"] == 410
    assert body_of(response)["error"]["code"] == "expired"


# ------------------------------------------------------------------ CORS/로그


def test_the_response_only_echoes_an_allowed_origin(app, context):
    allowed = app.lambda_handler(create_event(), context)
    assert allowed["headers"]["Access-Control-Allow-Origin"] == "https://example.cloudfront.net"

    event = create_event()
    event["headers"]["origin"] = "https://attacker.example"
    denied = app.lambda_handler(event, context)
    assert "Access-Control-Allow-Origin" not in denied["headers"]


def test_logs_never_carry_survey_text_tokens_or_signed_urls(app, context, caplog):
    with caplog.at_level("INFO", logger="agentfolder"):
        status, body = _create(app, context)
    assert status == 202
    logged = "\n".join(record.getMessage() for record in caplog.records)
    assert body["managementToken"] not in logged
    assert body["download"]["url"] not in logged
    assert survey_payload()["task"] not in logged
    assert body["requestId"] in logged  # the request number itself is recorded
