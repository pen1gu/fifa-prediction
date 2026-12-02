from dataclasses import replace
from datetime import datetime, timezone

from app.db import CardRow, PlayerRow, detail_needs_collect
from app.ingest import collect_card_details


def test_detail_needs_collect_when_detail_empty_or_profile_and_price_missing():
    assert detail_needs_collect(None) is True
    assert detail_needs_collect({}) is True
    assert detail_needs_collect({"detail": None}) is True
    assert detail_needs_collect({"detail": []}) is True
    assert detail_needs_collect({"detail": {}}) is True
    assert detail_needs_collect({"detail": {"career": []}}) is True
    assert detail_needs_collect({"detail": {"price": {}}}) is True
    assert detail_needs_collect({"detail": {"price": {"points": []}}}) is True
    assert detail_needs_collect({"detail": {"profile": "RW"}}) is True
    assert detail_needs_collect({"detail": {"price": {"points": [{"value": 1}]}}}) is False
    assert detail_needs_collect({"detail": {"profile": {"ovr": "90"}}}) is False
    assert detail_needs_collect({"detail": {"profile": {}, "price": {"points": []}}}) is False


def test_collect_card_details_seeds_requested_strong_and_keeps_season_img(monkeypatch, capsys):
    season_img = "https://ssl.nexon.com/s2/game/fc/online/obt/externalAssets/new/season/TK.png"
    first = CardRow(spid=20, name="손흥민", season_id=864, class_name="23TOTY", season_img=season_img)
    second = CardRow(spid=30, name="김민재", season_id=864, class_name="23TOTY", season_img=season_img)
    seen: list[PlayerRow] = []

    monkeypatch.setattr("app.ingest.list_cards_missing_detail", lambda strong: [first, second])
    monkeypatch.setattr("app.ingest.list_player_grades_for_spids", lambda spids: [])

    def fake_merge(rows, strong, fetch, *, fetch_price, fetch_info):
        source = rows[0]
        seen.append(source)
        meta = dict(source.card_meta or {})
        meta["detail"] = {"profile": {"ovr": "112"}}
        return [replace(source, card_meta=meta)], ()

    saved: list[PlayerRow] = []
    monkeypatch.setattr("app.ingest.merge_stored_details", fake_merge)
    monkeypatch.setattr("app.ingest.upsert_players", lambda rows: saved.extend(rows) or (1, 0))

    result = collect_card_details(4, limit=1, workers=1)

    assert result.fetched == 1
    assert result.inserted == 1
    assert result.updated == 0
    assert result.ability_failed == ()
    assert seen[0].spid == 20
    assert seen[0].strong == 4
    assert seen[0].name == "손흥민"
    assert seen[0].season == "TK"
    assert seen[0].price is None
    assert seen[0].photo_url is None
    assert seen[0].card_meta == {"season_img": season_img}
    assert saved[0].strong == 4
    assert saved[0].card_meta["season_img"] == season_img
    assert saved[0].card_meta["detail"]["profile"]["ovr"] == "112"
    assert capsys.readouterr().out.strip() == "1/1 spid=20 손흥민 수집"


def test_collect_card_details_keeps_existing_row_and_skips_failed_save(monkeypatch, capsys):
    season_img = "https://cdn.example/season/ICON.png"
    cards = [
        CardRow(spid=1, name="하나", season_id=1, class_name="A", season_img=season_img),
        CardRow(spid=2, name="둘", season_id=1, class_name="B", season_img=None),
        CardRow(spid=3, name="셋", season_id=1, class_name="C", season_img=season_img),
    ]
    existing = PlayerRow(
        spid=3,
        name="셋",
        season="ICON",
        strong=6,
        price=320000,
        photo_url="https://cdn.example/p.png",
        card_meta={"salary": "32", "foot": "R5"},
        crawled_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )
    monkeypatch.setattr("app.ingest.list_cards_missing_detail", lambda strong: cards)
    monkeypatch.setattr(
        "app.ingest.list_player_grades_for_spids",
        lambda spids: [existing] if existing.spid in spids else [],
    )

    def fake_merge(rows, strong, fetch, *, fetch_price, fetch_info):
        source = rows[0]
        if source.spid == 1:
            raise RuntimeError("ability down")
        if source.spid == 2:
            assert source.strong == 6
            assert source.season == "B"
            assert source.price is None
            assert source.card_meta is None
            return [source], (source.spid,)
        assert source.price == 320000
        assert source.photo_url == "https://cdn.example/p.png"
        assert source.card_meta["salary"] == "32"
        meta = dict(source.card_meta or {})
        meta["detail"] = {"price": {"points": [{"label": "11/1", "value": 10}]}}
        return [replace(source, card_meta=meta)], ()

    saved: list[PlayerRow] = []
    monkeypatch.setattr("app.ingest.merge_stored_details", fake_merge)
    monkeypatch.setattr("app.ingest.upsert_players", lambda rows: saved.extend(rows) or (0, 1))

    result = collect_card_details(6, workers=1)

    assert result.fetched == 3
    assert result.inserted == 0
    assert result.updated == 1
    assert result.ability_failed == (1, 2)
    assert [row.spid for row in saved] == [3]
    assert saved[0].strong == 6
    assert saved[0].price == 320000
    assert saved[0].photo_url == "https://cdn.example/p.png"
    assert saved[0].card_meta["salary"] == "32"
    assert saved[0].card_meta["foot"] == "R5"
    assert saved[0].card_meta["detail"]["price"]["points"]
    out = capsys.readouterr().out
    assert "1/3 spid=1 하나 실패" in out
    assert "2/3 spid=2 둘 실패" in out
    assert "3/3 spid=3 셋 수집" in out
