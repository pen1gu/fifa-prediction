from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app.db import CardRow, PlayerRow, SeasonRow, list_datacenter_cards, upsert_cards, upsert_players, upsert_seasons
from app.main import app


@pytest.fixture
def isolated_db(monkeypatch, tmp_path):
    import app.db as db

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 'players.db').as_posix()}")
    yield
    monkeypatch.undo()
    db.database_url()


def _row(spid: int, name: str, strong: int, price: int | None, season: str = "23TOTS") -> PlayerRow:
    return PlayerRow(
        spid=spid,
        name=name,
        season=season,
        strong=strong,
        price=price,
        photo_url=None,
        card_meta=None,
        crawled_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
    )


def _seed() -> None:
    upsert_seasons(
        [
            SeasonRow(season_id=1, class_name="A", season_img=None),
            SeasonRow(season_id=2, class_name="Z", season_img=None),
            SeasonRow(season_id=3, class_name="M", season_img=None),
            SeasonRow(season_id=4, class_name="B", season_img=None),
        ]
    )
    upsert_cards(
        [
            CardRow(spid=1, name="김민재", season_id=1),
            CardRow(spid=2, name="홍길동", season_id=2),
            CardRow(spid=3, name="손흥민", season_id=3),
            CardRow(spid=4, name="음바페", season_id=4),
        ]
    )
    upsert_players(
        [
            _row(2, "홍길동", 5, 9999, season="Z"),
            _row(3, "손흥민", 1, 10, season="M"),
            _row(4, "음바페", 1, 200, season="B"),
            _row(4, "음바페", 5, 1, season="B"),
        ]
    )


def test_list_datacenter_cards_pages_collected_before_uncollected(isolated_db):
    _seed()
    first, total, filtered = list_datacenter_cards("", limit=1, offset=0, strong=1, sort="price", order="desc")
    second, _, _ = list_datacenter_cards("", limit=1, offset=1, strong=1, sort="price", order="desc")
    third, _, _ = list_datacenter_cards("", limit=1, offset=2, strong=1, sort="price", order="desc")
    fourth, _, _ = list_datacenter_cards("", limit=1, offset=3, strong=1, sort="price", order="desc")
    assert total == 4
    assert filtered == 4
    assert [row.spid for row in first] == [4]
    assert [row.spid for row in second] == [3]
    assert [row.spid for row in third] == [2]
    assert [row.spid for row in fourth] == [1]

    ascending, _, _ = list_datacenter_cards("", limit=4, offset=0, strong=1, sort="price", order="asc")
    assert [row.spid for row in ascending] == [3, 4, 2, 1]

    by_name, _, _ = list_datacenter_cards("", limit=1, offset=0, strong=1, sort="name", order="asc")
    assert [row.spid for row in by_name] == [3]
    named, named_total, named_filtered = list_datacenter_cards("손", limit=100, offset=0, strong=1, sort="name", order="asc")
    assert named_total == 4
    assert named_filtered == 1
    assert [row.spid for row in named] == [3]

    by_season, _, _ = list_datacenter_cards("", limit=4, offset=0, strong=1, sort="season", order="asc")
    assert [row.spid for row in by_season] == [4, 3, 2, 1]


def test_players_page_lists_collected_name_before_uncollected(isolated_db):
    upsert_seasons(
        [
            SeasonRow(season_id=1, class_name="HG", season_img=None),
            SeasonRow(season_id=2, class_name="23 TOTS", season_img=None),
        ]
    )
    upsert_cards(
        [
            CardRow(spid=1, name="김민재", season_id=1),
            CardRow(spid=2, name="홍길동", season_id=2),
        ]
    )
    upsert_players([_row(2, "홍길동", 3, None, season="23 TOTS")])

    response = TestClient(app).get("/datacenter/players")

    assert response.status_code == 200
    text = response.text
    assert text.index("홍길동") < text.index("김민재")
    assert 'href="/datacenter/players/2?strong=1"' in text
    assert 'href="/datacenter/players/1?strong=1"' in text
    assert "23 TOTS" in text
    assert "검색 결과 <strong>2</strong>명" in text
    assert "전체 선수 <strong>2</strong>명" in text
    assert "1강 수집분이 없어 3강 수집분을 보여 줍니다." in text


def test_players_page_guides_card_load_only_when_cards_are_missing(isolated_db):
    empty = TestClient(app).get("/datacenter/players")
    assert empty.status_code == 200
    assert "poetry run python scripts/load_card_meta.py" in empty.text
    assert "조건에 맞는 선수가 없습니다." not in empty.text

    upsert_cards([CardRow(spid=1, name="김민재", season_id=1)])
    missed = TestClient(app).get("/datacenter/players", params={"name": "없는선수"})
    assert missed.status_code == 200
    assert "조건에 맞는 선수가 없습니다." in missed.text
    assert "load_card_meta.py" not in missed.text
    assert "전체 선수 <strong>1</strong>명" in missed.text
