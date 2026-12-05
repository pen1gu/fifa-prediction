import pytest
from fastapi.testclient import TestClient

from app.main import app


def test_local_datacenter_ui():
    client = TestClient(app)
    response = client.get("/datacenter/players")
    assert response.status_code == 200
    assert "datacenter.css" in response.text
    assert "player_list" in response.text or "load_card_meta.py" in response.text
    assert "players_shell" not in response.text
    assert "bootstrap.js" not in response.text


@pytest.mark.parametrize(
    ("path", "title"),
    [
        ("/datacenter/notices", "공지"),
        ("/datacenter/talk", "유튜버 시세 분석"),
        ("/datacenter/watches", "시세 알림"),
    ],
)
def test_datacenter_collected_pages(path, title):
    client = TestClient(app)
    response = client.get(path)
    assert response.status_code == 200
    assert title in response.text


@pytest.mark.parametrize(
    "path",
    [
        "/datacenter/cards",
        "/datacenter/cards?strong=0",
        "/datacenter/cards?sort=nope",
        "/datacenter/cards?order=sideways",
        "/datacenter/seasons",
        "/datacenter/alerts",
    ],
)
def test_removed_datacenter_lists_are_404(path):
    client = TestClient(app)
    assert client.get(path).status_code == 404


def test_datacenter_judgments_redirects_to_watches():
    client = TestClient(app)
    response = client.get("/datacenter/judgments", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == "/datacenter/watches"


@pytest.mark.parametrize(
    "path",
    [
        "/datacenter/daily/dailysquad",
        "/datacenter/daily/dailyrecord",
        "/datacenter/daily/dailytrade",
        "/datacenter/daily/dailyrank",
        "/datacenter/daily/not-a-kind",
    ],
)
def test_datacenter_daily_unknown_kind_is_404(path):
    client = TestClient(app)
    response = client.get(path)
    assert response.status_code == 404


def test_root_serves_local_datacenter():
    client = TestClient(app)
    response = client.get("/")
    assert response.status_code == 200
    assert "에이전트 브리핑" in response.text
    assert "스쿼드 점검 시작" in response.text
