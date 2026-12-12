"""접수와 제작을 나눈 구조가 지켜지는지 본다.

왜 나눴나: API Gateway 는 30초가 지나면 응답을 끊는다. 예전에는 접수 함수가 AI 를
기다렸으므로, 몰려서 AI 가 느려지면 폴더는 만들어지는데 사용자는 오류를 보게 될 수
있었다. 이 시험들은 그 구조가 되돌아가지 않도록 못을 박는다.
"""

from __future__ import annotations

import json

import pytest
from conftest import body_of, create_event, drain, sqs_event, survey_payload


def test_submitting_does_not_call_the_ai(app, context):
    """접수는 AI 를 부르지 않는다. 그래서 1초 안에 끝난다."""
    response = app.lambda_handler(create_event(), context)

    assert response["statusCode"] == 202
    body = body_of(response)
    assert body["status"] == "PROCESSING"
    assert "download" not in body, "아직 결과가 없으므로 링크도 없다"
    assert "preview" not in body
    assert body["managementToken"], "관리 토큰은 접수 때 한 번만 준다"
    assert app.anthropic_client.call_count == 0
    assert len(app.queue.messages) == 1


def test_the_queue_message_carries_no_survey_text(app, context):
    """설문 원문을 메시지에 싣지 않는다.

    메시지 크기 한도에 걸릴 수 있고, 대기열과 로그에 원문이 남는다. 제작 쪽은
    비공개 S3 에 저장된 입력 JSON 을 읽는다.
    """
    app.lambda_handler(create_event(), context)
    message = app.queue.messages[0]

    assert sorted(message) == ["requestId", "version"]
    assert survey_payload()["task"] not in json.dumps(message, ensure_ascii=False)


def test_the_survey_is_stored_before_it_is_queued(app, context, s3):
    body = body_of(app.lambda_handler(create_event(), context))
    key = f"requests/{body['requestId']}/v00001/input.json"

    assert key in s3.objects, "제작 쪽이 읽을 설문이 먼저 저장돼 있어야 한다"
    stored = json.loads(s3.objects[key].decode("utf-8"))
    assert stored["survey"]["task"] == survey_payload()["task"]


def test_the_same_message_twice_calls_the_ai_once(app, context, table):
    """SQS 표준 대기열은 같은 메시지를 한 번 넘게 줄 수 있다."""
    body = body_of(app.lambda_handler(create_event(), context))
    message = {"requestId": body["requestId"], "version": 1}

    app.build_app.lambda_handler(sqs_event([message]), context)
    app.build_app.lambda_handler(sqs_event([message]), context)

    assert app.anthropic_client.call_count == 1, "두 번 받아도 AI 는 한 번만 부른다"
    rows = [v for (pk, sk), v in table.items.items() if sk.startswith("V#")]
    assert len(rows) == 1 and rows[0]["status"] == "COMPLETED"


def test_a_failing_ai_still_completes_with_the_default_folder(app, context, table, s3):
    """AI 가 두 번 실패해도 제작은 성공으로 끝난다. 메시지를 다시 돌리지 않는다."""
    app.anthropic_client.behaviours = ["overloaded", "overloaded"]
    body = body_of(app.lambda_handler(create_event(), context))

    raised = drain(app.build_app, app.queue, context)

    assert raised == [], "기본 폴더로 끝난 것은 실패가 아니다"
    row = table.items[(f"REQ#{body['requestId']}", "V#00001")]
    assert row["status"] == "COMPLETED"
    assert row["mode"] == "fallback" and row["isFallback"] is True
    assert row["zipKey"] in s3.objects


def test_a_storage_outage_is_retried_by_the_queue(app, context, s3, table):
    """S3 가 잠깐 안 되면 예외를 올려 SQS 가 다시 주게 한다."""
    s3.put_failures.add("agent-folder.zip")
    body = body_of(app.lambda_handler(create_event(), context))

    raised = drain(app.build_app, app.queue, context)

    assert len(raised) == 1, "되돌릴 수 있는 오류는 예외로 올려야 다시 받는다"
    assert table.items[(f"REQ#{body['requestId']}", "V#00001")]["status"] == "FAILED"


def test_the_last_delivery_marks_the_version_failed(app, context, s3, table):
    """세 번째 전달까지 썼으면 더 돌리지 않고 사용자에게 실패를 알린다."""
    s3.put_failures.add("agent-folder.zip")
    body = body_of(app.lambda_handler(create_event(), context))
    message = {"requestId": body["requestId"], "version": 1}

    app.build_app.lambda_handler(sqs_event([message], receive_count=4), context)

    row = table.items[(f"REQ#{body['requestId']}", "V#00001")]
    assert row["status"] == "FAILED"
    assert row["errorClass"] == "build_exhausted"
    assert app.anthropic_client.call_count == 0, "포기한 뒤에는 AI 를 부르지 않는다"


def test_an_unknown_version_in_a_message_is_dropped(app, context):
    """고쳐질 수 없는 메시지는 다시 받지 않고 버린다."""
    app.build_app.lambda_handler(
        sqs_event([{"requestId": "0123456789abcdef01", "version": 1}]), context
    )
    assert app.anthropic_client.call_count == 0


# ------------------------------------------------------- 재시도 전 대기 (B-2)


def test_a_throttled_call_waits_before_retrying(app, context, _no_real_sleep):
    """429 직후 바로 다시 부르면 또 429 를 받는다. 잠깐 기다렸다 부른다."""
    app.anthropic_client.behaviours = ["overloaded", "ok"]
    body = body_of(app.lambda_handler(create_event(), context))
    drain(app.build_app, app.queue, context)

    assert app.anthropic_client.call_count == 2
    assert len(_no_real_sleep) == 1, "재시도 전에 한 번 기다려야 한다"
    assert 2.0 <= _no_real_sleep[0] <= 10.0


def test_no_wait_when_there_is_no_time_left(app, context, agentfolder, _no_real_sleep):
    """기다리면 시간이 모자랄 때는 기다리지 않고 바로 기본 폴더로 간다."""

    class Tight:
        def get_remaining_time_in_millis(self) -> int:
            # 예비 8초를 빼면 2.5초. 가장 짧은 대기(2초)를 더해도 모자란다.
            return 10500

    app.anthropic_client.behaviours = ["overloaded", "ok"]
    app.lambda_handler(create_event(), context)
    drain(app.build_app, app.queue, Tight())

    assert app.anthropic_client.call_count == 1, "두 번째 호출로 가면 안 된다"
    assert _no_real_sleep == [], "시간이 없으면 기다리지도 않는다"


def test_retry_after_is_honoured(agentfolder):
    """제공자가 Retry-After 로 알려 주면 그만큼 기다린다 (최대 10초)."""
    from agentfolder import ai

    class WithHeaders(Exception):
        headers = {"Retry-After": "7"}

    class TooLong(Exception):
        headers = {"Retry-After": "600"}

    assert ai._retry_after_seconds(WithHeaders()) == 7.0
    client = ai.ModelClient.__new__(ai.ModelClient)
    assert client._retry_wait(WithHeaders(), "model_throttled") == 7.0
    assert client._retry_wait(TooLong(), "model_throttled") == 10.0
    # 알려 주지 않으면 2~5초 사이
    assert 2.0 <= client._retry_wait(Exception(), "model_throttled") <= 5.0
