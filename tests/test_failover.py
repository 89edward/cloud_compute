"""두 번째 AI 로 넘기기 (2026-12-06).

첫 AI(Gemini)가 한도 · 장애로 끝내 실패하면 두 번째 AI(Claude)로 한 번 더 만든다.
그래도 안 되면 예전처럼 기본 폴더로 간다.
"""

from __future__ import annotations

import json

import pytest
from conftest import GOOD_OUTPUT, FakeAnthropic, survey_payload
from test_gemini_provider import FakeTransport, gemini_ok


class TwoSecrets:
    def __init__(self) -> None:
        self.asked: list[str] = []

    def get_secret_value(self, *, SecretId: str):
        self.asked.append(SecretId)
        if SecretId == "gemini-secret":
            return {"SecretString": json.dumps({"GEMINI_API_KEY": "g-not-real"})}
        if SecretId == "agent-folder/anthropic":
            return {"SecretString": json.dumps({"ANTHROPIC_API_KEY": "sk-not-real"})}
        raise RuntimeError("no such secret")


@pytest.fixture
def cfg(_env, monkeypatch):
    monkeypatch.setenv("MODEL_PROVIDER", "gemini")
    monkeypatch.setenv("MODEL_ID", "gemini-3.8-flash")
    monkeypatch.setenv("SECRET_ARN", "gemini-secret")
    monkeypatch.setenv("SECRET_JSON_KEY", "GEMINI_API_KEY")
    monkeypatch.setenv("FALLBACK_PROVIDER", "anthropic")
    monkeypatch.setenv("FALLBACK_MODEL_ID", "claude-haiku-5-5")
    monkeypatch.setenv("FALLBACK_SECRET_ARN", "agent-folder/anthropic")
    monkeypatch.setenv("FALLBACK_SECRET_JSON_KEY", "ANTHROPIC_API_KEY")
    from agentfolder import config

    return config.load()


def _client(agentfolder, cfg, transport, claude, secrets=None):
    agentfolder.ai._API_KEY_CACHE.clear()
    return agentfolder.ai.ModelClient(
        cfg,
        secrets_client=secrets or TwoSecrets(),
        transport=transport,
        client_factory=lambda key, c, timeout: claude,
    )


def test_gemini_rate_limit_hands_over_to_claude(agentfolder, cfg):
    transport = FakeTransport([(429, {"error": "rate"}), (429, {"error": "rate"})])
    claude = FakeAnthropic(["ok"])
    instructions, meta = _client(agentfolder, cfg, transport, claude).generate(
        survey_payload(), remaining_ms=lambda: 60000
    )
    assert instructions["summary"] == GOOD_OUTPUT["summary"]
    assert meta["failover"] is True and meta["provider"] == "anthropic"
    assert meta["modelId"] == "claude-haiku-5-5" and meta["failoverReason"] == "model_throttled"
    assert claude.calls[0]["model"] == "claude-haiku-5-5"
    assert len(transport.calls) == 2, "Gemini 는 원래대로 두 번까지만"


def test_a_good_gemini_answer_never_calls_claude(agentfolder, cfg):
    claude = FakeAnthropic(["ok"])
    _, meta = _client(agentfolder, cfg, FakeTransport([(200, gemini_ok())]), claude).generate(
        survey_payload(), remaining_ms=lambda: 60000
    )
    assert claude.call_count == 0 and "failover" not in meta
    assert meta["provider"] == "gemini" and meta["modelId"] == "gemini-3.8-flash"


def test_a_config_error_is_not_handed_over(agentfolder, cfg):
    """키가 틀린 것처럼 설정이 잘못된 실패는 넘겨도 소용이 없다 — 고쳐야 할 일이다."""
    claude = FakeAnthropic(["ok"])
    transport = FakeTransport([(403, {"error": "forbidden"})])
    with pytest.raises(agentfolder.errors.ModelError):
        _client(agentfolder, cfg, transport, claude).generate(survey_payload(), remaining_ms=lambda: 60000)
    assert claude.call_count == 0


def test_if_claude_also_fails_the_error_reaches_the_default_folder_path(agentfolder, cfg):
    transport = FakeTransport([(503, {"error": "down"}), (503, {"error": "down"})])
    claude = FakeAnthropic(["overloaded", "overloaded"])
    with pytest.raises(agentfolder.errors.ModelError):
        _client(agentfolder, cfg, transport, claude).generate(survey_payload(), remaining_ms=lambda: 60000)
    assert claude.call_count >= 1, "Claude 도 해 보고, 그래도 안 되면 오류를 넘긴다"


def test_no_time_left_means_no_handover(agentfolder, cfg):
    transport = FakeTransport([(429, {"error": "rate"}), (429, {"error": "rate"})])
    claude = FakeAnthropic(["ok"])
    left = iter([60000, 60000, 60000, 60000, 9000])
    with pytest.raises(agentfolder.errors.ModelError):
        _client(agentfolder, cfg, transport, claude).generate(
            survey_payload(), remaining_ms=lambda: next(left, 9000)
        )
    assert claude.call_count == 0


def test_forced_error_switch_fails_only_the_first_ai(agentfolder, cfg, monkeypatch):
    """시연: FORCE_MODEL_ERROR=transient 면 Gemini 만 실패하고 Claude 가 만든다."""
    monkeypatch.setenv("FORCE_MODEL_ERROR", "transient")
    claude = FakeAnthropic(["ok"])
    _, meta = _client(agentfolder, cfg, FakeTransport([]), claude).generate(
        survey_payload(), remaining_ms=lambda: 60000
    )
    assert meta["failover"] is True and claude.call_count == 1
    monkeypatch.setenv("FORCE_MODEL_ERROR", "all")
    with pytest.raises(agentfolder.errors.ModelError):
        _client(agentfolder, cfg, FakeTransport([]), FakeAnthropic(["ok"])).generate(
            survey_payload(), remaining_ms=lambda: 60000
        )


def test_without_a_second_ai_nothing_changes(agentfolder, cfg, monkeypatch):
    monkeypatch.setenv("FALLBACK_PROVIDER", "")
    from agentfolder import config

    plain = config.load()
    claude = FakeAnthropic(["ok"])
    transport = FakeTransport([(429, {"error": "rate"}), (429, {"error": "rate"})])
    with pytest.raises(agentfolder.errors.ModelError):
        _client(agentfolder, plain, transport, claude).generate(survey_payload(), remaining_ms=lambda: 60000)
    assert claude.call_count == 0


def test_claude_is_asked_for_schema_json_with_room_for_korean(agentfolder, cfg):
    """배포 시험에서 Claude 답이 형식 검사에 떨어졌다 (2026-12-06).
    Gemini 처럼 JSON 모양을 강제하고, 한국어 토큰 여유를 둔다."""
    transport = FakeTransport([(429, {"error": "rate"}), (429, {"error": "rate"})])
    claude = FakeAnthropic(["ok"])
    _client(agentfolder, cfg, transport, claude).generate(survey_payload(), remaining_ms=lambda: 60000)
    call = claude.calls[0]
    assert call["max_tokens"] >= 6000
    fmt = call["output_config"]["format"]
    assert fmt["type"] == "json_schema"
    assert set(fmt["schema"]["required"]) == set(agentfolder.prompts.REQUIRED_FIELDS)
