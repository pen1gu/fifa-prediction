import pytest
from fastapi.testclient import TestClient

from app.main import app


def test_local_datacenter_ui():
    client = TestClient(app)
    response = client.get("/datacenter/players")
    assert response.status_code == 200
    assert "datacenter.css" in response.text
    assert "player_list" in response.text or "적재된 선수가 없습니다" in response.text
    assert "players_shell" not in response.text
    assert "bootstrap.js" not in response.text


@pytest.mark.parametrize(
    ("path", "title"),
    [
        ("/datacenter/cards", "카드"),
        ("/datacenter/seasons", "시즌"),
        ("/datacenter/notices", "공지"),
        ("/datacenter/talk", "유튜버 시세 분석"),
        ("/datacenter/daily/dailysquad", "데일리"),
        ("/datacenter/daily/dailyrecord", "데일리"),
        ("/datacenter/daily/dailytrade", "데일리"),
        ("/datacenter/daily/dailyrank", "데일리"),
        ("/datacenter/watches", "시세 알림"),
        ("/datacenter/judgments", "시세 판정"),
        ("/datacenter/alerts", "받은 알림"),
    ],
)
def test_datacenter_collected_pages(path, title):
    client = TestClient(app)
    response = client.get(path)
    assert response.status_code == 200
    assert title in response.text


def test_datacenter_cards_has_strong_selector():
    client = TestClient(app)
    response = client.get("/datacenter/cards")
    assert response.status_code == 200
    assert 'name="strong"' in response.text
    assert 'value="1" selected' in response.text
    assert 'value="13"' in response.text
    assert "선수명을 입력하면 카드를 찾습니다." in response.text or "적재된 카드가 없습니다" in response.text
    assert client.get("/datacenter/cards?strong=0").status_code == 422
    assert client.get("/datacenter/cards?sort=nope").status_code == 422
    assert client.get("/datacenter/cards?order=sideways").status_code == 422


def test_datacenter_daily_unknown_kind_is_404():
    client = TestClient(app)
    response = client.get("/datacenter/daily/not-a-kind")
    assert response.status_code == 404


def test_root_serves_local_datacenter():
    client = TestClient(app)
    response = client.get("/")
    assert response.status_code == 200
    assert "에이전트 브리핑" in response.text
    assert "스쿼드 점검 시작" in response.text
