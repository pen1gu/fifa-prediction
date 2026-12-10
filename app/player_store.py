"""수집한 선수 상세를 data/seed/player_details/{spid}.json 에 쌓고, 앱이 시작할 때 DB로 다시 넣는다."""

import json
import logging
import os
import threading
from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from app.crawler import parse_bp_text, player_action_photo_url
from app.db import PlayerRow, upsert_players
from app.seed import SEED_DIRECTORY

logger = logging.getLogger(__name__)

DIRECTORY = SEED_DIRECTORY / "player_details"
_UPSERT_CHUNK = 500
_lock = threading.Lock()


def complete_row(row: PlayerRow) -> PlayerRow:
    """상세 수집으로 만든 행에 비어 있는 얼굴 사진 주소와 가격을 채운다. 이미 있는 값은 그대로 둔다."""
    photo_url = row.photo_url or player_action_photo_url(row.spid)
    price = row.price if row.price is not None else _detail_price(row.card_meta)
    return replace(row, photo_url=photo_url, price=price)


def _detail_price(meta: dict | None) -> int | None:
    detail = meta.get("detail") if isinstance(meta, dict) else None
    price = detail.get("price") if isinstance(detail, dict) else None
    if not isinstance(price, dict):
        return None
    current = parse_bp_text(price.get("current_text"))
    if current is not None:
        return current
    points = price.get("points")
    if isinstance(points, list) and points and isinstance(points[-1], dict):
        value = points[-1].get("value")
        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            return value
    return None


def save_rows(rows: list[PlayerRow]) -> int:
    """선수별 JSON에 강화 단계 행을 합쳐 쓴다. 같은 강화는 새 값으로 바꾼다."""
    by_spid: dict[int, list[PlayerRow]] = {}
    for row in rows:
        by_spid.setdefault(row.spid, []).append(row)
    if not by_spid:
        return 0
    with _lock:
        DIRECTORY.mkdir(parents=True, exist_ok=True)
        for spid, items in by_spid.items():
            path = DIRECTORY / f"{spid}.json"
            stored = {item["strong"]: item for item in _read_file(path)}
            for row in items:
                stored[row.strong] = _row_to_json(row)
            payload = [stored[strong] for strong in sorted(stored)]
            temp = path.with_suffix(".json.tmp")
            temp.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            os.replace(temp, path)
    return len(by_spid)


def read_rows(directory: Path | None = None) -> list[PlayerRow]:
    folder = Path(directory) if directory is not None else DIRECTORY
    if not folder.is_dir():
        return []
    rows: list[PlayerRow] = []
    for path in sorted(folder.glob("*.json")):
        for item in _read_file(path):
            try:
                rows.append(_json_to_row(item))
            except (KeyError, TypeError, ValueError, ArithmeticError):
                logger.warning("선수 상세 JSON 행을 건너뜁니다: %s", path.name, exc_info=True)
    return rows


def load_into_db(directory: Path | None = None) -> int:
    """JSON을 원본으로 보고 DB에 다시 넣는다."""
    rows = read_rows(directory)
    for start in range(0, len(rows), _UPSERT_CHUNK):
        upsert_players(rows[start : start + _UPSERT_CHUNK])
    return len(rows)


def _read_file(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        logger.warning("선수 상세 JSON을 읽지 못했습니다: %s", path.name, exc_info=True)
        return []
    return [item for item in payload if isinstance(item, dict)] if isinstance(payload, list) else []


def _row_to_json(row: PlayerRow) -> dict:
    return {
        "spid": row.spid,
        "name": row.name,
        "season": row.season,
        "strong": row.strong,
        # players.json 과 같게 가격은 문자열로 둔다.
        "price": None if row.price is None else str(row.price),
        "photo_url": row.photo_url,
        "card_meta": row.card_meta,
        "crawled_at": row.crawled_at.isoformat(),
    }


def _json_to_row(item: dict) -> PlayerRow:
    crawled_at = datetime.fromisoformat(item["crawled_at"])
    if crawled_at.tzinfo is None:
        crawled_at = crawled_at.replace(tzinfo=timezone.utc)
    price = item.get("price")
    return PlayerRow(
        spid=int(item["spid"]),
        name=item["name"],
        season=item.get("season"),
        strong=int(item["strong"]),
        price=None if price is None else int(Decimal(str(price))),
        photo_url=item.get("photo_url"),
        card_meta=item.get("card_meta"),
        crawled_at=crawled_at,
    )
