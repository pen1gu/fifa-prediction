"""DB에만 있는 선수 상세를 data/seed/player_details 의 선수별 JSON으로 내보낸다.

data/seed/players.json 에 없거나 내용이 다른 DB 행만 쓴다. players.json 은 건드리지 않는다.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main() -> int:
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from app import db, player_store
    from app.seed import SEED_DIRECTORY

    db.database_url()
    engine = db._current_engine()
    db._ensure_schema(engine)
    seeded = {
        (item["spid"], item["strong"]): item
        for item in json.loads((SEED_DIRECTORY / "players.json").read_text(encoding="utf-8"))
    }
    with Session(engine) as session:
        stored = [db._player_to_row(row) for row in session.scalars(select(db.Player)).all()]
    gap = [row for row in stored if _differs(row, seeded.get((row.spid, row.strong)))]
    spids = player_store.save_rows([player_store.complete_row(row) for row in gap])
    print(f"DB {len(stored)}행 중 내보낸 행 {len(gap)}건, 선수 {spids}명 -> {player_store.DIRECTORY}")
    engine.dispose()
    return 0


def _differs(row, seeded) -> bool:
    if seeded is None:
        return True
    if row.card_meta != seeded.get("card_meta") or row.photo_url != seeded.get("photo_url"):
        return True
    seeded_price = seeded.get("price")
    return (None if row.price is None else int(row.price)) != (None if seeded_price is None else int(float(seeded_price)))


if __name__ == "__main__":
    raise SystemExit(main())
