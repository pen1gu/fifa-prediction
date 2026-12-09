from dataclasses import replace
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from app.db import CardRow, PlayerRow
from app.ingest import strongs_needing_detail
from app.main import app

SPID = 864200104
SEASON_IMG = "https://ssl.nexon.com/s2/game/fc/online/obt/externalAssets/new/season/TK.png"
COLLECT_LABEL = "선수 정보를 불러오는 중입니다"
ALL_STRONGS = ",".join(str(strong) for strong in range(1, 14))


def _row(strong: int, meta: dict | None, *, spid: int = SPID, name: str = "손흥민") -> PlayerRow:
    return PlayerRow(
        spid=spid,
        name=name,
        season="23TOTY",
        strong=strong,
        price=1000 * strong,
        photo_url=None,
        card_meta=meta,
        crawled_at=datetime(2026, 11, 14, tzinfo=timezone.utc),
    )


def _fresh_detail(moment: datetime) -> dict:
    return {
        "detail": {
            "fetched_at": moment.isoformat(),
            "position_ovr": [{"pos": "LW", "ovr": "112"}],
            "price": {"points": [{"label": "11.14", "value": 100}]},
            "profile": {"ovr": "112", "skill_stars": None},
        }
    }


def _card(spid: int = SPID) -> CardRow:
    return CardRow(
        spid=spid,
        name="손흥민",
        season_id=864,
        class_name="23TOTY",
        season_img=SEASON_IMG,
    )


def test_strongs_needing_detail_keeps_fresh_and_includes_stale_or_missing():
    now = datetime(2026, 11, 14, 12, tzinfo=timezone.utc)
    rows = [
        _row(1, _fresh_detail(now - timedelta(hours=1))),
        _row(4, _fresh_detail(now - timedelta(hours=6))),
        _row(5, {"detail": {"career": []}}),
        _row(6, {"detail": {"profile": {"ovr": "90"}}}),
    ]
    assert strongs_needing_detail(rows, now) == [2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13]


def test_player_page_shows_collect_progress_when_detail_is_empty(monkeypatch):
    row = _row(1, {})
    monkeypatch.setattr("app.datacenter.routes.list_player_grades", lambda spid: [row])

    def fail(*args, **kwargs):
        raise AssertionError("page must not collect")

    monkeypatch.setattr("app.ingest.merge_stored_details", fail)
    monkeypatch.setattr("app.ingest.refresh_player_grades", fail)

    response = TestClient(app).get(f"/datacenter/players/{row.spid}")

    assert response.status_code == 200
    assert row.name in response.text
    assert COLLECT_LABEL in response.text
    assert "상세 미수집" not in response.text
    assert 'role="progressbar"' in response.text
    assert f'data-strongs="{ALL_STRONGS}"' in response.text
    assert f'data-url="/datacenter/players/{row.spid}/collect"' in response.text
    assert "collect.js" in response.text


def test_player_page_hides_progress_when_fresh_and_lists_only_stale_grades(monkeypatch):
    # test_player_page_hides_collect_progress_when_details_are_fresh
    now = datetime.now(timezone.utc)
    rows = [_row(strong, _fresh_detail(now)) for strong in range(1, 14)]
    monkeypatch.setattr("app.datacenter.routes.list_player_grades", lambda spid: rows)

    response = TestClient(app).get(f"/datacenter/players/{SPID}")

    assert response.status_code == 200
    assert "손흥민" in response.text
    assert COLLECT_LABEL not in response.text
    assert "상세 미수집" not in response.text
    assert "data-strongs" not in response.text
    assert "collect.js" not in response.text
    # test_player_page_lists_only_grades_that_need_collect
    now = datetime.now(timezone.utc)
    rows = [_row(1, _fresh_detail(now)), _row(2, {"detail": {}})]
    monkeypatch.setattr("app.datacenter.routes.list_player_grades", lambda spid: rows)

    response = TestClient(app).get(f"/datacenter/players/{SPID}")

    assert response.status_code == 200
    assert 'data-strongs="2,3,4,5,6,7,8,9,10,11,12,13"' in response.text
    assert 'data-strongs="1,' not in response.text
    assert COLLECT_LABEL in response.text


def test_card_page_shows_collect_progress_when_player_row_is_missing(monkeypatch):
    card = _card()
    monkeypatch.setattr("app.datacenter.routes.list_player_grades", lambda spid: [])
    monkeypatch.setattr(
        "app.datacenter.routes.get_card",
        lambda spid: card if spid == card.spid else None,
    )

    client = TestClient(app)
    response = client.get(f"/datacenter/players/{card.spid}")

    assert response.status_code == 200
    assert card.name in response.text
    assert COLLECT_LABEL in response.text
    assert "상세 미수집" not in response.text
    assert 'role="progressbar"' in response.text
    assert f'data-strongs="{ALL_STRONGS}"' in response.text
    assert f'data-url="/datacenter/players/{card.spid}/collect"' in response.text
    redirected = client.get(f"/datacenter/cards/{card.spid}", follow_redirects=False)
    assert redirected.status_code == 307
    assert redirected.headers["location"] == f"/datacenter/players/{card.spid}?strong=1"


def test_collect_post_saves_one_grade_and_skips_fresh(monkeypatch):
    fresh = _row(2, _fresh_detail(datetime.now(timezone.utc)))
    stale = _row(1, {})
    card = _card()
    stored = [stale, fresh]
    monkeypatch.setattr(
        "app.ingest.list_player_grades",
        lambda spid: list(stored) if spid == SPID else [],
    )
    monkeypatch.setattr("app.ingest.get_card", lambda spid: card if spid == SPID else None)

    seen: list[PlayerRow] = []

    def fake_merge(rows, strong, fetch, *, fetch_price, fetch_info):
        assert len(rows) == 1
        assert rows[0].strong == strong
        assert fetch_price is not None
        assert fetch_info is not None
        seen.append(rows[0])
        meta = dict(rows[0].card_meta or {})
        meta["detail"] = {"profile": {"ovr": "90"}}
        return [replace(rows[0], card_meta=meta)], ()

    saved: list[PlayerRow] = []
    monkeypatch.setattr("app.ingest.merge_stored_details", fake_merge)
    monkeypatch.setattr("app.ingest.upsert_players", lambda rows: saved.extend(rows) or (1, 0))

    client = TestClient(app)
    first = client.post(f"/datacenter/players/{SPID}/collect?strong=1")
    assert first.status_code == 200
    assert first.json() == {"spid": SPID, "strong": 1, "ok": True}
    assert [row.strong for row in seen] == [1]
    assert seen[0].price == stale.price
    assert [row.strong for row in saved] == [1]
    assert saved[0].card_meta["detail"]["profile"]["ovr"] == "90"

    second = client.post(f"/datacenter/players/{SPID}/collect?strong=2")
    assert second.status_code == 200
    assert second.json() == {"spid": SPID, "strong": 2, "ok": True}
    assert [row.strong for row in seen] == [1]
    assert [row.strong for row in saved] == [1]

    third = client.post(f"/datacenter/players/{SPID}/collect?strong=3")
    assert third.status_code == 200
    assert third.json() == {"spid": SPID, "strong": 3, "ok": True}
    assert [row.strong for row in seen] == [1, 3]
    assert seen[1].price is None
    assert seen[1].name == card.name
    assert seen[1].card_meta == {"season_img": SEASON_IMG}
    assert [row.strong for row in saved] == [1, 3]
    assert saved[1].card_meta["season_img"] == SEASON_IMG
    assert saved[1].card_meta["detail"]["profile"]["ovr"] == "90"


def test_collect_post_returns_failure_without_saving(monkeypatch):
    monkeypatch.setattr("app.ingest.list_player_grades", lambda spid: [_row(1, {})])
    monkeypatch.setattr("app.ingest.get_card", lambda spid: _card())

    def fake_merge(rows, strong, fetch, *, fetch_price, fetch_info):
        return [rows[0]], (rows[0].spid,)

    saved: list[PlayerRow] = []
    monkeypatch.setattr("app.ingest.merge_stored_details", fake_merge)
    monkeypatch.setattr("app.ingest.upsert_players", lambda rows: saved.extend(rows) or (0, 1))

    response = TestClient(app).post(f"/datacenter/players/{SPID}/collect?strong=1")

    assert response.status_code == 200
    assert response.json() == {"spid": SPID, "strong": 1, "ok": False}
    assert saved == []


def test_collect_post_unknown_spid_404_and_database_error_503(monkeypatch):
    # test_collect_post_unknown_spid_is_404
    monkeypatch.setattr("app.ingest.list_player_grades", lambda spid: [])
    monkeypatch.setattr("app.ingest.get_card", lambda spid: None)

    response = TestClient(app).post(f"/datacenter/players/{SPID}/collect?strong=1")

    assert response.status_code == 404
    # test_collect_post_database_error_is_503
    def down(spid):
        raise SQLAlchemyError("down")

    monkeypatch.setattr("app.ingest.list_player_grades", down)

    response = TestClient(app).post(f"/datacenter/players/{SPID}/collect?strong=1")

    assert response.status_code == 503


def test_collect_get_does_not_save(monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError("GET must not collect")

    monkeypatch.setattr("app.ingest.collect_player_grade", fail)
    monkeypatch.setattr("app.datacenter.routes.collect_player_grade", fail)

    response = TestClient(app).get(f"/datacenter/players/{SPID}/collect?strong=1")

    assert response.status_code == 405
