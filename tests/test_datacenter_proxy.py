from fastapi.testclient import TestClient

from app.main import app


def test_local_pages_and_redirect():
    client = TestClient(app)
    players = client.get("/datacenter/players")
    assert players.status_code == 200
    assert "datacenter.css" in players.text
    assert "player_list" in players.text or "load_card_meta.py" in players.text
    assert "players_shell" not in players.text
    assert "bootstrap.js" not in players.text
    root = client.get("/")
    assert root.status_code == 200
    assert "에이전트 브리핑" in root.text
    assert "스쿼드 점검 시작" in root.text
    judgments = client.get("/datacenter/judgments", follow_redirects=False)
    assert judgments.status_code == 307
    assert judgments.headers["location"] == "/datacenter/watches"


def test_removed_and_unknown_routes_are_404():
    client = TestClient(app)
    for path in [
        "/datacenter/cards",
        "/datacenter/cards?strong=0",
        "/datacenter/cards?sort=nope",
        "/datacenter/cards?order=sideways",
        "/datacenter/seasons",
        "/datacenter/alerts",
        "/datacenter/daily/dailysquad",
        "/datacenter/daily/dailyrecord",
        "/datacenter/daily/dailytrade",
        "/datacenter/daily/dailyrank",
        "/datacenter/daily/not-a-kind",
    ]:
        assert client.get(path).status_code == 404, path
