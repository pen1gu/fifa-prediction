import logging
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.exc import SQLAlchemyError

from app import player_store
from app.crawler import DAILY_KINDS, MAX_STRONG, is_remote_image_url
from app.datacenter.present import season_badge_url
from app.datacenter.routes import router as datacenter_router
from app.db import (
    get_notice_schedule,
    get_talk_schedule,
    latest_daily_snapshot,
    list_notices,
    list_players,
    list_price_watches,
    list_talk_events,
    list_talk_quotes,
    list_user_alerts,
    search_cards,
)
from app.seed import CRAWLED_TABLES, SEED_DIRECTORY, load_seed
from app.snapshots import format_kst

app = FastAPI(title="FC 온라인 시세")
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parent / "templates"))
static_dir = Path(__file__).resolve().parent / "static"
app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")
app.include_router(datacenter_router)
logger = logging.getLogger(__name__)


@app.on_event("startup")
def sync_crawled_seed() -> None:
    # 크롤링 결과는 data/seed JSON에 쌓이므로 시작할 때 DB에 다시 넣는다.
    try:
        load_seed(SEED_DIRECTORY, tables=CRAWLED_TABLES)
    except Exception:
        logger.exception("크롤링 시드를 DB에 넣지 못했습니다.")
    try:
        player_store.load_into_db()
    except Exception:
        logger.exception("선수 상세 JSON을 DB에 넣지 못했습니다.")

KST = ZoneInfo("Asia/Seoul")
VIEW_MIN_STRONG = 1


@app.get("/prices", response_class=HTMLResponse)
def prices(
    request: Request,
    name: str = "",
    strong: int = Query(default=1, ge=VIEW_MIN_STRONG, le=MAX_STRONG),
    sort: str = Query(default="price", pattern="^(name|season|price)$"),
    order: str = Query(default="desc", pattern="^(asc|desc)$"),
    page: int = Query(default=1, ge=1),
):
    page_size = 100
    offset = (page - 1) * page_size
    players, total, filtered_count, error = _load(name, strong, sort, order, page_size, offset)
    total_pages = (filtered_count + page_size - 1) // page_size if filtered_count > 0 else 1
    return templates.TemplateResponse(
        request,
        "index.html",
        {
            "name": name,
            "strong": strong,
            "sort": sort,
            "order": order,
            "players": players,
            "total": total,
            "filtered_count": filtered_count,
            "page": page,
            "page_size": page_size,
            "total_pages": total_pages,
            "error": error,
            "name_sort_href": _sort_href(name, strong, "name", sort, order),
            "season_sort_href": _sort_href(name, strong, "season", sort, order),
            "price_sort_href": _sort_href(name, strong, "price", sort, order),
            "name_sort_mark": _sort_mark("name", sort, order),
            "season_sort_mark": _sort_mark("season", sort, order),
            "price_sort_mark": _sort_mark("price", sort, order),
        },
    )


@app.get("/api/players")
def players_api(
    name: str = "",
    strong: int = Query(default=1, ge=VIEW_MIN_STRONG, le=MAX_STRONG),
    sort: str = Query(default="price", pattern="^(name|season|price)$"),
    order: str = Query(default="desc", pattern="^(asc|desc)$"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=100, ge=1, le=1000),
):
    offset = (page - 1) * page_size
    players, total, filtered_count, error = _load(name, strong, sort, order, page_size, offset)
    if error:
        return {"error": error, "total": 0, "filtered_count": 0, "players": []}
    total_pages = (filtered_count + page_size - 1) // page_size if filtered_count > 0 else 1
    return {
        "total": total,
        "filtered_count": filtered_count,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
        "players": [
            {
                "name": player["name"],
                "season": player["season"],
                "strong": player["strong"],
                "price": player["price"],
                "photo_url": player["photo_url"],
                "crawled_at": player["crawled_at_iso"],
            }
            for player in players
        ],
    }


DAILY_LABELS = {
    "dailysquad": "스쿼드",
    "dailyrecord": "경기 데이터",
    "dailytrade": "이적시장/강화",
    "dailyrank": "구단주 랭킹",
}
_CARD_EMPTY = "적재된 카드가 없습니다. poetry run python scripts/load_card_meta.py"
_NOTICE_EMPTY = "수집된 공지가 없습니다. poetry run python scripts/load_notices.py"
_TALK_EMPTY = "수집된 변수가 없습니다. poetry run python scripts/load_talk.py"
_DAILY_EMPTY = "수집된 스냅샷이 없습니다. poetry run python scripts/load_daily.py"
_WATCH_EMPTY = "등록된 시세가 없습니다."
_ALERT_EMPTY = "최근 수신된 데이터가 없습니다."
_USER_ID_MAX = 9223372036854775807


@app.get("/meta/cards", response_class=HTMLResponse)
def meta_cards(request: Request, name: str = ""):
    query = name.strip()
    try:
        rows, total = search_cards(query)
    except SQLAlchemyError:
        return _board(
            request,
            "meta_cards.html",
            {"name": query, "cards": [], "message": None, "error": "PostgreSQL에 연결하지 못했습니다."},
        )
    if total == 0:
        message = _CARD_EMPTY
        cards = []
    elif query == "":
        message = "선수명을 입력하면 카드를 찾습니다."
        cards = []
    elif not rows:
        message = "조건에 맞는 카드가 없습니다."
        cards = []
    else:
        message = None
        cards = [
            {
                "spid": row.spid,
                "name": row.name,
                "season": row.class_name or str(row.season_id),
                "season_img": _http_image(row.season_img),
            }
            for row in rows
        ]
    return _board(
        request,
        "meta_cards.html",
        {"name": query, "cards": cards, "message": message, "error": None},
    )


@app.get("/notices", response_class=HTMLResponse)
def notices(request: Request):
    try:
        rows = list_notices()
        schedule = get_notice_schedule()
    except SQLAlchemyError:
        return _board(
            request,
            "notices.html",
            {
                "notices": [],
                "message": None,
                "error": "PostgreSQL에 연결하지 못했습니다.",
                "last_run_at": "-",
                "next_run_at": "-",
            },
        )
    last_run_at = format_kst(schedule.last_run_at) if schedule else "-"
    next_run_at = format_kst(schedule.next_run_at) if schedule else "-"
    if not rows:
        return _board(
            request,
            "notices.html",
            {
                "notices": [],
                "message": _NOTICE_EMPTY,
                "error": None,
                "last_run_at": last_run_at,
                "next_run_at": next_run_at,
            },
        )
    return _board(
        request,
        "notices.html",
        {
            "notices": [
                {
                    "source_url": row.source_url,
                    "title": row.title,
                    "posted_at": _kst_date(row.posted_at),
                    "preview": _preview(row.body),
                    "images": _http_images(row.images),
                    "crawled_at": format_kst(row.crawled_at),
                    "interpretation": row.interpretation,
                }
                for row in rows
            ],
            "message": None,
            "error": None,
            "last_run_at": last_run_at,
            "next_run_at": next_run_at,
        },
    )


@app.get("/talk", response_class=HTMLResponse)
def talk(request: Request):
    try:
        events = list_talk_events()
        quotes = list_talk_quotes()
        schedule = get_talk_schedule()
    except SQLAlchemyError:
        return _board(
            request,
            "talk.html",
            {
                "events": [],
                "message": None,
                "error": "PostgreSQL에 연결하지 못했습니다.",
                "last_run_at": "-",
                "next_run_at": "-",
            },
        )
    last_run_at = format_kst(schedule.last_run_at) if schedule else "-"
    next_run_at = format_kst(schedule.next_run_at) if schedule else "-"
    if not events:
        return _board(
            request,
            "talk.html",
            {
                "events": [],
                "message": _TALK_EMPTY,
                "error": None,
                "last_run_at": last_run_at,
                "next_run_at": next_run_at,
            },
        )
    return _board(
        request,
        "talk.html",
        {
            "events": _talk_events(events, quotes),
            "message": None,
            "error": None,
            "last_run_at": last_run_at,
            "next_run_at": next_run_at,
        },
    )


@app.get("/daily/{kind}", response_class=HTMLResponse)
def daily_snapshot(request: Request, kind: str):
    if kind not in DAILY_KINDS:
        raise HTTPException(status_code=404, detail="지원하지 않는 데일리 차트입니다.")
    context = {
        "title": DAILY_LABELS[kind],
        "kinds": [{"kind": item, "label": DAILY_LABELS[item]} for item in DAILY_KINDS],
        "sections": [],
        "snapshot_date": "",
        "crawled_at": "-",
        "message": None,
        "error": None,
    }
    try:
        row = latest_daily_snapshot(kind)
    except SQLAlchemyError:
        context["error"] = "PostgreSQL에 연결하지 못했습니다."
        return _board(request, "daily.html", context)
    if row is None:
        context["message"] = _DAILY_EMPTY
        return _board(request, "daily.html", context)
    sections = row.payload.get("sections") if isinstance(row.payload, dict) else None
    if not isinstance(sections, list) or not sections:
        context["message"] = _DAILY_EMPTY
        return _board(request, "daily.html", context)
    context["sections"] = _daily_sections(sections)
    context["snapshot_date"] = row.snapshot_date.isoformat()
    context["crawled_at"] = format_kst(row.crawled_at)
    return _board(request, "daily.html", context)


@app.get("/watches", response_class=HTMLResponse)
def watches(request: Request):
    try:
        rows = list_price_watches()
    except SQLAlchemyError:
        return _board(
            request,
            "watches.html",
            {"watches": [], "message": None, "error": "PostgreSQL에 연결하지 못했습니다."},
        )
    if not rows:
        return _board(
            request,
            "watches.html",
            {"watches": [], "message": _WATCH_EMPTY, "error": None},
        )
    return _board(
        request,
        "watches.html",
        {
            "watches": [
                {
                    "name": row.name,
                    "images": _http_images(row.image_urls),
                    "spid": row.spid,
                    "strong": row.strong,
                    "next_run_at": format_kst(row.next_run_at),
                    "current_text": row.last_current_text or "-",
                    "points": [
                        {"label": point.label, "value": f"{point.value:,}"}
                        for point in row.points
                    ],
                }
                for row in rows
            ],
            "message": None,
            "error": None,
        },
    )


@app.get("/alerts", response_class=HTMLResponse)
def alerts(request: Request, user_id: str | None = None):
    parsed = _parse_user_id(user_id)
    if parsed is None:
        return _board(
            request,
            "alerts.html",
            {"alerts": [], "message": _ALERT_EMPTY, "error": None},
        )
    try:
        rows = list_user_alerts(parsed)
    except SQLAlchemyError:
        return _board(
            request,
            "alerts.html",
            {"alerts": [], "message": None, "error": "PostgreSQL에 연결하지 못했습니다."},
        )
    if not rows:
        return _board(
            request,
            "alerts.html",
            {"alerts": [], "message": _ALERT_EMPTY, "error": None},
        )
    return _board(
        request,
        "alerts.html",
        {
            "alerts": [
                {
                    "name": row.name,
                    "spid": row.spid,
                    "strong": row.strong,
                    "direction": row.direction,
                    "label": row.label,
                    "previous_value": _money(row.previous_value),
                    "current_value": _money(row.current_value),
                    "pct": _pct_text(row.pct),
                    "created_at": format_kst(row.created_at),
                }
                for row in rows
            ],
            "message": None,
            "error": None,
        },
    )


def _board(request: Request, template: str, context: dict):
    return templates.TemplateResponse(request, template, context)


def _http_image(value: object) -> str | None:
    if isinstance(value, str) and is_remote_image_url(value):
        return value
    return None


def _http_images(value: object) -> list[str]:
    if isinstance(value, str) or not isinstance(value, (list, tuple)):
        return []
    return [url for url in value if isinstance(url, str) and is_remote_image_url(url)]


def _daily_sections(sections: list) -> list[dict]:
    viewed = []
    for section in sections:
        if not isinstance(section, dict):
            continue
        columns = section.get("columns")
        names = [name for name in columns if isinstance(name, str) and name != "images"] if isinstance(columns, list) else []
        rows = []
        raw_rows = section.get("rows")
        if isinstance(raw_rows, list):
            for row in raw_rows:
                if not isinstance(row, dict):
                    continue
                rows.append({**row, "images": _http_images(row.get("images"))})
        viewed.append({"title": section.get("title") or "", "columns": names, "rows": rows})
    return viewed


def _talk_events(events, quotes) -> list[dict]:
    grouped: dict[str, list[dict]] = {}
    for quote in quotes:
        grouped.setdefault(quote.event_key, []).append(
            {
                "direction": _talk_direction(quote.direction),
                "channel_name": quote.channel_name,
                "spoken_on": quote.spoken_on.isoformat() if quote.spoken_on else "-",
                "subject": quote.subject or "-",
                "quote": quote.quote,
                "video_title": quote.video_title or "영상",
                "video_url": quote.video_url,
            }
        )
    return [
        {
            "title": event.title,
            "expected": event.expected,
            "event_on": event.event_on.isoformat() if event.event_on else "-",
            "index_pct": _signed_pct(event.index_pct),
            "source_name": event.source_name or "-",
            "source_url": event.source_url,
            "detail": event.detail,
            "quotes": grouped.get(event.event_key, []),
        }
        for event in events
    ]


def _talk_direction(value: str) -> str:
    if value == "up":
        return "상승"
    if value == "down":
        return "하락"
    return value


def _ui_decimal(value: Decimal) -> str:
    number = value if isinstance(value, Decimal) else Decimal(str(value))
    text = format(number.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def _signed_pct(value: Decimal | None) -> str:
    if value is None:
        return "-"
    number = _ui_decimal(value)
    if value > 0 and not number.startswith("+"):
        number = f"+{number}"
    return f"{number}%"


def _preview(text: str, limit: int = 180) -> str:
    compact = " ".join(text.split())
    if len(compact) <= limit:
        return compact
    return compact[:limit] + "…"


def _kst_date(moment) -> str:
    if moment is None:
        return "-"
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=KST)
    return moment.astimezone(KST).strftime("%Y-%m-%d")


def _load(name: str, strong: int, sort: str, order: str, limit: int, offset: int):
    try:
        rows, total, filtered_count = list_players(name.strip(), strong, sort, order, limit, offset)
    except SQLAlchemyError as exc:
        return [], 0, 0, f"PostgreSQL에 연결하지 못했습니다: {exc}"
    players = [
        {
            "spid": row.spid,
            "name": row.name,
            "season": row.season or "",
            "season_badge": season_badge_url(row.card_meta, row.season),
            "strong": row.strong,
            "price": row.price,
            "photo_url": row.photo_url,
            "card_meta": row.card_meta,
            "price_text": f"{row.price:,}" if row.price is not None else "-",
            "crawled_at": row.crawled_at.astimezone(KST).strftime("%Y-%m-%d %H:%M"),
            "crawled_at_iso": row.crawled_at.isoformat(),
        }
        for row in rows
    ]
    return players, total, filtered_count, None


def _sort_href(name: str, strong: int, column: str, current_sort: str, current_order: str) -> str:
    if current_sort == column:
        next_order = "asc" if current_order == "desc" else "desc"
    else:
        next_order = "desc" if column == "price" else "asc"
    query = urlencode({"name": name, "strong": strong, "sort": column, "order": next_order})
    return f"/prices?{query}"


def _sort_mark(column: str, current_sort: str, current_order: str) -> str:
    if current_sort != column:
        return ""
    return " ▲" if current_order == "asc" else " ▼"


def _parse_user_id(value: str | None) -> int | None:
    if value is None:
        return None
    text = value.strip()
    if not text.isascii() or not text.isdigit():
        return None
    number = int(text)
    if number < 1 or number > _USER_ID_MAX:
        return None
    return number


def _money(value: int | None) -> str:
    if value is None:
        return "-"
    return f"{value:,}"


def _pct_text(value: Decimal | None) -> str:
    if value is None:
        return "-"
    return f"{_ui_decimal(value)}%"
