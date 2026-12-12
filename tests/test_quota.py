"""사람별 하루 한도 (2026-12-06): 브라우저마다 · 접속 주소마다 · 전체."""

from __future__ import annotations

import json
import uuid

from conftest import body_of, create_event, survey_payload


def _event(client_id: str | None, ip: str = "203.0.113.7"):
    event = create_event()
    body = json.loads(event["body"])
    if client_id is not None:
        body["clientId"] = client_id
    event["body"] = json.dumps(body, ensure_ascii=False)
    event["requestContext"]["http"]["sourceIp"] = ip
    return event


def _limits(app, client: int, ip: int, total: int = 200):
    cfg = app._deps().cfg
    object.__setattr__(cfg, "client_daily_limit", client)
    object.__setattr__(cfg, "ip_daily_limit", ip)
    object.__setattr__(cfg, "daily_generation_limit", total)


def test_one_browser_is_stopped_after_its_daily_share(app, context):
    _limits(app, client=2, ip=50)
    me = "browser-" + uuid.uuid4().hex
    assert app.lambda_handler(_event(me), context)["statusCode"] == 202
    assert app.lambda_handler(_event(me), context)["statusCode"] == 202
    third = app.lambda_handler(_event(me), context)
    assert third["statusCode"] == 429
    assert body_of(third)["error"]["code"] == "client_daily_limit"
    # 같은 주소의 다른 브라우저는 아직 된다 (학교 같은 공용 주소).
    assert app.lambda_handler(_event("browser-" + uuid.uuid4().hex), context)["statusCode"] == 202


def test_one_address_is_stopped_even_with_new_browsers(app, context):
    _limits(app, client=10, ip=2)
    for _ in range(2):
        assert app.lambda_handler(_event("browser-" + uuid.uuid4().hex), context)["statusCode"] == 202
    blocked = app.lambda_handler(_event("browser-" + uuid.uuid4().hex), context)
    assert blocked["statusCode"] == 429
    assert body_of(blocked)["error"]["code"] == "ip_daily_limit"
    # 다른 주소는 된다.
    assert app.lambda_handler(_event("browser-" + uuid.uuid4().hex, ip="198.51.100.9"), context)["statusCode"] == 202


def test_a_rejection_later_gives_back_the_earlier_shares(app, context, table):
    _limits(app, client=5, ip=5, total=1)
    me = "browser-" + uuid.uuid4().hex
    assert app.lambda_handler(_event(me), context)["statusCode"] == 202
    full = app.lambda_handler(_event(me), context)
    assert body_of(full)["error"]["code"] == "daily_limit"
    counts = sorted(int(item["count"]) for (pk, _), item in table.items.items() if pk.startswith("QUOTA#") and "#C#" in pk)
    assert counts == [1], "전체 한도에 막힌 요청은 브라우저 몫을 쓰지 않는다"


def test_raw_address_and_browser_id_are_never_stored(app, context, table):
    _limits(app, client=10, ip=50)
    app.lambda_handler(_event("browser-secret-1234", ip="203.0.113.99"), context)
    dump = json.dumps({"|".join(k): v for k, v in table.items.items()}, default=str)
    assert "203.0.113.99" not in dump and "browser-secret-1234" not in dump


def test_requests_without_a_browser_id_still_count_by_address(app, context):
    _limits(app, client=1, ip=2)
    assert app.lambda_handler(_event(None), context)["statusCode"] == 202
    assert app.lambda_handler(_event(None), context)["statusCode"] == 202
    assert app.lambda_handler(_event(None), context)["statusCode"] == 429
