import json
import re
from datetime import date, datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from app.datacenter.present import (
    chart_price_points,
    price_point_anchor,
    sort_price_points_by_month_day,
)
from app.db import PricePointRow, PriceWatchRow
from app.main import app

SPID = 864200104
PHOTO = "https://cdn.example/son.png"
BADGE = "https://cdn.example/season.png"
ABILITY = "https://cdn.example/ability-badge.png"
NOT_FOUND = "https://fco.dn.nexoncdn.co.kr/live/externalAssets/common/players/not_found.png"


def test_sort_price_points():
    # test_sort_price_points_puts_december_before_january_anchor
    anchor = date(2026, 1, 15)
    points = [
        {"label": "1.10", "value": 200},
        {"label": "12.20", "value": 100},
        {"label": "1.2", "value": 150},
    ]

    labels = [point["label"] for point in sort_price_points_by_month_day(points, anchor)]

    assert labels == ["12.20", "1.2", "1.10"]
    # test_sort_price_points_orders_same_year_october_days
    anchor = date(2026, 11, 1)
    points = [
        {"label": "10.17", "value": 20},
        {"label": "11.1", "value": 30},
        {"label": "10.16", "value": 10},
    ]

    labels = [point["label"] for point in sort_price_points_by_month_day(points, anchor)]

    assert labels == ["10.16", "10.17", "11.1"]
    assert labels.index("10.17") > labels.index("10.16")
    # test_sort_price_points_keeps_unparsed_labels_stable_at_the_end
    anchor = date(2026, 11, 1)
    points = [
        {"label": "곧", "value": 1},
        {"label": "10.16", "value": 2},
        {"label": "2.31", "value": 3},
        {"label": "메모", "value": 4},
    ]

    labels = [point["label"] for point in sort_price_points_by_month_day(points, anchor)]

    assert labels == ["10.16", "곧", "2.31", "메모"]


def test_chart_price_points_keeps_label_and_value_in_chart_order():
    anchor = date(2026, 11, 1)
    points = [
        {"label": "10.17", "value": 20, "extra": True},
        {"label": "10.16", "value": 10},
    ]

    assert chart_price_points(points, anchor) == [
        {"label": "10.16", "value": 10},
        {"label": "10.17", "value": 20},
    ]


def test_price_point_anchor():
    # test_price_point_anchor_uses_shared_crawled_at
    crawled = datetime(2026, 1, 15, tzinfo=timezone.utc)
    later = datetime(2026, 2, 1, tzinfo=timezone.utc)
    points = [
        PricePointRow(label="1.10", value=1, crawled_at=crawled),
        PricePointRow(label="12.20", value=2, crawled_at=crawled),
    ]

    assert price_point_anchor(points, later, later) == crawled
    # test_price_point_anchor_uses_last_run_when_crawled_at_differs
    first = datetime(2026, 1, 15, tzinfo=timezone.utc)
    second = datetime(2026, 1, 16, tzinfo=timezone.utc)
    last_run = datetime(2026, 1, 20, tzinfo=timezone.utc)
    registered = datetime(2025, 12, 1, tzinfo=timezone.utc)
    points = [
        PricePointRow(label="1.10", value=1, crawled_at=first),
        PricePointRow(label="1.11", value=2, crawled_at=second),
    ]

    assert price_point_anchor(points, last_run, registered) == last_run
    assert price_point_anchor(points, None, registered) == registered
    assert price_point_anchor((), None, registered) == registered


def test_watch_list_links_registered_players_without_judgments(monkeypatch):
    monkeypatch.setattr("app.datacenter.routes.list_price_watches", lambda: [_watch(1, "손흥민"), _watch(3, "이강인", photo=None)])
    monkeypatch.setattr("app.datacenter.routes.list_price_judgments", lambda: [])

    response = TestClient(app).get("/datacenter/watches")

    assert response.status_code == 200
    assert 'href="/datacenter/watches/864200104?strong=1"' in response.text
    assert 'href="/datacenter/watches/864200104?strong=3"' in response.text
    assert "손흥민" in response.text
    assert "이강인" in response.text
    assert "1강" in response.text
    assert "3강" in response.text
    assert "2만 9,800" in response.text
    assert PHOTO in response.text
    assert BADGE in response.text
    assert NOT_FOUND in response.text
    assert ABILITY not in response.text
    assert "<span>판정</span>" in response.text
    assert "<span>변동</span>" in response.text
    assert "<span>판정 시각</span>" in response.text
    assert response.text.count('<div class="td">-</div>') == 6
    assert "시세 포인트" not in response.text
    assert "다음 실행" not in response.text
    assert "마지막 실행" not in response.text
    assert "spid" not in response.text


def test_watch_detail_chart_json_is_oldest_first(monkeypatch):
    monkeypatch.setattr("app.datacenter.routes.get_price_watch", lambda spid, strong: _watch(1, "손흥민"))

    response = TestClient(app).get(f"/datacenter/watches/{SPID}?strong=1")

    assert response.status_code == 200
    assert 'href="/datacenter/watches">뒤로가기' in response.text
    assert "price-chart.js" in response.text
    assert 'id="priceChart"' in response.text
    assert "손흥민" in response.text
    assert "1강" in response.text
    assert "2만 9,800" in response.text
    assert "판정 시각" not in response.text
    assert "다음 실행" not in response.text
    assert "마지막 실행" not in response.text
    assert ABILITY not in response.text
    assert _price_json(response.text) == [
        {"label": "12.20", "value": 100},
        {"label": "1.2", "value": 150},
        {"label": "1.10", "value": 200},
        {"label": "메모", "value": 1},
    ]


def test_watch_detail_unregistered_404_and_database_error_503(monkeypatch):
    # test_unregistered_watch_detail_is_404
    seen = {}

    def missing(spid, strong):
        seen["spid"] = spid
        seen["strong"] = strong
        return None

    monkeypatch.setattr("app.datacenter.routes.get_price_watch", missing)

    response = TestClient(app).get(f"/datacenter/watches/{SPID}")

    assert response.status_code == 404
    assert seen == {"spid": SPID, "strong": 1}
    client = TestClient(app)
    assert client.get(f"/datacenter/watches/{SPID}?strong=0").status_code == 422
    assert client.get(f"/datacenter/watches/{SPID}?strong=14").status_code == 422
    # test_watch_detail_database_error_is_503
    def down(spid, strong):
        raise SQLAlchemyError("down")

    monkeypatch.setattr("app.datacenter.routes.get_price_watch", down)

    response = TestClient(app).get(f"/datacenter/watches/{SPID}?strong=1")

    assert response.status_code == 503


def _watch(strong: int, name: str, *, photo: str | None = PHOTO) -> PriceWatchRow:
    crawled = datetime(2026, 1, 15, 3, tzinfo=timezone.utc)
    return PriceWatchRow(
        spid=SPID,
        strong=strong,
        name=name,
        registered_at=crawled,
        next_run_at=crawled,
        last_run_at=crawled,
        last_current_text="2만 9,800",
        image_urls=(ABILITY,),
        points=(
            PricePointRow(label="1.10", value=200, crawled_at=crawled),
            PricePointRow(label="1.2", value=150, crawled_at=crawled),
            PricePointRow(label="12.20", value=100, crawled_at=crawled),
            PricePointRow(label="메모", value=1, crawled_at=crawled),
        ),
        photo_url=photo,
        season="23TOTY",
        card_meta={"season_img": BADGE},
    )


def _price_json(html: str) -> list[dict]:
    matched = re.search(r'id="priceJson">(.*?)</script>', html)
    assert matched is not None
    return json.loads(matched.group(1))
