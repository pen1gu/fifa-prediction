import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.crawler import (
    PlayerCard,
    fetch_player_ability,
    fetch_player_info,
    fetch_player_price,
)
from app.db import PlayerRow, list_all_players, upsert_players
from app.ingest import attach_ability


def main() -> int:
    rows = list_all_players()
    for row in rows:
        card = PlayerCard(
            spid=row.spid,
            name=row.name,
            season=row.season,
            strong=row.strong,
            price=row.price,
            photo_url=row.photo_url,
            card_meta=row.card_meta,
        )
        updated, failed = attach_ability(
            [card],
            row.strong,
            fetch_player_ability,
            fetch_price=fetch_player_price,
            fetch_info=fetch_player_info,
        )
        done = updated[0]
        upsert_players(
            [
                PlayerRow(
                    spid=done.spid,
                    name=done.name,
                    season=done.season,
                    strong=done.strong,
                    price=done.price,
                    photo_url=done.photo_url,
                    card_meta=done.card_meta,
                    crawled_at=row.crawled_at,
                )
            ]
        )
        status = "실패" if failed else "갱신"
        print(f"{done.spid} {done.strong}강 {done.name} {status}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
