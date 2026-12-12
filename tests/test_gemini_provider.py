"""Gemini 경로 - 의존성 없이 REST로 부르는 공급자.

Anthropic 경로와 같은 계약을 지키는지 본다: 같은 프롬프트, 같은 출력 검사,
같은 재시도 예산(최대 2회), 같은 fallback 처리.
"""

from __future__ import annotations

import json
import socket

import pytest
from conftest import GOOD_OUTPUT, FakeContext, FakeSecrets, survey_payload


class FakeTransport:
    """스크립트대로 응답하는 HTTP 전송. 호출마다 한 항목씩 소비한다."""

    def __init__(self, responses: list[tuple[int, object]]) -> None:
        self.responses = list(responses)
        self.calls: list[dict] = []

    def __call__(self, host, path, headers, body, connect_timeout, read_timeout):
        self.calls.append(
            {
                "host": host,
                "path": path,
                "headers": headers,
                "body": json.loads(body.decode("utf-8")),
                "connectTimeout": connect_timeout,
                "readTimeout": read_timeout,
            }
        )
        if not self.responses:
            raise AssertionError("예상보다 많이 호출되었습니다")
        status, payload = self.responses.pop(0)
        if isinstance(payload, Exception):
            raise payload
        if isinstance(payload, bytes):
            return status, payload
        return status, json.dumps(payload, ensure_ascii=False).encode("utf-8")


def gemini_ok(text: str | None = None, finish: str = "STOP") -> dict:
    return {
        "candidates": [
            {
                "content": {"parts": [{"text": text or json.dumps(GOOD_OUTPUT, ensure_ascii=False)}]},
                "finishReason": finish,
            }
        ],
        "usageMetadata": {"promptTokenCount": 1100, "candidatesTokenCount": 450},
    }


@pytest.fixture
def gemini_cfg(_env, monkeypatch):
    monkeypatch.setenv("MODEL_PROVIDER", "gemini")
    monkeypatch.setenv("MODEL_ID", "gemini-2.5-flash")
    monkeypatch.setenv("SECRET_JSON_KEY", "GEMINI_API_KEY")
    from agentfolder import config

    return config.load()


@pytest.fixture
def secrets_for_gemini():
    return FakeSecrets(json.dumps({"GEMINI_API_KEY": "test-gemini-key-not-real"}))


def build_client(agentfolder, cfg, transport, secrets):
    agentfolder.ai._API_KEY_CACHE.clear()
    return agentfolder.ai.ModelClient(cfg, secrets_client=secrets, transport=transport)


def test_the_provider_defaults_to_anthropic(agentfolder, monkeypatch):
    monkeypatch.delenv("MODEL_PROVIDER", raising=False)
    assert agentfolder.config.load().provider == "anthropic"
    monkeypatch.setenv("MODEL_PROVIDER", "nonsense")
    assert agentfolder.config.load().provider == "anthropic", "모르는 값은 기본값으로 떨어진다"
    monkeypatch.setenv("MODEL_PROVIDER", "GEMINI")
    assert agentfolder.config.load().provider == "gemini"


def test_a_successful_gemini_call_produces_the_same_instructions(
    agentfolder, gemini_cfg, secrets_for_gemini
):
    transport = FakeTransport([(200, gemini_ok())])
    client = build_client(agentfolder, gemini_cfg, transport, secrets_for_gemini)

    instructions, meta = client.generate(survey_payload(), remaining_ms=lambda: 40000)

    assert instructions["summary"] == GOOD_OUTPUT["summary"]
    assert instructions["workflow"] == GOOD_OUTPUT["workflow"]
    assert meta["inputTokens"] == 1100 and meta["outputTokens"] == 450
    assert len(transport.calls) == 1


def test_the_request_carries_the_key_in_a_header_not_the_url(
    agentfolder, gemini_cfg, secrets_for_gemini
):
    transport = FakeTransport([(200, gemini_ok())])
    client = build_client(agentfolder, gemini_cfg, transport, secrets_for_gemini)
    client.generate(survey_payload(), remaining_ms=lambda: 40000)

    call = transport.calls[0]
    assert call["headers"]["x-goog-api-key"] == "test-gemini-key-not-real"
    assert "test-gemini-key-not-real" not in call["path"], "키가 URL에 들어가면 안 된다"
    assert "key=" not in call["path"]
    assert call["path"] == "/v1beta/models/gemini-2.5-flash:generateContent"
    assert call["host"] == "generativelanguage.googleapis.com"


def test_the_prompt_and_output_limit_match_the_anthropic_path(
    agentfolder, gemini_cfg, secrets_for_gemini
):
    survey = agentfolder.validation.validate_survey(survey_payload())
    transport = FakeTransport([(200, gemini_ok())])
    client = build_client(agentfolder, gemini_cfg, transport, secrets_for_gemini)
    client.generate(survey, remaining_ms=lambda: 40000)

    body = transport.calls[0]["body"]
    system, user = agentfolder.prompts.build_messages(survey)
    assert body["systemInstruction"]["parts"][0]["text"] == system
    assert body["contents"][0]["parts"][0]["text"] == user
    assert body["generationConfig"]["maxOutputTokens"] == 2000
    assert body["generationConfig"]["responseMimeType"] == "application/json"


def test_connect_and_read_timeouts_are_both_explicit(agentfolder, gemini_cfg, secrets_for_gemini):
    transport = FakeTransport([(200, gemini_ok())])
    client = build_client(agentfolder, gemini_cfg, transport, secrets_for_gemini)
    client.generate(survey_payload(), remaining_ms=lambda: 40000)

    call = transport.calls[0]
    assert call["connectTimeout"] == 3.0
    assert call["readTimeout"] == 20.0
    assert call["connectTimeout"] != call["readTimeout"]


def test_the_read_timeout_shrinks_with_the_remaining_time(
    agentfolder, gemini_cfg, secrets_for_gemini
):
    transport = FakeTransport([(200, gemini_ok())])
    client = build_client(agentfolder, gemini_cfg, transport, secrets_for_gemini)
    # 남은 시간 13초 - 저장용 8초 = 5초만 모델에 쓴다
    client.generate(survey_payload(), remaining_ms=lambda: 13000)
    assert transport.calls[0]["readTimeout"] == 5.0


def test_a_503_is_retried_once_and_then_succeeds(agentfolder, gemini_cfg, secrets_for_gemini):
    transport = FakeTransport([(503, {"error": "overloaded"}), (200, gemini_ok())])
    client = build_client(agentfolder, gemini_cfg, transport, secrets_for_gemini)

    instructions, meta = client.generate(survey_payload(), remaining_ms=lambda: 40000)
    assert instructions["summary"] == GOOD_OUTPUT["summary"]
    assert meta["attempts"] == 2
    assert len(transport.calls) == 2


def test_two_failures_raise_so_the_handler_falls_back(agentfolder, gemini_cfg, secrets_for_gemini):
    transport = FakeTransport([(429, {"error": "rate"}), (429, {"error": "rate"})])
    client = build_client(agentfolder, gemini_cfg, transport, secrets_for_gemini)

    with pytest.raises(agentfolder.errors.ModelError) as excinfo:
        client.generate(survey_payload(), remaining_ms=lambda: 40000)
    assert excinfo.value.error_class == "model_throttled"
    assert len(transport.calls) == 2, "총 호출은 2회를 넘지 않는다"


def test_an_auth_error_is_not_retried(agentfolder, gemini_cfg, secrets_for_gemini):
    transport = FakeTransport([(403, {"error": "forbidden"})])
    client = build_client(agentfolder, gemini_cfg, transport, secrets_for_gemini)

    with pytest.raises(agentfolder.errors.ModelError) as excinfo:
        client.generate(survey_payload(), remaining_ms=lambda: 40000)
    assert excinfo.value.error_class == "model_auth"
    assert len(transport.calls) == 1


def test_a_wrong_model_id_is_reported_as_not_found(agentfolder, gemini_cfg, secrets_for_gemini):
    transport = FakeTransport([(404, {"error": "model not found"})])
    client = build_client(agentfolder, gemini_cfg, transport, secrets_for_gemini)

    with pytest.raises(agentfolder.errors.ModelError) as excinfo:
        client.generate(survey_payload(), remaining_ms=lambda: 40000)
    assert excinfo.value.error_class == "model_not_found"
    assert len(transport.calls) == 1


def test_a_network_timeout_is_retried(agentfolder, gemini_cfg, secrets_for_gemini):
    transport = FakeTransport([(0, socket.timeout("timed out")), (200, gemini_ok())])
    client = build_client(agentfolder, gemini_cfg, transport, secrets_for_gemini)

    instructions, _ = client.generate(survey_payload(), remaining_ms=lambda: 40000)
    assert instructions["summary"] == GOOD_OUTPUT["summary"]
    assert len(transport.calls) == 2


def test_a_truncated_answer_counts_as_a_format_error(agentfolder, gemini_cfg, secrets_for_gemini):
    transport = FakeTransport([(200, gemini_ok(finish="MAX_TOKENS")), (200, gemini_ok())])
    client = build_client(agentfolder, gemini_cfg, transport, secrets_for_gemini)

    instructions, meta = client.generate(survey_payload(), remaining_ms=lambda: 40000)
    assert meta["attempts"] == 2
    assert instructions["summary"] == GOOD_OUTPUT["summary"]


def test_a_blocked_prompt_with_no_candidate_is_a_format_error(
    agentfolder, gemini_cfg, secrets_for_gemini
):
    blocked = {"promptFeedback": {"blockReason": "SAFETY"}}
    transport = FakeTransport([(200, blocked), (200, blocked)])
    client = build_client(agentfolder, gemini_cfg, transport, secrets_for_gemini)

    with pytest.raises(agentfolder.errors.ModelError) as excinfo:
        client.generate(survey_payload(), remaining_ms=lambda: 40000)
    assert excinfo.value.error_class == "model_format"
    assert len(transport.calls) == 2


def test_non_json_output_is_rejected(agentfolder, gemini_cfg, secrets_for_gemini):
    transport = FakeTransport(
        [(200, gemini_ok(text="여기 계획입니다: 1. 공부하기")), (200, gemini_ok())]
    )
    client = build_client(agentfolder, gemini_cfg, transport, secrets_for_gemini)

    instructions, meta = client.generate(survey_payload(), remaining_ms=lambda: 40000)
    assert meta["attempts"] == 2, "형식 오류는 1회 재시도한다"
    assert instructions["workflow"] == GOOD_OUTPUT["workflow"]


def test_no_time_left_skips_the_call(agentfolder, gemini_cfg, secrets_for_gemini):
    transport = FakeTransport([(200, gemini_ok())])
    client = build_client(agentfolder, gemini_cfg, transport, secrets_for_gemini)

    with pytest.raises(agentfolder.errors.ModelError) as excinfo:
        client.generate(survey_payload(), remaining_ms=lambda: 9000)
    assert excinfo.value.error_class == "model_time_budget"
    assert transport.calls == []


def test_the_secret_key_name_is_configurable(agentfolder, gemini_cfg):
    """Gemini 배포에서는 비밀 안의 키 이름이 GEMINI_API_KEY 다."""
    wrong = FakeSecrets(json.dumps({"ANTHROPIC_API_KEY": "anthropic-only"}))
    transport = FakeTransport([(200, gemini_ok())])
    client = build_client(agentfolder, gemini_cfg, transport, wrong)

    with pytest.raises(agentfolder.errors.ModelError) as excinfo:
        client.generate(survey_payload(), remaining_ms=lambda: 40000)
    assert excinfo.value.error_class == "model_config"
    assert transport.calls == []


def test_the_whole_handler_runs_on_gemini(app, table, s3, agentfolder, gemini_cfg, secrets_for_gemini):
    """설문 제출 -> Gemini 호출 -> ZIP 저장까지 공급자만 바꿔 그대로 돈다."""
    from conftest import body_of, create_event

    transport = FakeTransport([(200, gemini_ok())])
    app._DEPS.cfg = gemini_cfg
    app._DEPS._store.cfg = gemini_cfg
    app._DEPS._objects.cfg = gemini_cfg
    # AI 는 이제 제작 쪽이 부른다.
    app.build_app._DEPS.cfg = gemini_cfg
    app.build_app._DEPS._model = build_client(agentfolder, gemini_cfg, transport, secrets_for_gemini)

    from conftest import settle

    context = FakeContext()
    response = app.lambda_handler(create_event(), context)
    body = settle(app, context, body_of(response))

    assert response["statusCode"] == 202
    assert body["mode"] == "ai" and body["isFallback"] is False
    assert len(transport.calls) == 1
    row = table.items[(f"REQ#{body['requestId']}", "V#00001")]
    assert row["modelId"] == "gemini-2.5-flash"
    data = s3.objects[row["zipKey"]]
    assert "GUIDE.md" in agentfolder.packaging.list_zip(data)


def test_gemini_failures_still_produce_the_default_folder(
    app, table, agentfolder, gemini_cfg, secrets_for_gemini
):
    from conftest import body_of, create_event

    transport = FakeTransport([(500, {"error": "boom"}), (500, {"error": "boom"})])
    app._DEPS.cfg = gemini_cfg
    app._DEPS._store.cfg = gemini_cfg
    app._DEPS._objects.cfg = gemini_cfg
    # AI 는 이제 제작 쪽이 부른다.
    app.build_app._DEPS.cfg = gemini_cfg
    app.build_app._DEPS._model = build_client(agentfolder, gemini_cfg, transport, secrets_for_gemini)

    from conftest import settle

    context = FakeContext()
    body = settle(app, context, body_of(app.lambda_handler(create_event(), context)))

    assert body["mode"] == "fallback" and body["isFallback"] is True
    assert body["download"]["url"]
    assert len(transport.calls) == 2
    assert table.items[(f"REQ#{body['requestId']}", "V#00001")]["errorClass"] == "model_unavailable"


def test_the_forced_transient_error_induces_two_attempts(
    app, agentfolder, gemini_cfg, secrets_for_gemini, monkeypatch
):
    """ForceModelError=transient 는 '두 번 유도'를 재현해야 한다.

    완료 판정이 "AI 오류를 테스트에서 두 번 유도하면 기본 폴더를 받을 수 있다"이므로,
    이 스위치는 한 번 실패하고 끝나면 안 되고 재시도까지 태워야 한다.
    """
    from conftest import body_of, create_event

    monkeypatch.setenv("FORCE_MODEL_ERROR", "transient")
    transport = FakeTransport([])  # 호출이 가면 AssertionError 가 난다
    attempts: list[int] = []

    client = build_client(agentfolder, gemini_cfg, transport, secrets_for_gemini)
    original = client._call_once

    def counting(survey, read_timeout):
        attempts.append(1)
        return original(survey, read_timeout)

    client._call_once = counting
    app._DEPS.cfg = gemini_cfg
    app._DEPS._store.cfg = gemini_cfg
    app._DEPS._objects.cfg = gemini_cfg
    # AI 호출은 제작 쪽에서 일어난다.
    app.build_app._DEPS.cfg = gemini_cfg
    app.build_app._DEPS._model = client

    from conftest import settle

    context = FakeContext()
    body = settle(app, context, body_of(app.lambda_handler(create_event(), context)))

    assert len(attempts) == 2, "전송까지 가기 전에 두 번 시도해야 한다"
    assert body["mode"] == "fallback" and body["isFallback"] is True
    assert body["download"]["url"]


def test_a_forced_format_error_is_also_retried(agentfolder, gemini_cfg, secrets_for_gemini, monkeypatch):
    monkeypatch.setenv("FORCE_MODEL_ERROR", "format")
    client = build_client(agentfolder, gemini_cfg, FakeTransport([]), secrets_for_gemini)
    attempts: list[int] = []
    original = client._call_once

    def counting(survey, read_timeout):
        attempts.append(1)
        return original(survey, read_timeout)

    client._call_once = counting
    with pytest.raises(agentfolder.errors.ModelError):
        client.generate(survey_payload(), remaining_ms=lambda: 40000)
    assert len(attempts) == 2


def test_a_config_error_is_still_not_retried(agentfolder, gemini_cfg):
    """키를 못 읽는 것 같은 설정 오류는 재시도해도 소용없다."""
    from conftest import FakeSecrets

    client = build_client(agentfolder, gemini_cfg, FakeTransport([]), FakeSecrets("{}"))
    attempts: list[int] = []
    original = client._call_once

    def counting(survey, read_timeout):
        attempts.append(1)
        return original(survey, read_timeout)

    client._call_once = counting
    with pytest.raises(agentfolder.errors.ModelError) as excinfo:
        client.generate(survey_payload(), remaining_ms=lambda: 40000)
    assert excinfo.value.error_class == "model_config"
    assert len(attempts) == 1
