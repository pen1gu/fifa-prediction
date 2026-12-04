from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from starlette.requests import Request

from app import squad_agent
from app.datacenter.routes import datacenter_squad_agent_report
from app.squad_purchase import SquadPurchaseError


def test_goal_validation():
    today = date(2026, 12, 4)
    assert squad_agent.parse_goal("50,000", "2026-12-11", today=today) == (50000, date(2026, 12, 11))
    with pytest.raises(SquadPurchaseError):
        squad_agent.parse_goal("-1", "", today=today)
    with pytest.raises(SquadPurchaseError):
        squad_agent.parse_goal("", "2027-02-01", today=today)


def test_report_records_new_buy_signal_and_budget_crossing():
    now = datetime(2026, 12, 4, tzinfo=timezone.utc)
    card = SimpleNamespace(spid=123, name="테스트 선수", season="TEST", role="ST", strong=5, price=90, verdict="지금 검토", reason="낮은 가격대", change_pct=-7.0)
    result = {"name": "스쿼드", "formation": "4-3-3", "cards": [card], "total_price": 90, "priced_count": 1, "buy_count": 1, "wait_count": 0}
    notice = SimpleNamespace(title="테스트 선수 이벤트", body="", posted_at=now, source_url="https://example.com/notice")
    previous = {"cards": [{"spid": 123, "strong": 5, "verdict": "1~3일 관망"}], "budget_status": "예산 초과"}
    report, next_check = squad_agent.build_report(result, 100, now.date() + timedelta(days=1), [notice], [], now=now, previous=previous)
    assert report["budget_status"] == "예산 이내"
    assert len(report["alerts"]) == 2
    assert report["cards"][0]["evidence"][0]["type"] == "공식 공지"
    assert next_check == now + timedelta(hours=6)


def test_agent_plan_persists_and_refreshes(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 'agent.db').as_posix()}")
    counter = {"calls": 0}

    def fake_check(feed_id, budget_bp, deadline, previous=None):
        counter["calls"] += 1
        report = {"name": "테스트 팀", "formation": "4-3-3", "cards": [], "total_price": 0, "priced_count": 0, "buy_count": 0, "wait_count": 0, "budget_bp": budget_bp, "budget_status": "확인 불가", "deadline": None, "checked_at": "2026-12-04 12:00", "next_check_at": "2026-12-05 12:00", "status": "재확인 예정", "alerts": []}
        return report, datetime.now(timezone.utc), datetime.now(timezone.utc) + timedelta(days=1)

    monkeypatch.setattr(squad_agent, "_check", fake_check)
    token = squad_agent.start_plan("8BHPL9G8K70X8XR", 1000000, None)
    request = Request({"type": "http", "method": "GET", "path": f"/datacenter/squad-purchase/agent/{token}", "headers": []})
    response = datacenter_squad_agent_report(request, token)
    assert "테스트 팀" in response.body.decode()
    squad_agent.refresh_plan(token)
    assert counter["calls"] == 2
