from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from starlette.requests import Request

from app import squad_agent
from app.datacenter.routes import datacenter_squad_agent_report, datacenter_squad_agent_status
from app.squad_purchase import SquadPurchaseError


def test_goal_validation():
    today = date(2026, 12, 4)
    assert squad_agent.parse_goal("50.5", "2026-12-11", today=today) == (5_050_000_000, date(2026, 12, 11))
    assert squad_agent.format_eok(5_050_000_000) == "50.5"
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


def test_creator_opinion_alerts_owned_and_waits_interested():
    # test_owned_player_alerts_on_selected_creator_down_opinion
    now = datetime(2026, 12, 4, tzinfo=timezone.utc)
    card = SimpleNamespace(spid=123, name="테스트 선수", season="TEST", role="ST", strong=5, price=90, verdict="지금 검토", reason="낮은 가격대", change_pct=-7.0)
    result = {"name": "스쿼드", "formation": "4-3-3", "cards": [card], "total_price": 90, "priced_count": 1, "buy_count": 1, "wait_count": 0}
    quote = SimpleNamespace(channel_code="mj", channel_name="엠제이 TV", spoken_on=now.date(), subject="테스트 선수", quote="시세 하락 예상", direction="down", video_title="시세 분석", video_url="https://www.youtube.com/watch?v=12345678901", start_sec=15)
    previous = {"owned_keys": ["123:5"], "creator_filter": "mj", "cards": [{"spid": 123, "strong": 5, "recommendation": "보유 점검", "evidence": []}], "alerts": [], "alert_events": []}
    report, _ = squad_agent.build_report(result, None, None, [], [quote], now=now, previous=previous)
    assert report["cards"][0]["held"] is True
    assert report["cards"][0]["recommendation"] == "보유 재검토"
    assert report["cards"][0]["evidence"][0]["quote"] == "시세 하락 예상"
    assert report["cards"][0]["evidence"][0]["speaker"] == "엠제이 TV"
    assert len(report["alert_events"]) == 2
    assert "엠제이 TV" in report["alerts"][0]

    other_creator = dict(previous, creator_filter="bank")
    filtered, _ = squad_agent.build_report(result, None, None, [], [quote], now=now, previous=other_creator)
    assert filtered["cards"][0]["recommendation"] == "보유 점검"
    assert not filtered["alert_events"]
    # test_interested_player_waits_when_creator_opinion_is_negative
    recommendation, reason = squad_agent._recommendation(False, "지금 검토", [{"type": "유튜버 의견", "direction": "down"}])
    assert recommendation == "구매 관망"
    assert "하락 의견" in reason
    assert squad_agent._recommendation(False, "지금 검토", [])[0] == "구매 검토"


def test_preferences_validate_player_and_creator(monkeypatch):
    plan = SimpleNamespace(report={"cards": [{"spid": 123, "strong": 5, "held": False}]}, checked_at=datetime.now(timezone.utc))
    monkeypatch.setattr(squad_agent, "get_squad_agent_plan", lambda token: plan)
    saved = []
    monkeypatch.setattr(squad_agent, "update_squad_agent_plan", lambda *args: saved.append(args))
    monkeypatch.setattr(squad_agent, "refresh_plan", lambda token: None)
    squad_agent.set_plan_preferences("token", ["123:5"], "mj")
    assert saved[0][1]["owned_keys"] == ["123:5"]
    assert saved[0][1]["creator_filter"] == "mj"
    with pytest.raises(SquadPurchaseError):
        squad_agent.set_plan_preferences("token", ["999:1"], "mj")
    with pytest.raises(SquadPurchaseError):
        squad_agent.set_plan_preferences("token", [], "unknown")


def test_status_reports_when_plan_is_due(monkeypatch):
    from app.datacenter.routes import datacenter_squad_agent_status

    plan = SimpleNamespace(next_check_at=datetime(2026, 12, 1), report={"alert_events": [{"id": "one", "message": "확인"}], "checked_at": "2026-12-01 09:00"})
    monkeypatch.setattr("app.datacenter.routes.get_squad_agent_plan", lambda token: plan)
    status = datacenter_squad_agent_status("a" * 32)
    assert status["due"] is True
    assert status["events"][0]["id"] == "one"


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
    assert f"fc_insight_plan={token}" in response.headers["set-cookie"]
    status = datacenter_squad_agent_status(token)
    assert status["events"] == []
    assert status["due"] is False
    squad_agent.refresh_plan(token)
    assert counter["calls"] == 2
