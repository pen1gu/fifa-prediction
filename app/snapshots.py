import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from app.crawler import (
    DAILY_KINDS,
    CrawlError,
    TalkEvent,
    fetch_daily_page,
    fetch_match_record,
    fetch_notice_article,
    fetch_notice_list,
    fetch_player_card_images,
    fetch_player_price,
    fetch_season_meta,
    fetch_spid_meta,
    fetch_talk_page,
    parse_ability_image_urls,
    parse_daily_html,
    parse_match_record,
    parse_notice_article,
    parse_notice_list,
    parse_player_price,
    parse_season_meta,
    parse_spid_meta,
    parse_talk_page,
)
from app.db import (
    CardRow,
    NoticeRow,
    SeasonRow,
    TalkEventRow,
    TalkQuoteRow,
    get_card,
    get_notice_schedule,
    get_talk_schedule,
    list_due_price_watches,
    list_notices,
    list_price_watches,
    save_notice_interpretation,
    save_notice_schedule,
    save_price_watch_run,
    save_registered_price_watch,
    save_talk_schedule,
    upsert_cards,
    upsert_daily_snapshot,
    upsert_notices,
    upsert_seasons,
    upsert_talk_events,
    upsert_talk_quotes,
)
from app.gemini_client import GeminiError, interpret_notice
from app.price_signal import PriceSignalError

KST = ZoneInfo("Asia/Seoul")
NOTICE_SLOT_HOURS = (0, 6, 12, 18)
TALK_SLOT_HOUR = 18
PRICE_WATCH_INTERVAL = timedelta(hours=6)


class SnapshotError(Exception):
    pass


@dataclass(frozen=True)
class NoticeLoadResult:
    skipped: bool
    fetched: int
    next_run_at: datetime | None


@dataclass(frozen=True)
class TalkLoadResult:
    skipped: bool
    fetched: int
    next_run_at: datetime | None


@dataclass(frozen=True)
class DailyLoadResult:
    saved: tuple[str, ...]
    failed: tuple[str, ...]


@dataclass(frozen=True)
class RegisteredWatch:
    spid: int
    strong: int
    points: int
    next_run_at: datetime


@dataclass(frozen=True)
class PriceWatchRunResult:
    due: int
    saved: int
    failed: tuple[str, ...]


def next_notice_slot(now: datetime) -> datetime:
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    current = now.astimezone(KST)
    for hour in NOTICE_SLOT_HOURS:
        slot = current.replace(hour=hour, minute=0, second=0, microsecond=0)
        if slot > current:
            return slot
    tomorrow = current + timedelta(days=1)
    return tomorrow.replace(hour=0, minute=0, second=0, microsecond=0)


def notice_should_fetch(next_run_at: datetime | None, now: datetime) -> bool:
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    if next_run_at is None:
        return True
    if next_run_at.tzinfo is None:
        raise ValueError("next_run_at must be timezone-aware")
    return now >= next_run_at


def next_talk_slot(now: datetime) -> datetime:
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    current = now.astimezone(KST)
    slot = current.replace(hour=TALK_SLOT_HOUR, minute=0, second=0, microsecond=0)
    if slot > current:
        return slot
    tomorrow = current + timedelta(days=1)
    return tomorrow.replace(hour=TALK_SLOT_HOUR, minute=0, second=0, microsecond=0)


def talk_should_fetch(next_run_at: datetime | None, now: datetime) -> bool:
    return notice_should_fetch(next_run_at, now)


def format_kst(moment: datetime | None) -> str:
    if moment is None:
        return "-"
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(KST).strftime("%Y-%m-%d %H:%M")


def public_error(exc: Exception) -> str:
    if isinstance(exc, (CrawlError, SnapshotError, PriceSignalError)):
        return str(exc)
    return "작업에 실패했습니다."


def load_card_meta() -> tuple[int, int]:
    seasons = parse_season_meta(fetch_season_meta())
    cards = parse_spid_meta(fetch_spid_meta())
    season_count = upsert_seasons(
        [SeasonRow(row.season_id, row.class_name, row.season_img) for row in seasons]
    )
    card_count = upsert_cards(
        [CardRow(spid=row.spid, name=row.name, season_id=row.season_id) for row in cards]
    )
    return season_count, card_count


def load_notices(now: datetime | None = None, force: bool = False) -> NoticeLoadResult:
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        raise SnapshotError("시각에 시간대가 없습니다.")
    schedule = get_notice_schedule()
    next_run_at = schedule.next_run_at if schedule is not None else None
    if not force and not notice_should_fetch(next_run_at, current):
        return NoticeLoadResult(skipped=True, fetched=0, next_run_at=next_run_at)
    links = parse_notice_list(fetch_notice_list())
    crawled_at = datetime.now(timezone.utc)
    notices: list[NoticeRow] = []
    for link in links:
        article = parse_notice_article(fetch_notice_article(link["source_url"]))
        title = article["title"]
        body = article["body"]
        posted_at = article["posted_at"]
        images = article["images"]
        if not isinstance(title, str) or not isinstance(body, str) or not isinstance(posted_at, datetime):
            raise CrawlError("공지 본문을 읽지 못했습니다.")
        if not isinstance(images, list) or any(not isinstance(url, str) for url in images):
            raise CrawlError("공지 사진을 읽지 못했습니다.")
        image_urls = tuple(images)
        notices.append(
            NoticeRow(
                source_url=link["source_url"],
                title=title,
                posted_at=posted_at,
                body=body,
                images=image_urls,
                crawled_at=crawled_at,
                interpretation=_notice_interpretation(title, posted_at, body, image_urls),
            )
        )
    upsert_notices(notices)
    upcoming = next_notice_slot(crawled_at)
    save_notice_schedule(upcoming, crawled_at)
    return NoticeLoadResult(skipped=False, fetched=len(notices), next_run_at=upcoming)


def interpret_stored_notices() -> int:
    saved = 0
    for row in list_notices():
        if _save_stored_interpretation(row):
            saved += 1
    return saved


def load_talk(now: datetime | None = None, force: bool = False) -> TalkLoadResult:
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        raise SnapshotError("시각에 시간대가 없습니다.")
    schedule = get_talk_schedule()
    next_run_at = schedule.next_run_at if schedule is not None else None
    if not force and not talk_should_fetch(next_run_at, current):
        return TalkLoadResult(skipped=True, fetched=0, next_run_at=next_run_at)
    crawled_at = datetime.now(timezone.utc)
    parsed = parse_talk_page(fetch_talk_page(), crawled_at.astimezone(KST).date())
    events, quotes = _talk_rows(parsed, crawled_at)
    upsert_talk_events(events)
    upsert_talk_quotes(quotes)
    upcoming = next_talk_slot(crawled_at)
    save_talk_schedule(upcoming, crawled_at)
    return TalkLoadResult(skipped=False, fetched=len(events), next_run_at=upcoming)


def load_daily() -> DailyLoadResult:
    saved: list[str] = []
    failed: list[str] = []
    crawled_at = datetime.now(timezone.utc)
    for kind in DAILY_KINDS:
        try:
            page = parse_daily_html(kind, fetch_daily_page(kind))
            sections = list(page["sections"])
            if kind == "dailyrecord":
                sections = [_match_section(page["match_query"]), *sections]
            if any(not section.get("rows") for section in sections):
                raise CrawlError("데일리 표가 비어 있습니다.")
            upsert_daily_snapshot(kind, page["snapshot_date"], {"sections": sections}, crawled_at)
            saved.append(kind)
        except CrawlError as exc:
            failed.append(f"{kind}: {exc}")
        except Exception:
            failed.append(f"{kind}: 저장에 실패했습니다.")
    return DailyLoadResult(saved=tuple(saved), failed=tuple(failed))


def register_price_watch(spid: int, strong: int) -> RegisteredWatch:
    if get_card(spid) is None:
        raise SnapshotError("cards에 없는 spid입니다. poetry run python scripts/load_card_meta.py")
    parsed = parse_player_price(fetch_player_price(spid, strong))
    points = _point_pairs(parsed)
    image_urls = _watch_image_urls(spid, strong)
    now = datetime.now(timezone.utc)
    next_run_at = now + PRICE_WATCH_INTERVAL
    save_registered_price_watch(
        spid=spid,
        strong=strong,
        registered_at=now,
        next_run_at=next_run_at,
        last_run_at=now,
        last_current_text=_current_text(parsed),
        points=points,
        crawled_at=now,
        image_urls=image_urls,
    )
    return RegisteredWatch(spid=spid, strong=strong, points=len(points), next_run_at=next_run_at)


def run_due_price_watches(now: datetime | None = None, force: bool = False) -> PriceWatchRunResult:
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        raise SnapshotError("시각에 시간대가 없습니다.")
    due = list_price_watches() if force else list_due_price_watches(current)
    saved = 0
    failed: list[str] = []
    for watch in due:
        try:
            parsed = parse_player_price(fetch_player_price(watch.spid, watch.strong))
            points = _point_pairs(parsed)
            image_urls = _watch_image_urls(watch.spid, watch.strong)
            save_price_watch_run(
                spid=watch.spid,
                strong=watch.strong,
                next_run_at=current + PRICE_WATCH_INTERVAL,
                last_run_at=current,
                last_current_text=_current_text(parsed),
                points=points,
                crawled_at=current,
                image_urls=image_urls,
            )
            saved += 1
        except Exception as exc:
            failed.append(f"spid={watch.spid} strong={watch.strong} {public_error(exc)}")
    return PriceWatchRunResult(due=len(due), saved=saved, failed=tuple(failed))


def _notice_interpretation(
    title: str,
    posted_at: datetime,
    body: str,
    images: tuple[str, ...],
) -> dict | None:
    try:
        return interpret_notice(title=title, posted_at=posted_at, body=body, images=images)
    except GeminiError:
        # 해석에 실패해도 본문은 저장하고 해석만 비운다.
        return None


def _save_stored_interpretation(row: NoticeRow) -> bool:
    try:
        interpretation = interpret_notice(
            title=row.title,
            posted_at=row.posted_at,
            body=row.body,
            images=row.images,
        )
    except GeminiError:
        # 한 건이 실패해도 나머지 공지 해석은 계속한다.
        return False
    save_notice_interpretation(row.source_url, interpretation)
    return True


def _talk_rows(events: list[TalkEvent], crawled_at: datetime) -> tuple[list[TalkEventRow], list[TalkQuoteRow]]:
    event_rows = [
        TalkEventRow(
            event_key=event.event_key,
            kind=event.kind,
            event_on=event.event_on,
            title=event.title,
            detail=event.detail,
            expected=event.expected,
            source_name=event.source_name,
            source_url=event.source_url,
            index_from=event.index_from,
            index_to=event.index_to,
            index_pct=event.index_pct,
            crawled_at=crawled_at,
        )
        for event in events
    ]
    quote_rows = [
        TalkQuoteRow(
            event_key=event.event_key,
            video_id=quote.video_id,
            start_sec=quote.start_sec,
            direction=quote.direction,
            channel_name=quote.channel_name,
            channel_code=quote.channel_code,
            spoken_on=quote.spoken_on,
            subject=quote.subject,
            quote=quote.quote,
            video_title=quote.video_title,
            video_url=quote.video_url,
            crawled_at=crawled_at,
        )
        for event in events
        for quote in event.quotes
    ]
    return event_rows, quote_rows


def _match_section(query: object) -> dict[str, object]:
    if not isinstance(query, dict):
        raise CrawlError("경기 평균 조회 조건을 읽지 못했습니다.")
    payload = fetch_match_record(
        str(query["str_date"]),
        str(query["n1_type"]),
        str(query["start_rank"]),
        str(query["end_rank"]),
    )
    section = parse_match_record(payload)
    rows = section.get("rows")
    if not isinstance(rows, list) or not rows:
        raise CrawlError("경기 평균이 비어 있습니다.")
    return section


def _point_pairs(parsed: dict) -> list[tuple[str, int]]:
    points = parsed.get("points")
    if not isinstance(points, list) or not points:
        raise CrawlError("시세 그래프가 비어 있습니다.")
    found: dict[str, int] = {}
    for point in points:
        if not isinstance(point, dict):
            raise CrawlError("시세 그래프를 읽지 못했습니다.")
        label = point.get("label")
        value = point.get("value")
        if not isinstance(label, str) or not label:
            raise CrawlError("시세 그래프를 읽지 못했습니다.")
        if isinstance(value, bool) or not isinstance(value, int):
            raise CrawlError("시세 그래프 값을 읽지 못했습니다.")
        found[label] = value
    return list(found.items())


def _watch_image_urls(spid: int, strong: int) -> list[str]:
    try:
        return parse_ability_image_urls(fetch_player_card_images(spid, strong))
    except Exception as exc:
        print(f"spid={spid} strong={strong} {public_error(exc)}", file=sys.stderr)
        return []


def _current_text(parsed: dict) -> str | None:
    text = parsed.get("current_text")
    if isinstance(text, str) and text.strip():
        return text.strip()
    return None
