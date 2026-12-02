import json
from datetime import datetime, timezone
from decimal import Decimal

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from app.db import CardRow, PlayerRow
from app.forecast_rules import BASE_SCORES
from app.gemini_client import GeminiConfigError, GeminiRequestError, classify_events, parse_events
from app.main import app
from app.price_forecast import build_prompt, forecast_player

SPID = 864200104
NOW = datetime(2026, 11, 14, 12, tzinfo=timezone.utc)


def _row(*, name: str = "손흥민", season: str = "23TOTY") -> PlayerRow:
    return PlayerRow(
        spid=SPID,
        name=name,
        season=season,
        strong=1,
        price=1000,
        photo_url=None,
        card_meta={},
        crawled_at=NOW,
    )


def _card() -> CardRow:
    return CardRow(spid=SPID, name="손흥민", season_id=864, class_name="23TOTY", season_img=None)


def _silence_sources(monkeypatch):
    monkeypatch.setattr("app.price_forecast.list_notices", lambda: [])
    monkeypatch.setattr("app.price_forecast.list_talk_quotes", lambda: [])
    monkeypatch.setattr("app.price_forecast.list_talk_events", lambda: [])


def _capture_save(monkeypatch) -> list:
    saved: list[tuple] = []

    def capture(*args, **kwargs):
        saved.append(args)

    monkeypatch.setattr("app.datacenter.routes.insert_forecast", capture)
    return saved


def _grades(monkeypatch, rows):
    monkeypatch.setattr("app.datacenter.routes.list_player_grades", lambda spid: rows)


def _event(**overrides) -> dict:
    event = {
        "rule_id": "N-003",
        "incident_key": "notice",
        "source_tier": "official",
        "influence": "very_high",
        "relevance": "direct",
        "observed_at": datetime.now(timezone.utc).isoformat(),
        "valid_until": None,
        "effective_at": None,
        "is_ad": False,
        "evidence": "판매 종료",
        "source_label": "공식 공지",
        "score": 999,
        "signal": "강한 상승",
    }
    event.update(overrides)
    return event


def _install_gemini(monkeypatch, events: list[dict]) -> dict:
    seen: dict = {}
    payload = {
        "candidates": [
            {"content": {"parts": [{"text": json.dumps({"events": events}, ensure_ascii=False)}]}}
        ]
    }

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return payload

    class Client:
        def __init__(self, *args, **kwargs):
            seen["timeout"] = kwargs.get("timeout")

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, headers=None, json=None):
            seen["url"] = url
            seen["headers"] = headers
            seen["body"] = json
            return Response()

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.5-flash")
    monkeypatch.setattr("app.gemini_client.httpx.Client", Client)
    return seen


def _schema_properties(body: dict) -> dict:
    return body["generationConfig"]["responseSchema"]["properties"]["events"]["items"]["properties"]


def test_prompt_lists_rules_and_forbids_scoring_and_community():
    prompt = build_prompt({"player": {"name": "손흥민"}})

    for rule_id in BASE_SCORES:
        assert rule_id in prompt
    assert "점수를 계산하지" in prompt
    assert "community" in prompt
    assert "가격 숫자" in prompt
    assert "A-001" in prompt
    assert "C-008" in prompt


def test_blank_name_does_not_call_gemini(monkeypatch):
    def boom(prompt):
        raise AssertionError("gemini")

    monkeypatch.setattr("app.price_forecast.classify_events", boom)
    result = forecast_player({"name": " ", "season": "23TOTY"}, 1, now=NOW)

    assert result.signal == "판단 보류"
    assert result.score is None


def test_notice_query_error_holds_without_gemini(monkeypatch):
    def fail():
        raise SQLAlchemyError("db")

    def boom(prompt):
        raise AssertionError("gemini")

    monkeypatch.setattr("app.price_forecast.list_notices", fail)
    monkeypatch.setattr("app.price_forecast.classify_events", boom)
    result = forecast_player({"name": "손흥민", "season": "23TOTY"}, 1, now=NOW)

    assert result.signal == "판단 보류"
    assert result.score is None


def test_parser_drops_model_score_and_rejects_a_missing_field():
    parsed = parse_events(
        {"candidates": [{"content": {"parts": [{"text": json.dumps({"events": [_event()]})}]}}]}
    )
    assert "score" not in parsed[0]
    assert "signal" not in parsed[0]
    assert parsed[0]["rule_id"] == "N-003"

    incomplete = _event()
    del incomplete["evidence"]
    with pytest.raises(GeminiRequestError):
        parse_events(
            {"candidates": [{"content": {"parts": [{"text": json.dumps({"events": [incomplete]})}]}}]}
        )
    with pytest.raises(GeminiRequestError):
        parse_events({"candidates": []})


def test_missing_key_is_config_error(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", " ")

    with pytest.raises(GeminiConfigError):
        classify_events("분류만 하라")


def test_http_failure_is_request_error(monkeypatch):
    class Client:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, *args, **kwargs):
            request = httpx.Request("POST", "https://generativelanguage.googleapis.com")
            response = httpx.Response(500, request=request)
            raise httpx.HTTPStatusError("fail", request=request, response=response)

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr("app.gemini_client.httpx.Client", Client)

    with pytest.raises(GeminiRequestError):
        classify_events("분류만 하라")


def test_forecast_without_api_key_is_503_and_is_not_saved(monkeypatch):
    _grades(monkeypatch, [_row()])
    _silence_sources(monkeypatch)
    saved = _capture_save(monkeypatch)
    monkeypatch.setenv("GEMINI_API_KEY", "")

    class Client:
        def __init__(self, *args, **kwargs):
            raise AssertionError("gemini")

    monkeypatch.setattr("app.gemini_client.httpx.Client", Client)
    response = TestClient(app).post(f"/api/players/{SPID}/forecast?strong=1")

    assert response.status_code == 503
    assert saved == []


def test_model_score_is_replaced_by_the_engine(monkeypatch):
    _grades(monkeypatch, [_row()])
    _silence_sources(monkeypatch)
    saved = _capture_save(monkeypatch)
    community = _event(
        rule_id="C-002",
        incident_key="community",
        source_tier="community",
        influence="high",
        relevance="same_player_season",
        score=50,
    )
    seen = _install_gemini(monkeypatch, [_event(), community])

    response = TestClient(app).post(f"/api/players/{SPID}/forecast?strong=1")

    assert response.status_code == 200
    body = response.json()
    assert body["signal"] == "약한 상승"
    assert body["score"] == "25"
    assert body["up_factors"] == [
        {
            "rule_id": "N-003",
            "evidence": "판매 종료",
            "source_label": "공식 공지",
            "score": "25",
        }
    ]
    assert body["down_factors"] == []
    assert saved[0][2] == "약한 상승"
    assert saved[0][3] == Decimal("25")
    assert seen["headers"]["x-goog-api-key"] == "test-key"
    assert seen["body"]["generationConfig"]["responseMimeType"] == "application/json"
    assert seen["body"]["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 0}
    assert seen["timeout"] == 90.0
    assert "score" not in _schema_properties(seen["body"])
    assert "signal" not in _schema_properties(seen["body"])
    assert seen["url"].endswith("/models/gemini-3.5-flash:generateContent")


def test_player_lookup_error_holds_with_200(monkeypatch, caplog):
    def fail(spid):
        raise SQLAlchemyError("db")

    monkeypatch.setattr("app.datacenter.routes.list_player_grades", fail)
    saved = _capture_save(monkeypatch)

    with caplog.at_level("ERROR"):
        response = TestClient(app).post(f"/api/players/{SPID}/forecast?strong=3")

    assert response.status_code == 200
    assert response.json()["signal"] == "판단 보류"
    assert response.json()["score"] is None
    assert saved[0][0] == SPID
    assert saved[0][1] == 3
    assert saved[0][2] == "판단 보류"
    assert f"spid={SPID}" in caplog.text
    assert "strong=3" in caplog.text


def test_player_lookup_and_save_errors_still_hold_with_200(monkeypatch, caplog):
    def fail_lookup(spid):
        raise SQLAlchemyError("db")

    def fail_save(*args, **kwargs):
        raise SQLAlchemyError("save")

    monkeypatch.setattr("app.datacenter.routes.list_player_grades", fail_lookup)
    monkeypatch.setattr("app.datacenter.routes.insert_forecast", fail_save)

    with caplog.at_level("ERROR"):
        response = TestClient(app).post(f"/api/players/{SPID}/forecast?strong=3")

    assert response.status_code == 200
    body = response.json()
    assert body["signal"] == "판단 보류"
    assert body["score"] is None
    assert body["up_factors"] == []
    assert body["down_factors"] == []
    assert "선수 조회에 실패했습니다" in caplog.text
    assert "시세 예측 저장에 실패했습니다" in caplog.text
    assert f"spid={SPID}" in caplog.text
    assert "strong=3" in caplog.text


def test_missing_player_is_404_and_is_not_saved(monkeypatch):
    _grades(monkeypatch, [])
    monkeypatch.setattr("app.datacenter.routes.get_card", lambda spid: None)
    saved = _capture_save(monkeypatch)

    response = TestClient(app).post(f"/api/players/{SPID}/forecast?strong=1")

    assert response.status_code == 404
    assert saved == []


def test_gemini_error_is_502_and_is_not_saved(monkeypatch):
    _grades(monkeypatch, [_row()])
    _silence_sources(monkeypatch)
    saved = _capture_save(monkeypatch)

    def boom(prompt):
        raise GeminiRequestError("schema")

    monkeypatch.setattr("app.price_forecast.classify_events", boom)
    response = TestClient(app).post(f"/api/players/{SPID}/forecast?strong=1")

    assert response.status_code == 502
    assert saved == []


def test_no_valid_events_holds_and_is_saved(monkeypatch):
    _grades(monkeypatch, [_row()])
    _silence_sources(monkeypatch)
    saved = _capture_save(monkeypatch)
    _install_gemini(monkeypatch, [])

    response = TestClient(app).post(f"/api/players/{SPID}/forecast?strong=1")

    assert response.status_code == 200
    assert response.json()["signal"] == "판단 보류"
    assert response.json()["score"] is None
    assert response.json()["up_factors"] == []
    assert response.json()["down_factors"] == []
    assert saved[0][2] == "판단 보류"
    assert saved[0][3] is None


def test_blank_player_name_holds_without_gemini_and_is_saved(monkeypatch):
    _grades(monkeypatch, [_row(name="")])
    saved = _capture_save(monkeypatch)

    def boom(prompt):
        raise AssertionError("gemini")

    monkeypatch.setattr("app.price_forecast.classify_events", boom)
    response = TestClient(app).post(f"/api/players/{SPID}/forecast?strong=1")

    assert response.status_code == 200
    assert response.json()["signal"] == "판단 보류"
    assert saved[0][2] == "판단 보류"


def test_card_only_player_uses_requested_strong(monkeypatch):
    _grades(monkeypatch, [])
    monkeypatch.setattr("app.datacenter.routes.get_card", lambda spid: _card() if spid == SPID else None)
    _silence_sources(monkeypatch)
    _capture_save(monkeypatch)
    seen = _install_gemini(monkeypatch, [_event()])

    response = TestClient(app).post(f"/api/players/{SPID}/forecast?strong=5")

    assert response.status_code == 200
    assert response.json()["score"] == "25"
    assert '"strong": 5' in seen["body"]["contents"][0]["parts"][0]["text"]


def test_detail_html_forecast_fetch_is_only_inside_click(monkeypatch):
    _grades(monkeypatch, [_row()])
    client = TestClient(app)

    for path in (f"/datacenter/players/{SPID}", f"/datacenter/cards/{SPID}"):
        response = client.get(path)
        html = response.text
        assert response.status_code == 200
        assert html.find('aria-label="시세"') < html.find('id="forecastButton"')
        assert 'id="forecastResult" class="dc-forecast-result"></div>' in html
        assert html.count("/forecast?strong=") == 1
        start = html.find('id="forecastButton"')
        click = html.find('addEventListener("click"', start)
        fetch = html.find("/forecast?strong=", start)
        assert start != -1 and click != -1 and fetch > click
        tail = html[start:]
        assert "DOMContentLoaded" not in tail
        assert "setInterval" not in tail
        assert "mouseover" not in tail
        assert "판단 보류" not in html
        assert "강한 상승" not in html
        assert "약한 상승" not in html
