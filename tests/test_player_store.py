from datetime import datetime, timezone

from app import ingest, player_store
from app.crawler import parse_bp_text
from app.datacenter.present import player_view
from app.db import PlayerRow


def test_store_players_fills_photo_and_price_and_keeps_json_per_player(monkeypatch):
    saved: list[PlayerRow] = []
    monkeypatch.setattr("app.ingest.upsert_players", lambda rows: saved.extend(rows) or (len(rows), 0))
    when = datetime(2026, 12, 10, 7, 44, tzinfo=timezone.utc)

    def grade(strong: int, text: str) -> PlayerRow:
        meta = {"detail": {"profile": {"ovr": "118"}, "price": {"current_text": text, "points": []}}}
        return PlayerRow(835183277, "에덴 아자르", "25hr", strong, None, None, meta, when)

    ingest._store_players([grade(1, "1만 1,500")])
    ingest._store_players([grade(11, "16억 4,000만")])

    assert [(row.strong, row.price) for row in saved] == [(1, 11500), (11, 1640000000)]
    assert saved[0].photo_url.endswith("/playersAction/p835183277.png")
    assert parse_bp_text("3,450만") == 34500000
    assert parse_bp_text("-") is None
    restored = player_store.read_rows()
    assert [(row.spid, row.strong, row.price, row.photo_url) for row in restored] == [
        (835183277, 1, 11500, saved[0].photo_url),
        (835183277, 11, 1640000000, saved[1].photo_url),
    ]
    assert restored[0].card_meta["detail"]["profile"]["ovr"] == "118"
    assert restored[0].crawled_at == when


def test_player_view_derives_photo_with_face_fallback():
    row = {"spid": 835183277, "name": "에덴 아자르", "season": "25hr", "strong": 1, "price": None, "photo_url": None, "card_meta": {}}

    view = player_view(row, active_strong=1)

    assert view["photo_url"].endswith("/playersAction/p835183277.png")
    assert view["photo_fallback_url"].endswith("/players/p183277.png")
    kept = player_view({**row, "photo_url": "https://cdn.example/p.png"}, active_strong=1)
    assert kept["photo_url"] == "https://cdn.example/p.png"
