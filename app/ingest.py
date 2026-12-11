import logging
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone

from app import player_store
from app.crawler import (
    CrawlError,
    PlayerCard,
    _season_from_src,
    fetch_player_ability,
    fetch_player_info,
    fetch_player_list,
    fetch_player_price,
    parse_player_ability,
    parse_player_info,
    parse_player_list,
    parse_player_price,
)
from app.db import (
    CardRow,
    PlayerRow,
    detail_needs_collect,
    get_card,
    list_cards_missing_detail,
    list_player_grades,
    list_player_grades_for_spids,
    list_players,
    upsert_players,
)

logger = logging.getLogger(__name__)

GRADE_MIN = 1
GRADE_MAX = 13
DETAIL_MAX_AGE = timedelta(hours=6)
_REFRESH_WORKERS = 4
_LOOKUP_CHUNK = 5000


@dataclass(frozen=True)
class IngestResult:
    fetched: int
    inserted: int
    updated: int
    ability_failed: tuple[int, ...] = ()


class UnknownPlayerError(Exception):
    """spid가 players와 cards 어디에도 없다."""


def ingest(name: str, strong: int | None = None) -> IngestResult:
    html = fetch_player_list(name, 1 if strong is None else strong)
    cards = parse_player_list(html, strong)
    if "area_playerunit_" in html and not cards:
        raise CrawlError("선수 목록 HTML을 파싱하지 못했습니다.")
    # strong이 없으면 목록은 1~13강이고, 상세는 1강 카드에만 붙인다.
    cards, ability_failed = attach_ability(
        cards,
        strong,
        fetch_player_ability,
        fetch_price=fetch_player_price,
        fetch_info=fetch_player_info,
    )
    crawled_at = datetime.now(timezone.utc)
    inserted, updated = _store_players(
        [
            PlayerRow(
                spid=card.spid,
                name=card.name,
                season=card.season,
                strong=card.strong,
                price=card.price,
                photo_url=card.photo_url,
                card_meta=card.card_meta,
                crawled_at=crawled_at,
            )
            for card in cards
        ]
    )
    return IngestResult(
        fetched=len(cards),
        inserted=inserted,
        updated=updated,
        ability_failed=ability_failed,
    )


def _store_players(rows: list[PlayerRow]) -> tuple[int, int]:
    """사진 주소와 가격을 채워 DB에 넣고, 같은 내용을 선수별 JSON에도 쓴다."""
    completed = [player_store.complete_row(row) for row in rows]
    result = upsert_players(completed)
    try:
        player_store.save_rows(completed)
    except OSError:
        logger.warning("선수 상세 JSON을 쓰지 못했습니다.", exc_info=True)
    return result


def attach_ability(
    cards: list[PlayerCard],
    strong: int | None,
    fetch,
    *,
    fetch_price=None,
    fetch_info=None,
) -> tuple[list[PlayerCard], tuple[int, ...]]:
    """요청 강화의 카드에만 상세를 합친다. 세 소스가 모두 실패하면 detail 없이 남긴다."""
    target_strong = 1 if strong is None else strong
    sources = [
        ("PlayerAbility", fetch, parse_player_ability),
        ("PlayerPriceGraph", fetch_player_price if fetch_price is None else fetch_price, parse_player_price),
        ("PlayerInfo", fetch_player_info if fetch_info is None else fetch_info, parse_player_info),
    ]
    parsed: dict[int, dict | None] = {}
    failed: list[int] = []
    updated: list[PlayerCard] = []
    for card in cards:
        if card.strong != target_strong:
            updated.append(card)
            continue
        if card.spid not in parsed:
            parsed[card.spid] = _load_player_detail(card.spid, target_strong, sources, failed)
        detail = parsed[card.spid]
        if detail is None:
            updated.append(card)
            continue
        meta = dict(card.card_meta or {})
        meta["detail"] = detail
        updated.append(replace(card, card_meta=meta))
    return updated, tuple(failed)


def _load_player_detail(spid: int, strong: int, sources, failed: list[int]) -> dict | None:
    parts: dict[str, dict] = {}
    errors: list[str] = []
    for source_name, fetcher, parser in sources:
        try:
            parts[source_name] = parser(fetcher(spid, strong))
        except CrawlError as exc:
            logger.warning(
                "상세 적재 실패 source=%s spid=%s strong=%s",
                source_name,
                spid,
                strong,
                exc_info=exc,
            )
            errors.append(source_name)
    if len(errors) == len(sources):
        failed.append(spid)
        return None
    detail = _merge_detail(parts)
    detail["fetched_at"] = datetime.now(timezone.utc).isoformat()
    return detail


def _merge_detail(parts: dict[str, dict]) -> dict:
    detail: dict = {}
    ability = parts.get("PlayerAbility")
    if isinstance(ability, dict):
        detail.update(ability)
    if "PlayerPriceGraph" in parts:
        detail["price"] = parts["PlayerPriceGraph"]
    info = parts.get("PlayerInfo")
    if isinstance(info, dict):
        career = info.get("career")
        if career is None:
            career = info.get("club_career") or []
        detail["career"] = career
        detail["club_career"] = career
        detail["live"] = info.get("live")
        detail["ranker"] = info.get("ranker")
    return detail


def merge_stored_details(
    rows: list[PlayerRow],
    strong: int,
    fetch,
    *,
    fetch_price,
    fetch_info,
) -> tuple[list[PlayerRow], tuple[int, ...]]:
    """저장된 행에 상세를 합친다. 목록 HTML은 다시 받지 않는다."""
    cards = [
        PlayerCard(
            spid=row.spid,
            name=row.name,
            season=row.season,
            strong=row.strong,
            price=row.price,
            photo_url=row.photo_url,
            card_meta=row.card_meta,
        )
        for row in rows
    ]
    updated, failed = attach_ability(
        cards,
        strong,
        fetch,
        fetch_price=fetch_price,
        fetch_info=fetch_info,
    )
    stored = {(row.spid, row.strong): row for row in rows}
    merged = []
    for card in updated:
        source = stored[(card.spid, card.strong)]
        merged.append(replace(source, card_meta=card.card_meta))
    return merged, failed


def plan_grade_refresh(rows: list[PlayerRow], now: datetime) -> list[PlayerRow]:
    """1강부터 13강 중 상세가 오래됐거나 없는 행을 모은다. 없는 강은 기존 카드로 만든다."""
    seeded = [row for row in rows if GRADE_MIN <= row.strong <= GRADE_MAX]
    if not seeded:
        return []
    by_strong = {row.strong: row for row in seeded}
    template = seeded[0]
    bp = _bp_map(seeded)
    pending: list[PlayerRow] = []
    for strong in range(GRADE_MIN, GRADE_MAX + 1):
        row = by_strong.get(strong)
        if row is None:
            pending.append(_blank_grade(template, strong, bp.get(strong)))
            continue
        if _detail_is_fresh(row.card_meta, now):
            continue
        pending.append(row)
    return pending


def refresh_player_grades(spid: int) -> int:
    """상세 조회 시 그 선수의 1강부터 13강 상세를 받아 저장한다. 최근 수집분은 건너뛴다."""
    rows = list_player_grades(spid)
    now = datetime.now(timezone.utc)
    pending = plan_grade_refresh(rows, now)
    if not pending:
        return 0
    refreshed: list[PlayerRow] = []
    with ThreadPoolExecutor(max_workers=_REFRESH_WORKERS) as pool:
        for result in pool.map(_refresh_stored_grade, pending):
            if result is not None:
                refreshed.append(result)
    if refreshed:
        _store_players(refreshed)
    logger.info("선수 상세 갱신 spid=%s grades=%s", spid, len(refreshed))
    return len(refreshed)


def _refresh_stored_grade(row: PlayerRow) -> PlayerRow | None:
    updated, _failed = merge_stored_details(
        [row],
        row.strong,
        fetch_player_ability,
        fetch_price=fetch_player_price,
        fetch_info=fetch_player_info,
    )
    if not updated:
        return None
    result = updated[0]
    detail = (result.card_meta or {}).get("detail")
    if not isinstance(detail, dict):
        return result
    return replace(result, crawled_at=datetime.now(timezone.utc))


def _detail_is_fresh(meta: dict | None, now: datetime) -> bool:
    detail = (meta or {}).get("detail") or {}
    price = detail.get("price") or {}
    if not price.get("points") or not detail.get("position_ovr"):
        return False
    raw = detail.get("fetched_at")
    if not isinstance(raw, str):
        return False
    try:
        seen = datetime.fromisoformat(raw)
    except ValueError:
        return False
    if seen.tzinfo is None:
        seen = seen.replace(tzinfo=timezone.utc)
    return now - seen < DETAIL_MAX_AGE


def strongs_needing_detail(rows: list[PlayerRow], now: datetime | None = None) -> list[int]:
    """1강부터 13강 중 행이 없거나 상세를 다시 받아야 하는 강화를 모은다."""
    moment = now if now is not None else datetime.now(timezone.utc)
    by_strong = {row.strong: row for row in rows if GRADE_MIN <= row.strong <= GRADE_MAX}
    return [
        strong
        for strong in range(GRADE_MIN, GRADE_MAX + 1)
        if strong not in by_strong or _grade_needs_detail(by_strong[strong].card_meta, moment)
    ]


def _grade_needs_detail(meta: dict | None, now: datetime) -> bool:
    if detail_needs_collect(meta):
        return True
    return not _detail_is_fresh(meta, now)


def _bp_map(rows: list[PlayerRow]) -> dict[int, int]:
    found: dict[int, int] = {}
    for row in rows:
        raw = (row.card_meta or {}).get("bp_by_strong") or {}
        if not isinstance(raw, dict):
            continue
        for key, value in raw.items():
            if str(key).isdigit() and isinstance(value, int):
                found.setdefault(int(key), value)
    return found


def _blank_grade(template: PlayerRow, strong: int, price: int | None) -> PlayerRow:
    meta = dict(template.card_meta or {})
    meta.pop("detail", None)
    return replace(
        template,
        strong=strong,
        price=price,
        card_meta=meta,
    )


def backfill_details(strong: int) -> IngestResult:
    rows, _total = list_players("", strong)
    updated, failed = merge_stored_details(
        rows,
        strong,
        fetch_player_ability,
        fetch_price=fetch_player_price,
        fetch_info=fetch_player_info,
    )
    inserted, updated_count = _store_players(updated)
    return IngestResult(
        fetched=len(updated),
        inserted=inserted,
        updated=updated_count,
        ability_failed=failed,
    )


def collect_card_details(
    strong: int,
    *,
    limit: int | None = None,
    workers: int = 4,
) -> IngestResult:
    """빠진 카드의 상세를 요청 강화에만 받아 한 장씩 저장한다."""
    if workers < 1:
        raise ValueError("워커는 1 이상이어야 합니다.")
    missing = list_cards_missing_detail(strong)
    if limit is not None:
        missing = missing[:limit]
    if not missing:
        return IngestResult(fetched=0, inserted=0, updated=0)
    existing = _existing_at_strong(missing, strong)
    total = len(missing)
    done = 0
    print_lock = threading.Lock()
    save_lock = threading.Lock()

    def report(card: CardRow, ok: bool) -> None:
        nonlocal done
        with print_lock:
            done += 1
            status = "수집" if ok else "실패"
            print(f"{done}/{total} spid={card.spid} {card.name} {status}", flush=True)

    def collect_one(card: CardRow) -> tuple[int, int, int | None]:
        try:
            row = _detail_for_card(card, strong, existing.get(card.spid))
        except Exception:
            logger.warning(
                "카드 상세 수집 실패 spid=%s name=%s",
                card.spid,
                card.name,
                exc_info=True,
            )
            report(card, False)
            return 0, 0, card.spid
        if row is None:
            report(card, False)
            return 0, 0, card.spid
        try:
            with save_lock:
                inserted, updated = _store_players([row])
        except Exception:
            logger.warning(
                "카드 상세 저장 실패 spid=%s name=%s",
                card.spid,
                card.name,
                exc_info=True,
            )
            report(card, False)
            return 0, 0, card.spid
        report(card, True)
        return inserted, updated, None

    inserted = 0
    updated = 0
    failed: list[int] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(collect_one, card) for card in missing]
        for future in as_completed(futures):
            added, changed, failed_spid = future.result()
            inserted += added
            updated += changed
            if failed_spid is not None:
                failed.append(failed_spid)
    return IngestResult(
        fetched=total,
        inserted=inserted,
        updated=updated,
        ability_failed=tuple(sorted(failed)),
    )


def _existing_at_strong(cards: list[CardRow], strong: int) -> dict[int, PlayerRow]:
    found: dict[int, PlayerRow] = {}
    spids = [card.spid for card in cards]
    for offset in range(0, len(spids), _LOOKUP_CHUNK):
        rows = list_player_grades_for_spids(spids[offset : offset + _LOOKUP_CHUNK])
        for row in rows:
            if row.strong == strong:
                found[row.spid] = row
    return found


def _detail_for_card(card: CardRow, strong: int, existing: PlayerRow | None) -> PlayerRow | None:
    base = existing if existing is not None else _player_from_card(card, strong)
    updated, failed = merge_stored_details(
        [base],
        strong,
        fetch_player_ability,
        fetch_price=fetch_player_price,
        fetch_info=fetch_player_info,
    )
    if not updated or card.spid in failed:
        return None
    result = updated[0]
    detail = (result.card_meta or {}).get("detail")
    if not isinstance(detail, dict) or not detail:
        return None
    return result


def _player_from_card(card: CardRow, strong: int) -> PlayerRow:
    season = _season_from_src(card.season_img) if card.season_img else None
    meta = {"season_img": card.season_img} if card.season_img else None
    return PlayerRow(
        spid=card.spid,
        name=card.name,
        season=season or card.class_name,
        strong=strong,
        price=None,
        photo_url=None,
        card_meta=meta,
        crawled_at=datetime.now(timezone.utc),
    )


def collect_player_grade(spid: int, strong: int) -> bool:
    """한 강화의 상세만 저장한다. 이미 새로우면 네트워크를 타지 않는다."""
    rows = list_player_grades(spid)
    existing = next((row for row in rows if row.strong == strong), None)
    now = datetime.now(timezone.utc)
    if existing is not None and not _grade_needs_detail(existing.card_meta, now):
        return True
    card = get_card(spid)
    if existing is None:
        if card is None:
            if rows:
                logger.warning(
                    "선수 상세 수집 실패 spid=%s strong=%s reason=card-missing",
                    spid,
                    strong,
                )
                return False
            raise UnknownPlayerError(spid)
        current = None
        base = card
    else:
        current = existing
        base = card if card is not None else CardRow(
            spid=existing.spid,
            name=existing.name,
            season_id=0,
            class_name=existing.season,
        )
    saved = _detail_for_card(base, strong, current)
    if saved is None:
        logger.warning("선수 상세 수집 실패 spid=%s strong=%s", spid, strong)
        return False
    _store_players([replace(saved, crawled_at=datetime.now(timezone.utc))])
    return True
