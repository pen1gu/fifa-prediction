import base64
import json
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from decimal import Decimal

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from app.db import (
    AlertInboxRow,
    CardRow,
    ForecastRow,
    NoticeRow,
    PlayerRow,
    PriceJudgmentRow,
    TalkEventRow,
    TalkQuoteRow,
)
from app.crawler import CrawlError
from app.datacenter import routes
from app.forecast_rules import BASE_SCORES, hold_forecast, score_events
from app.gemini_client import (
    GeminiConfigError,
    GeminiRequestError,
    classify_events,
    interpret_notice,
    parse_events,
    parse_interpretation,
)
from app.main import app
from app.price_forecast import build_prompt, forecast_player

SPID = 864200104
NOW = datetime(2026, 11, 14, 12, tzinfo=timezone.utc)
SEOUL = ZoneInfo("Asia/Seoul")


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


def _notice(
    title: str,
    posted_at: datetime | None,
    *,
    body: str = "",
    interpretation: dict | None = None,
) -> NoticeRow:
    return NoticeRow(
        source_url=f"https://example.com/{title}",
        title=title,
        posted_at=posted_at,
        body=body,
        images=(),
        crawled_at=NOW,
        interpretation=interpretation,
    )


def _forecast_with_notices(monkeypatch, notices, season: str):
    captured: dict = {}

    def capture(prompt):
        captured["prompt"] = prompt
        return []

    monkeypatch.setattr("app.price_forecast.classify_events", capture)
    monkeypatch.setattr("app.price_forecast.list_notices", lambda: notices)
    monkeypatch.setattr("app.price_forecast.list_talk_quotes", lambda: [])
    monkeypatch.setattr("app.price_forecast.list_talk_events", lambda: [])
    monkeypatch.setattr("app.price_forecast.list_price_judgments_for", lambda spid, strong: [])
    monkeypatch.setattr("app.price_forecast.list_price_alerts_for", lambda spid, strong: [])
    monkeypatch.setattr("app.price_forecast.list_forecasts", lambda spid, strong, limit=5: [])
    result = forecast_player({"name": "손흥민", "season": season, "spid": SPID}, 1, now=NOW)
    return result, captured["prompt"]


@pytest.fixture(autouse=True)
def _isolate_forecast(monkeypatch):
    routes._forecast_cache.clear()

    def no_live_price(spid, strong):
        raise CrawlError("offline")

    monkeypatch.setattr("app.price_forecast.fetch_player_price", no_live_price)
    monkeypatch.setattr("app.gemini_client._sleep", lambda seconds: None)


def _silence_sources(monkeypatch):
    monkeypatch.setattr("app.price_forecast.list_notices", lambda: [])
    monkeypatch.setattr("app.price_forecast.list_talk_quotes", lambda: [])
    monkeypatch.setattr("app.price_forecast.list_talk_events", lambda: [])
    monkeypatch.setattr("app.price_forecast.list_price_judgments_for", lambda spid, strong: [])
    monkeypatch.setattr("app.price_forecast.list_price_alerts_for", lambda spid, strong: [])
    monkeypatch.setattr("app.price_forecast.list_forecasts", lambda spid, strong, limit=5: [])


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


def test_prompt_includes_detail_context_judgments_alerts_and_past_forecasts(monkeypatch):
    captured: dict = {}
    calls: dict = {}

    def capture(prompt):
        captured["prompt"] = prompt
        return []

    def judgments(spid, strong):
        calls["judgments"] = (spid, strong)
        return [
            PriceJudgmentRow(
                spid=spid,
                strong=strong,
                name="손흥민",
                label="현재",
                verdict="판정표식",
                previous_label="어제",
                current_value=990222,
                previous_value=880111,
                pct=Decimal("3.50"),
                judged_at=NOW,
            )
        ]

    def alerts(spid, strong):
        calls["alerts"] = (spid, strong)
        return [
            AlertInboxRow(
                spid=spid,
                strong=strong,
                name="손흥민",
                direction="알림방향표식",
                label="알림라벨표식",
                current_value=990222,
                previous_value=880111,
                pct=Decimal("3.5"),
                created_at=datetime(2026, 11, 13, 9, 30, tzinfo=timezone.utc),
            )
        ]

    def forecasts(spid, strong, limit=5):
        calls["forecasts"] = (spid, strong, limit)
        return [
            ForecastRow(
                signal="과거신호표식",
                score=Decimal("41.5000"),
                factors=[{"rule_id": "N-003", "evidence": "과거근거표식"}],
                created_at=datetime(2026, 11, 10, 8, tzinfo=timezone.utc),
            )
        ]

    monkeypatch.setattr("app.price_forecast.classify_events", capture)
    monkeypatch.setattr("app.price_forecast.list_notices", lambda: [])
    monkeypatch.setattr("app.price_forecast.list_talk_quotes", lambda: [])
    monkeypatch.setattr(
        "app.price_forecast.list_talk_events",
        lambda: [
            TalkEventRow(
                event_key="evt-index",
                kind="supply",
                event_on=date(2026, 11, 12),
                title="지수이벤트표식",
                detail="이벤트의상세표식",
                expected=False,
                source_name="공식",
                source_url=None,
                index_from=date(2026, 10, 3),
                index_to=date(2026, 11, 2),
                index_pct=Decimal("3.6000000000"),
                crawled_at=NOW,
            )
        ],
    )
    monkeypatch.setattr("app.price_forecast.list_price_judgments_for", judgments)
    monkeypatch.setattr("app.price_forecast.list_price_alerts_for", alerts)
    monkeypatch.setattr("app.price_forecast.list_forecasts", forecasts)

    result = forecast_player(
        {
            "name": "손흥민",
            "season": "23TOTY",
            "spid": SPID,
            "profile": {"ovr": "119", "birth": "출생표식"},
            "abilities": {
                "RW": [
                    {
                        "label": "스피드",
                        "stats": [
                            {"name": "속력", "value": "101"},
                            {"name": "가속력", "value": "102"},
                        ],
                    }
                ],
                "ST": [{"label": "스피드", "stats": [{"name": "속력", "value": "999"}]}],
            },
            "position_ovr": [{"pos": "ST", "ovr": "110"}, {"pos": "LW", "ovr": "-"}],
            "team_colors": {
                "club": [{"id": 7, "name": "팀컬러표식"}, {"id": 8, "name": "팀컬러표식"}],
            },
            "adaptations": [{"position": "적응도표식"}],
            "compare": [{"name": "비교선수표식", "season": "21TOTY"}, {"season": "21TOTY"}],
            "compare_spids": [811200201],
            "summary": [{"label": "요약표식"}],
            "career": "경력표식",
            "total": {"ovr": "합계표식"},
            "rating": "등급표식",
        },
        4,
        now=NOW,
    )

    prompt = captured["prompt"]
    assert result.signal == "근거 부족"
    assert calls == {
        "judgments": (SPID, 4),
        "alerts": (SPID, 4),
        "forecasts": (SPID, 4, 5),
    }
    assert prompt.count("팀컬러표식") == 1
    assert '"ovr": 119' in prompt
    assert '"속력": 101' in prompt
    assert '"가속력": 102' in prompt
    assert '"pos": "ST"' in prompt
    assert '"ovr": 110' in prompt
    assert "21TOTY" in prompt
    assert "999" not in prompt
    assert "적응도표식" not in prompt
    assert "비교선수표식" not in prompt
    assert "811200201" not in prompt
    assert "합계표식" not in prompt
    assert "등급표식" not in prompt
    assert "출생표식" not in prompt
    assert "요약표식" not in prompt
    assert "경력표식" not in prompt
    assert "판정표식" in prompt
    assert "880111" in prompt
    assert "990222" in prompt
    assert "3.5" in prompt
    assert "3.50" not in prompt
    assert "2026-11-14T12:00:00+00:00" in prompt
    assert "알림방향표식" in prompt
    assert "알림라벨표식" in prompt
    assert "2026-11-13T09:30:00+00:00" in prompt
    assert "과거신호표식" in prompt
    assert "41.5" in prompt
    assert "41.5000" not in prompt
    assert "과거근거표식" not in prompt
    assert "2026-11-10T08:00:00+00:00" in prompt
    assert "지수이벤트표식" in prompt
    assert "이벤트의상세표식" not in prompt
    assert "2026-10-03" in prompt
    assert "2026-11-02" in prompt
    assert "3.6" in prompt
    assert "3.6000000000" not in prompt
    assert "팀컬러·비교 선수는 공지·발언과 맞을 때 N-007, N-008, C-006 근거로 쓸 수 있다." in prompt
    assert (
        "시세 판정, 시세 알림, 이벤트 지수(index_from/index_to/index_pct), "
        "과거 예측은 맥락이며 그 자체로 새 규칙을 만들지 마라."
    ) in prompt
    assert "가격 숫자 하나로 규칙을 만들지 말고" in prompt


def test_blank_player_name_holds_without_gemini_and_is_not_saved(monkeypatch):
    # test_blank_name_does_not_call_gemini
    def boom(prompt):
        raise AssertionError("gemini")

    monkeypatch.setattr("app.price_forecast.classify_events", boom)
    result = forecast_player({"name": " ", "season": "23TOTY"}, 1, now=NOW)

    assert result.signal == "근거 부족"
    assert result.score is None
    # test_blank_player_name_holds_without_gemini_and_is_saved
    _grades(monkeypatch, [_row(name="")])
    saved = _capture_save(monkeypatch)

    def boom(prompt):
        raise AssertionError("gemini")

    monkeypatch.setattr("app.price_forecast.classify_events", boom)
    response = TestClient(app).post(f"/api/players/{SPID}/forecast?strong=1")

    assert response.status_code == 200
    assert response.json()["signal"] == "근거 부족"
    assert saved == []


def test_database_errors_hold_without_gemini(monkeypatch, caplog):
    # test_notice_query_error_holds_without_gemini
    def fail():
        raise SQLAlchemyError("db")

    def boom(prompt):
        raise AssertionError("gemini")

    monkeypatch.setattr("app.price_forecast.list_notices", fail)
    monkeypatch.setattr("app.price_forecast.classify_events", boom)
    result = forecast_player({"name": "손흥민", "season": "23TOTY"}, 1, now=NOW)

    assert result.signal == "근거 부족"
    assert result.score is None
    # test_player_lookup_error_holds_with_200
    def fail(spid):
        raise SQLAlchemyError("db")

    monkeypatch.setattr("app.datacenter.routes.list_player_grades", fail)
    saved = _capture_save(monkeypatch)

    with caplog.at_level("ERROR"):
        response = TestClient(app).post(f"/api/players/{SPID}/forecast?strong=3")

    assert response.status_code == 200
    assert response.json()["signal"] == "근거 부족"
    assert response.json()["score"] is None
    assert response.json()["up_factors"] == []
    assert saved == []
    assert "선수 조회에 실패했습니다" in caplog.text
    assert f"spid={SPID}" in caplog.text
    assert "strong=3" in caplog.text


def test_parsers_reject_a_missing_field():
    # test_parser_drops_model_score_and_rejects_a_missing_field
    parsed = parse_events(
        {"candidates": [{"content": {"parts": [{"text": json.dumps({"events": [_event()]})}]}}]}
    )
    assert "score" not in parsed[0]
    assert "signal" not in parsed[0]
    assert parsed[0]["rule_id"] == "N-003"

    sparse = {"rule_id": "N-003", "source_tier": "official", "relevance": "direct"}
    lenient = parse_events(
        {"candidates": [{"content": {"parts": [{"text": json.dumps({"events": [sparse, {"source_tier": "official"}]})}]}}]}
    )
    assert [event["rule_id"] for event in lenient] == ["N-003"]
    assert lenient[0]["incident_key"] == "N-003"
    assert lenient[0]["influence"] == "normal"
    assert lenient[0]["is_ad"] is False
    with pytest.raises(GeminiRequestError):
        parse_events({"candidates": []})
    # test_parser_reads_notice_interpretation_and_rejects_a_missing_field
    parsed = parse_interpretation(_gemini_payload(_interpretation_body()))

    assert parsed["summary"] == "주말 상점"
    assert parsed["periods"] == [{"label": "판매", "start": "2026-10-29", "end": None}]
    assert parsed["items"][0]["reward"] == "선수"
    assert "model" not in parsed

    incomplete = _interpretation_body()
    del incomplete["items"]
    with pytest.raises(GeminiRequestError):
        parse_interpretation(_gemini_payload(incomplete))

    wrong_type = _interpretation_body()
    wrong_type["periods"] = [{"label": "판매", "start": 1029, "end": None}]
    with pytest.raises(GeminiRequestError):
        parse_interpretation(_gemini_payload(wrong_type))

    with pytest.raises(GeminiRequestError):
        parse_interpretation(_gemini_payload({**_interpretation_body(), "periods": {"label": "판매"}}))


def test_missing_key_is_config_error_and_503_and_is_not_saved(monkeypatch):
    # test_missing_key_is_config_error
    monkeypatch.setenv("GEMINI_API_KEY", " ")

    with pytest.raises(GeminiConfigError):
        classify_events("분류만 하라")
    # test_forecast_without_api_key_is_503_and_is_not_saved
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
    assert response.json()["detail"] == "예측 키 없음"
    assert saved == []


def test_gemini_failure_is_request_error_and_502_and_is_not_saved(monkeypatch):
    # test_http_failure_is_request_error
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
    # test_gemini_error_is_502_and_is_not_saved
    _grades(monkeypatch, [_row()])
    _silence_sources(monkeypatch)
    saved = _capture_save(monkeypatch)

    def boom(prompt):
        raise GeminiRequestError("schema")

    monkeypatch.setattr("app.price_forecast.classify_events", boom)
    response = TestClient(app).post(f"/api/players/{SPID}/forecast?strong=1")

    assert response.status_code == 502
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
            "label": "유리한 메타",
            "evidence": "판매 종료",
            "source_label": "공식 공지",
            "score": "25",
            "explanation": "",
            "impact": "",
            "source_quote": "",
            "formula": "기본 25 × 출처(공식) 1 × 최신성 1 × 영향력(매우 높음) 1 × 관련도(직접) 1",
        }
    ]
    assert body["down_factors"] == []
    assert saved[0][2] == "약한 상승"
    assert saved[0][3] == Decimal("25")
    assert seen["headers"]["x-goog-api-key"] == "test-key"
    assert seen["body"]["generationConfig"]["responseMimeType"] == "application/json"
    assert seen["body"]["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 0}
    assert seen["timeout"] == 45.0
    assert "score" not in _schema_properties(seen["body"])
    assert "signal" not in _schema_properties(seen["body"])
    assert seen["url"].endswith("/models/gemini-3.5-flash:generateContent")


def test_missing_player_is_404_and_is_not_saved(monkeypatch):
    _grades(monkeypatch, [])
    monkeypatch.setattr("app.datacenter.routes.get_card", lambda spid: None)
    saved = _capture_save(monkeypatch)

    response = TestClient(app).post(f"/api/players/{SPID}/forecast?strong=1")

    assert response.status_code == 404
    assert saved == []


def test_no_valid_events_holds_and_is_not_saved(monkeypatch):
    _grades(monkeypatch, [_row()])
    _silence_sources(monkeypatch)
    saved = _capture_save(monkeypatch)
    _install_gemini(monkeypatch, [])

    response = TestClient(app).post(f"/api/players/{SPID}/forecast?strong=1")

    assert response.status_code == 200
    assert response.json()["signal"] == "근거 부족"
    assert response.json()["score"] is None
    assert response.json()["up_factors"] == []
    assert response.json()["down_factors"] == []
    assert saved == []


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

    response = client.get(f"/datacenter/players/{SPID}")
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
    assert "근거 부족" not in html
    assert "강한 상승" not in html
    assert "약한 상승" not in html
    redirected = client.get(f"/datacenter/cards/{SPID}", follow_redirects=False)
    assert redirected.status_code == 307
    assert redirected.headers["location"] == f"/datacenter/players/{SPID}?strong=1"


def _interpretation_body() -> dict:
    return {
        "summary": "주말 상점",
        "periods": [{"label": "판매", "start": "2026-10-29", "end": None}],
        "items": [{"name": "패키지", "per": "계정당 1", "reward": "선수"}],
    }


def _gemini_payload(body: dict) -> dict:
    return {"candidates": [{"content": {"parts": [{"text": json.dumps(body, ensure_ascii=False)}]}}]}


def test_interpret_notice_drops_a_failed_image_and_sends_the_text(monkeypatch):
    payload = _gemini_payload(_interpretation_body())
    seen: dict = {}

    class Response:
        def __init__(self, status_code=200, content=b"", content_type="image/png"):
            self.status_code = status_code
            self.content = content
            self.headers = {"content-type": content_type}

        def raise_for_status(self):
            if self.status_code >= 400:
                request = httpx.Request("GET", "https://img.example/bad.png")
                response = httpx.Response(self.status_code, request=request)
                raise httpx.HTTPStatusError("fail", request=request, response=response)

        def json(self):
            return payload

    class Client:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url, **kwargs):
            if url.endswith("bad.png"):
                return Response(status_code=404)
            return Response(content=b"png-bytes", content_type="image/png")

        def post(self, url, headers=None, json=None):
            seen["url"] = url
            seen["headers"] = headers
            seen["body"] = json
            return Response()

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.5-flash")
    monkeypatch.setattr("app.gemini_client.httpx.Client", Client)

    result = interpret_notice(
        title="상점",
        posted_at=datetime(2026, 10, 28, tzinfo=timezone.utc),
        body="본문만 남는다",
        images=("https://img.example/bad.png", "https://img.example/ok.png"),
    )

    parts = seen["body"]["contents"][0]["parts"]
    assert "본문만 남는다" in parts[0]["text"]
    assert "제목, 게시일, 본문, 첨부 이미지에 있는 내용만 쓴다." in parts[0]["text"]
    assert len(parts) == 2
    assert parts[1]["inlineData"]["mimeType"] == "image/png"
    assert parts[1]["inlineData"]["data"] == base64.b64encode(b"png-bytes").decode("ascii")
    assert seen["body"]["generationConfig"]["responseMimeType"] == "application/json"
    assert seen["body"]["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 0}
    assert seen["body"]["generationConfig"]["responseSchema"]["required"] == ["summary", "periods", "items"]
    assert seen["headers"]["x-goog-api-key"] == "test-key"
    assert result["summary"] == "주말 상점"
    assert result["model"] == "gemini-3.5-flash"
    assert result["interpreted_at"].endswith("+00:00")


def test_prompt_prefers_notice_interpretation_over_body(monkeypatch):
    captured: dict = {}

    def capture(prompt):
        captured["prompt"] = prompt
        return []

    monkeypatch.setattr("app.price_forecast.classify_events", capture)
    monkeypatch.setattr(
        "app.price_forecast.list_notices",
        lambda: [
            NoticeRow(
                source_url="https://example.com/notice",
                title="상점 공지",
                posted_at=NOW,
                body="본문표식",
                images=(),
                crawled_at=NOW,
                interpretation={
                    "summary": "해석요약표식",
                    "periods": [{"label": "판매", "start": "2026-10-29", "end": None}],
                    "items": [{"name": "패키지표식", "per": "1", "reward": "선수"}],
                },
            )
        ],
    )
    monkeypatch.setattr("app.price_forecast.list_talk_quotes", lambda: [])
    monkeypatch.setattr("app.price_forecast.list_talk_events", lambda: [])
    monkeypatch.setattr("app.price_forecast.list_price_judgments_for", lambda spid, strong: [])
    monkeypatch.setattr("app.price_forecast.list_price_alerts_for", lambda spid, strong: [])
    monkeypatch.setattr("app.price_forecast.list_forecasts", lambda spid, strong, limit=5: [])

    forecast_player({"name": "손흥민", "season": "23TOTY", "spid": SPID}, 1, now=NOW)

    prompt = captured["prompt"]
    assert "패키지표식" in prompt
    assert "2026-10-29" in prompt
    assert "해석요약표식" in prompt
    assert "본문표식" not in prompt
    assert (
        "공지에 interpretation이 있으면 기간과 패키지는 그 해석을 본문보다 우선한다. "
        "해석에 없는 규칙을 만들지 마라."
    ) in prompt


def test_prompt_keeps_notices_posted_within_seven_days(monkeypatch):
    _result, prompt = _forecast_with_notices(
        monkeypatch,
        [
            _notice("여드레전표식", NOW - timedelta(days=8)),
            _notice("엿새전표식", NOW - timedelta(days=6)),
            _notice("이레전표식", NOW - timedelta(days=7)),
            _notice("이레다음초표식", NOW - timedelta(days=7, seconds=1)),
            _notice("시각없음표식", None),
            _notice("시간대없음표식", datetime(2026, 11, 14, 12)),
            _notice("시간대없음서울이레표식", datetime(2026, 11, 7, 21)),
            _notice("시간대없음서울이레전표식", datetime(2026, 11, 7, 20, 59, 59)),
            _notice("서울이레표식", datetime(2026, 11, 7, 21, tzinfo=SEOUL)),
            _notice("서울이레전표식", datetime(2026, 11, 7, 20, 59, 59, tzinfo=SEOUL)),
            _notice("미래표식", NOW + timedelta(seconds=1)),
        ],
        "23TOTY",
    )

    assert "엿새전표식" in prompt
    assert "이레전표식" in prompt
    assert "서울이레표식" in prompt
    assert "여드레전표식" not in prompt
    assert "이레다음초표식" not in prompt
    assert "시각없음표식" not in prompt
    # 시간대 없는 시각은 SQLite가 시간대를 떼고 저장한 KST 시각이다.
    assert "시간대없음표식" in prompt
    assert "시간대없음서울이레표식" in prompt
    assert "시간대없음서울이레전표식" not in prompt
    assert "서울이레전표식" not in prompt
    assert "미래표식" not in prompt
    assert "E-009" not in BASE_SCORES
    assert "E-009" not in prompt


def test_pack_season_adds_factor_from_body_or_interpretation(monkeypatch):
    # test_empty_classification_adds_pack_season_weak_down
    result, _prompt = _forecast_with_notices(
        monkeypatch,
        [_notice("확정패키지", NOW, body="DR, 26KB 10~11강 확정 패키지")],
        "26KB",
    )

    assert len(result.factors) == 1
    factor = result.factors[0]
    assert factor.rule_id == "E-009"
    assert factor.incident_key == "pack-season"
    assert factor.score == Decimal("-12")
    assert factor.evidence == "판매 패키지에 26KB가 포함되어 공급이 늘 수 있습니다."
    assert factor.source_label == "확정패키지"
    assert result.score == Decimal("-12")
    assert result.signal == "약한 하락"
    # test_parenthetical_season_uses_the_code_before_the_mark
    result, _prompt = _forecast_with_notices(
        monkeypatch,
        [_notice("괄호공지", NOW - timedelta(days=7), body="DR, 26KB 10~11강 확정 패키지")],
        "26KB (11강)",
    )

    assert result.factors[0].evidence == "판매 패키지에 26KB가 포함되어 공급이 늘 수 있습니다."
    assert result.score == Decimal("-12")
    assert result.signal == "약한 하락"
    # test_interpretation_item_token_adds_pack_season_factor
    reward, _prompt = _forecast_with_notices(
        monkeypatch,
        [
            _notice(
                "보상공지",
                NOW,
                body="",
                interpretation={"items": [{"name": "구성", "per": "1", "reward": "UC 선수"}]},
            )
        ],
        "UC",
    )
    named, _prompt = _forecast_with_notices(
        monkeypatch,
        [
            _notice(
                "이름공지",
                NOW,
                body="",
                interpretation={"items": [{"name": "UC 선수", "reward": "꾸밈"}]},
            )
        ],
        "UC",
    )

    assert len(reward.factors) == 1
    assert reward.factors[0].score == Decimal("-12")
    assert reward.factors[0].evidence == "판매 패키지에 UC가 포함되어 공급이 늘 수 있습니다."
    assert reward.factors[0].source_label == "보상공지"
    assert reward.signal == "약한 하락"
    assert named.factors[0].source_label == "이름공지"
    assert named.score == Decimal("-12")


def test_pack_season_adds_no_factor_when_old_or_far_from_keyword(monkeypatch):
    # test_pack_season_older_than_seven_days_adds_no_factor
    result, prompt = _forecast_with_notices(
        monkeypatch,
        [_notice("오래된패키지", NOW - timedelta(days=8), body="DR, 26KB 10~11강 확정 패키지")],
        "26KB",
    )

    assert "오래된패키지" not in prompt
    assert result.factors == ()
    assert result.score is None
    assert result.signal == "근거 부족"
    # test_season_far_from_pack_keyword_adds_no_factor
    body = "의뢰 조건 DR, 26KB, 26TOTS" + ("나열" * 30) + "판매 패키지"
    result, _prompt = _forecast_with_notices(
        monkeypatch,
        [_notice("먼시즌", NOW, body=body)],
        "26KB",
    )

    assert result.factors == ()
    assert result.score is None
    assert result.signal == "근거 부족"
    # test_pack_window_counts_forty_eight_characters_without_whitespace
    inside, _prompt = _forecast_with_notices(
        monkeypatch,
        [_notice("안쪽", NOW, body="26KB" + ("\n" * 80) + ("가" * 44) + "패키지")],
        "26KB",
    )
    outside, _prompt = _forecast_with_notices(
        monkeypatch,
        [_notice("바깥", NOW, body="26KB" + ("가" * 45) + "선수팩")],
        "26KB",
    )

    assert inside.score == Decimal("-12")
    assert inside.signal == "약한 하락"
    assert outside.factors == ()
    assert outside.signal == "근거 부족"


def test_season_token_does_not_match_inside_a_longer_code(monkeypatch):
    body, _prompt = _forecast_with_notices(
        monkeypatch,
        [_notice("본문유클", NOW, body="26UCL 선수팩")],
        "UC",
    )
    reward, _prompt = _forecast_with_notices(
        monkeypatch,
        [
            _notice(
                "보상유클",
                NOW,
                body="",
                interpretation={"items": [{"name": "상자", "reward": "26UCL 선수"}]},
            )
        ],
        "UC",
    )
    tots, _prompt = _forecast_with_notices(
        monkeypatch,
        [_notice("토츠본문", NOW, body="26TOTS 패키지")],
        "TOTS",
    )

    assert body.factors == ()
    assert body.signal == "근거 부족"
    assert reward.factors == ()
    assert tots.factors == ()


def test_pack_season_factor_uses_only_the_latest_notice(monkeypatch):
    result, _prompt = _forecast_with_notices(
        monkeypatch,
        [
            _notice("이전패키지", NOW - timedelta(days=3), body="DR, 26KB 10~11강 확정 패키지"),
            _notice("최근패키지", NOW - timedelta(days=1), body="26KB 선수팩"),
            _notice("더이전패키지", NOW - timedelta(days=6), body="26KB 패키지"),
        ],
        "26KB",
    )

    assert len(result.factors) == 1
    assert result.factors[0].source_label == "최근패키지"
    assert result.factors[0].incident_key == "pack-season"
    assert result.score == Decimal("-12")
    assert result.signal == "약한 하락"


def _quote(
    *,
    event_key: str,
    spoken_on: date | datetime | None,
    quote: str,
    channel_name: str,
    video_title: str = "영상제목표식",
) -> TalkQuoteRow:
    return TalkQuoteRow(
        event_key=event_key,
        video_id=event_key,
        start_sec=1,
        direction="up",
        channel_name=channel_name,
        channel_code="mj",
        spoken_on=spoken_on,
        subject=f"{channel_name}주제",
        quote=quote,
        video_title=video_title,
        video_url=f"https://example.com/{event_key}",
        crawled_at=NOW,
    )


def test_prompt_keeps_quotes_spoken_within_seven_days(monkeypatch):
    captured: dict = {}
    long_quote = "시세\n상승 " + ("가" * 80)
    collapsed = " ".join(long_quote.split())
    summary = collapsed[:80] + "…"
    quotes = [
        _quote(event_key="six", spoken_on=date(2026, 11, 8), quote=long_quote, channel_name="엿새채널"),
        _quote(event_key="seven", spoken_on=date(2026, 11, 7), quote="이레발언표식", channel_name="이레채널"),
        _quote(event_key="today", spoken_on=date(2026, 11, 14), quote="당일발언표식", channel_name="당일채널"),
        _quote(event_key="eight", spoken_on=date(2026, 11, 6), quote="여드레발언전문표식", channel_name="여드레채널"),
        _quote(event_key="future", spoken_on=date(2026, 11, 15), quote="미래발언표식", channel_name="미래채널"),
        _quote(event_key="blank", spoken_on=None, quote="날짜없음표식", channel_name="날짜없음채널"),
        _quote(event_key="clock", spoken_on=NOW, quote="시각발언표식", channel_name="시각채널"),
    ]

    def capture(prompt):
        captured["prompt"] = prompt
        return []

    monkeypatch.setattr("app.price_forecast.classify_events", capture)
    monkeypatch.setattr("app.price_forecast.list_notices", lambda: [])
    monkeypatch.setattr("app.price_forecast.list_talk_quotes", lambda: quotes)
    monkeypatch.setattr("app.price_forecast.list_talk_events", lambda: [])
    monkeypatch.setattr("app.price_forecast.list_price_judgments_for", lambda spid, strong: [])
    monkeypatch.setattr("app.price_forecast.list_price_alerts_for", lambda spid, strong: [])
    monkeypatch.setattr("app.price_forecast.list_forecasts", lambda spid, strong, limit=5: [])

    forecast_player({"name": "손흥민", "season": "23TOTY", "spid": SPID}, 1, now=NOW)

    prompt = captured["prompt"]
    assert len(collapsed) > 80
    assert summary in prompt
    assert collapsed not in prompt
    assert "가" * 80 not in prompt
    assert "엿새채널" in prompt
    assert "이레발언표식" in prompt
    assert "당일발언표식" in prompt
    assert "여드레발언전문표식" not in prompt
    assert "미래발언표식" not in prompt
    assert "날짜없음표식" not in prompt
    assert "시각발언표식" not in prompt
    assert "영상제목표식" not in prompt

    monkeypatch.setattr("app.price_forecast.score_events", lambda *args, **kwargs: hold_forecast())
    forecast_player(
        {"name": "손흥민", "season": "23TOTY", "spid": SPID},
        1,
        now=datetime(2026, 11, 14, 12),
    )

    naive_prompt = captured["prompt"]
    assert summary not in naive_prompt
    assert "엿새채널" not in naive_prompt
    assert "이레발언표식" not in naive_prompt
    assert "당일발언표식" not in naive_prompt


def test_prompt_material_stays_within_three_thousand_characters():
    context = {
        "player": {
            "name": "손흥민",
            "season": "21TOTY",
            "strong": 13,
            "abilities": {f"스탯{index:03d}": index for index in range(400)},
            "compare": [f"시즌{index:03d}" for index in range(40)],
        },
        "notices": [],
        "talk_quotes": [],
        "talk_events": [],
        "price_judgments": [],
        "price_alerts": [],
        "past_forecasts": [],
    }

    raw = json.dumps(context, ensure_ascii=False)
    prompt = build_prompt(context)
    material = prompt.split("자료:\n", 1)[1].strip()
    parsed = json.loads(material)

    assert len(raw) > 3000
    assert len(material) <= 3000
    assert "스탯000" in context["player"]["abilities"]
    assert "스탯000" not in parsed["player"]["abilities"]
    assert "스탯399" in parsed["player"]["abilities"]
    assert "시즌000" not in material


def test_gemini_retries_busy_then_reports_quota(monkeypatch):
    statuses: list[int] = []
    payload = {"candidates": [{"content": {"parts": [{"text": json.dumps({"events": []})}]}}]}

    class Client:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, headers=None, json=None):
            status = plan.pop(0)
            statuses.append(status)
            request = httpx.Request("POST", url)
            return httpx.Response(status, request=request, json=payload)

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr("app.gemini_client.httpx.Client", Client)
    plan = [503, 200]
    assert classify_events("분류만 하라") == []
    assert statuses == [503, 200]

    _grades(monkeypatch, [_row()])
    _silence_sources(monkeypatch)
    saved = _capture_save(monkeypatch)
    plan = [429, 429, 429]
    response = TestClient(app).post(f"/api/players/{SPID}/forecast?strong=1")

    assert response.status_code == 429
    assert response.json()["detail"] == "한도 초과"
    assert statuses[2:] == [429, 429, 429]
    assert saved == []


def test_forecast_is_cached_per_card(monkeypatch):
    _grades(monkeypatch, [_row()])
    _silence_sources(monkeypatch)
    saved = _capture_save(monkeypatch)
    calls: list[str] = []

    def classify(prompt):
        calls.append(prompt)
        return parse_events({"candidates": [{"content": {"parts": [{"text": json.dumps({"events": [_event()]}, ensure_ascii=False)}]}}]})

    monkeypatch.setattr("app.price_forecast.classify_events", classify)
    client = TestClient(app)
    first = client.post(f"/api/players/{SPID}/forecast?strong=1").json()
    second = client.post(f"/api/players/{SPID}/forecast?strong=1").json()

    assert first == second
    assert len(calls) == 1
    assert len(saved) == 1


def test_market_supply_event_counts_without_player_relevance():
    market = _event(rule_id="E-011", relevance="none", source_tier="official", influence="very_high")
    unrelated = _event(rule_id="N-001", incident_key="other", relevance="market")

    result = score_events(
        [market, unrelated], player_name="손흥민", season="23TOTY", now=datetime.now(timezone.utc)
    )

    assert [factor.rule_id for factor in result.up_factors + result.down_factors] == ["E-011"]



def test_naive_timestamps_and_loose_labels_still_score():
    now = datetime(2026, 12, 10, 16, tzinfo=timezone.utc)
    supply = _event(
        rule_id=" e-013 ",
        relevance="Market",
        source_tier="Official ",
        influence="HIGH",
        observed_at="2026-12-08T00:00:00",
        effective_at="2026-12-10",
    )
    creator = _event(
        rule_id="C-004",
        incident_key="creator",
        source_tier="famous_creator",
        relevance="market",
        observed_at="2026.12.09",
    )

    result = score_events([supply, creator], player_name="음바페", season="EVO", now=now)
    broken = score_events([_event(observed_at="어제")], player_name="음바페", season="EVO", now=now)

    assert [factor.rule_id for factor in result.factors] == ["E-013", "C-004"]
    assert all(factor.score < 0 for factor in result.factors)
    assert broken.signal == "근거 부족"


def test_gemini_timeout_is_retried_then_reported_as_delay(monkeypatch):
    calls: list[int] = []

    class Client:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, *args, **kwargs):
            calls.append(1)
            raise httpx.ReadTimeout("slow")

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr("app.gemini_client.httpx.Client", Client)
    _grades(monkeypatch, [_row()])
    _silence_sources(monkeypatch)
    saved = _capture_save(monkeypatch)

    response = TestClient(app).post(f"/api/players/{SPID}/forecast?strong=1")

    assert response.status_code == 504
    assert response.json()["detail"] == "응답 지연"
    assert len(calls) == 3
    assert saved == []


def test_prompt_summarizes_notice_body_when_interpretation_is_missing(monkeypatch):
    body = "안녕하세요.\nGM 비올라입니다.\n신규 EVO 클래스 2종이 12/10(목) 정기점검 후 출시됩니다.\n" + "관련없는긴문장 " * 80
    _result, prompt = _forecast_with_notices(
        monkeypatch,
        [_notice("EVO 공지", NOW, body=body)],
        "23TOTY",
    )

    material = json.loads(prompt.split("자료:\n", 1)[1])
    summary = material["notices"][0]["summary"]
    assert "신규 EVO 클래스 2종이 12/10(목) 정기점검 후 출시됩니다" in summary
    assert "안녕하세요" not in summary
    assert len(summary) <= 300


def test_prompt_keeps_only_talk_events_within_seven_days(monkeypatch):
    def event(key: str, day: date | None) -> TalkEventRow:
        return TalkEventRow(
            event_key=key,
            kind="past",
            event_on=day,
            title=key,
            detail="",
            expected=False,
            source_name=None,
            source_url=None,
            index_from=None,
            index_to=None,
            index_pct=None,
            crawled_at=NOW,
        )

    captured: dict = {}
    monkeypatch.setattr("app.price_forecast.classify_events", lambda prompt: captured.setdefault("prompt", prompt) and [])
    monkeypatch.setattr("app.price_forecast.list_notices", lambda: [])
    monkeypatch.setattr("app.price_forecast.list_talk_quotes", lambda: [])
    monkeypatch.setattr(
        "app.price_forecast.list_talk_events",
        lambda: [
            event("여드레전표식", date(2026, 11, 6)),
            event("이레전표식", date(2026, 11, 7)),
            event("오늘표식", date(2026, 11, 14)),
            event("날짜없음표식", None),
        ],
    )
    monkeypatch.setattr("app.price_forecast.list_price_judgments_for", lambda spid, strong: [])
    monkeypatch.setattr("app.price_forecast.list_price_alerts_for", lambda spid, strong: [])
    monkeypatch.setattr("app.price_forecast.list_forecasts", lambda spid, strong, limit=5: [])

    forecast_player({"name": "손흥민", "season": "23TOTY", "spid": SPID}, 1, now=NOW)

    prompt = captured["prompt"]
    assert "이레전표식" in prompt
    assert "오늘표식" in prompt
    assert "여드레전표식" not in prompt
    assert "날짜없음표식" not in prompt
