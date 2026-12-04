from datetime import datetime, timezone
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.datacenter.home import build_home
from app.db import PricePointRow
from app.main import app


def test_home_uses_real_watch_points_without_claiming_market_index(monkeypatch):
    from app.datacenter import routes

    at = datetime(2026, 12, 4, tzinfo=timezone.utc)
    watch = SimpleNamespace(spid=123, strong=5, name="손흥민", points=(PricePointRow("12.01", 100_000_000, at), PricePointRow("12.02", 110_000_000, at)), last_run_at=at, registered_at=at)
    monkeypatch.setattr(routes, "list_price_watches", lambda: [watch])
    monkeypatch.setattr(routes, "list_price_judgments", lambda: [])
    monkeypatch.setattr(routes, "list_notices", lambda: [])
    response = TestClient(app).get("/")
    assert response.status_code == 200
    assert "손흥민" in response.text
    assert "1.1" in response.text
    assert "FC 온라인 전체 시장 지수는 아닙니다" in response.text
    assert "마지막 수집" in response.text


def test_home_shows_last_opened_plan_and_agent_action(monkeypatch):
    from app.datacenter import routes

    token = "a" * 32
    report = {
        "name": "나의 팀", "formation": "4-3-3", "status": "재확인 예정", "summary": "선수 가격을 다시 확인합니다.",
        "total_price": 10_000_000_000, "budget_bp": 12_000_000_000, "budget_status": "예산 이내",
        "checked_at": "2026-12-04 12:00", "next_check_at": "2026-12-05 12:00", "recommended_buy_count": 1,
        "cards": [{"name": "테스트 선수", "spid": 123, "season": "DC", "strong": 5, "change_pct": -8.0, "held": False, "recommendation": "구매 검토", "recommendation_reason": "최근 가격이 낮은 구간입니다.", "reason": "최근 가격이 하락했습니다.", "photo_url": None}],
        "alerts": ["테스트 선수 가격을 확인하세요."],
    }
    plan = SimpleNamespace(report=report)
    monkeypatch.setattr(routes, "get_squad_agent_plan", lambda value: plan if value == token else None)
    monkeypatch.setattr(routes, "list_price_watches", lambda: [])
    monkeypatch.setattr(routes, "list_price_judgments", lambda: [])
    monkeypatch.setattr(routes, "list_notices", lambda: [])
    client = TestClient(app)
    client.cookies.set("fc_insight_plan", token)
    response = client.get("/")
    assert response.status_code == 200
    assert "나의 팀" in response.text
    assert "100" in response.text
    assert "구매 검토" in response.text
    assert "판단 이유 보기" in response.text
    assert "최근 가격이 낮은 구간입니다." in response.text
    assert f"/datacenter/squad-purchase/agent/{token}" in response.text


def test_home_chart_requires_history():
    at = datetime(2026, 12, 4, tzinfo=timezone.utc)
    watch = SimpleNamespace(points=(PricePointRow("12.04", 100, at),), last_run_at=at, registered_at=at)
    assert build_home(None, [watch], [], [], None)["market_chart"] is None


def test_small_price_uses_man_bp():
    from app.datacenter.home import _price

    assert _price(295_000) == ("29.5", "만 BP")
