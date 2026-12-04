import pytest
from starlette.requests import Request

from app.datacenter.routes import datacenter_squad_purchase
from app.squad_purchase import SquadPurchaseError, analyze_squad, judge_purchase, parse_feed_id


def test_feed_id_rejects_unsafe_input():
    with pytest.raises(SquadPurchaseError):
        parse_feed_id("https://example.com/feed")
    assert parse_feed_id(" 8BHPL9G8K70X8XR ") == "8BHPL9G8K70X8XR"


def test_purchase_judgment_requires_history():
    assert judge_purchase(100, [])[0] == "판단 보류"
    falling = [{"value": value} for value in [130, 125, 120, 115, 108, 100]]
    rising = [{"value": value} for value in [100, 105, 110, 115, 120, 130]]
    assert judge_purchase(100, falling)[0] == "지금 검토"
    assert judge_purchase(130, rising)[0] == "1~3일 관망"


def test_squad_excludes_bench_and_renders_result(monkeypatch):
    from app import squad_purchase

    info = {"squadName": "테스트 팀", "formation": "4-3-3", "players": [
        {"state": 1, "spid": 280215698, "buildUp": 11, "name": "선발", "season": "22UCL", "role": "gk", "price": "1,250,000,000"},
        {"state": 0, "spid": 123456789, "buildUp": 1, "name": "후보", "price": "100"},
    ]}
    monkeypatch.setattr(squad_purchase, "fetch_player_price", lambda *_: "chart")
    monkeypatch.setattr(squad_purchase, "parse_player_price", lambda *_: {"points": [{"value": v} for v in [130, 125, 120, 115, 108, 100]]})
    monkeypatch.setattr("app.datacenter.routes.fetch_squad", lambda *_: info)
    result = analyze_squad(info)
    assert len(result["cards"]) == 1
    assert result["total_price"] == 1_250_000_000
    request = Request({"type": "http", "method": "GET", "path": "/datacenter/squad-purchase", "headers": []})
    response = datacenter_squad_purchase(request, "8BHPL9G8K70X8XR")
    assert response.status_code == 200
    assert "테스트 팀" in response.body.decode()
    assert "<strong>후보</strong>" not in response.body.decode()
