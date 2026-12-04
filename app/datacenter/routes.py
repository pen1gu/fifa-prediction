import logging
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qs, urlencode
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.exc import SQLAlchemyError

from app.crawler import DAILY_KINDS, MAX_STRONG, is_remote_image_url
from app.datacenter.media import CHANNELS, CHANNEL_NAMES, player_photo, video_thumbnail
from app.datacenter.home import build_home
from app.datacenter.present import (
    card_only_detail_view,
    chart_price_points,
    choose_collected_player,
    list_card_search_views,
    list_collected_views,
    player_detail_view,
    player_view,
    price_point_anchor,
    row_with_chosen_detail,
    season_badge_url,
)
from app.db import (
    AlertInboxRow,
    CardRow,
    DailySnapshotRow,
    PlayerRow,
    PriceJudgmentRow,
    PriceWatchRow,
    TalkEventRow,
    TalkQuoteRow,
    get_card,
    get_squad_agent_plan,
    get_daily_snapshot,
    get_notice_schedule,
    get_price_watch,
    get_talk_schedule,
    insert_forecast,
    latest_daily_snapshot,
    list_daily_dates,
    list_datacenter_players,
    list_notices,
    list_player_grades,
    list_player_grades_for_spids,
    list_price_alerts,
    list_price_judgments,
    list_price_watches,
    list_seasons,
    list_talk_events,
    list_talk_quotes,
    list_user_alerts,
    search_cards,
)
from app.forecast_rules import ForecastResult, decimal_text, hold_forecast
from app.gemini_client import GeminiConfigError, GeminiRequestError
from app.ingest import UnknownPlayerError, collect_player_grade, strongs_needing_detail
from app.price_forecast import forecast_player
from app.snapshots import format_kst
from app.squad_agent import format_eok, parse_goal, refresh_plan, set_plan_preferences, start_plan
from app.squad_purchase import SquadPurchaseError, analyze_squad, fetch_squad, parse_feed_id

logger = logging.getLogger(__name__)
router = APIRouter()
templates = Jinja2Templates(
    directory=str(Path(__file__).resolve().parent.parent / "templates")
)
templates.env.filters["eok"] = format_eok
KST = ZoneInfo("Asia/Seoul")
VIEW_MIN_STRONG = 1
_USER_ID_MAX = 9223372036854775807
_CARD_EMPTY = "적재된 카드가 없습니다. poetry run python scripts/load_card_meta.py"
_SEASON_EMPTY = "적재된 시즌이 없습니다. poetry run python scripts/load_card_meta.py"
_NOTICE_EMPTY = "수집된 공지가 없습니다. poetry run python scripts/load_notices.py"
_TALK_EMPTY = "수집된 유튜버 발언이 없습니다. poetry run python scripts/load_talk.py"
_DAILY_EMPTY = "수집된 스냅샷이 없습니다. poetry run python scripts/load_daily.py"
_DAILY_DATE_EMPTY = "해당 날짜의 스냅샷이 없습니다."
_DAILY_DATE_FORMAT = "날짜 형식은 YYYY-MM-DD 입니다."
_WATCH_EMPTY = "등록된 시세가 없습니다. poetry run python scripts/register_price_watch.py --spid 864200104 --strong 1"
_JUDGMENT_EMPTY = "저장된 시세 판정이 없습니다."
_ALERT_USER = "user_id가 없거나 잘못되었습니다. /datacenter/alerts?user_id=1 형식으로 여세요."
_ALERT_EMPTY = "받은 알림이 없습니다."
_ALERT_STORE_EMPTY = "저장된 시세 알림이 없습니다."
DAILY_LABELS = {
    "dailysquad": "스쿼드",
    "dailyrecord": "경기 데이터",
    "dailytrade": "이적시장/강화",
    "dailyrank": "구단주 랭킹",
}


def _sort_href(
    base_path: str,
    name: str,
    strong: int,
    column: str,
    current_sort: str,
    current_order: str,
) -> str:
    if current_sort == column:
        next_order = "asc" if current_order == "desc" else "desc"
    else:
        next_order = "desc" if column == "price" else "asc"
    query = urlencode(
        {"name": name, "strong": strong, "sort": column, "order": next_order}
    )
    return f"{base_path}?{query}"


def _load_local_players(name: str, strong: int, sort: str, order: str, limit: int, offset: int):
    try:
        rows, total, filtered_count = list_datacenter_players(name.strip(), limit, offset)
    except SQLAlchemyError as exc:
        return [], 0, 0, f"PostgreSQL에 연결하지 못했습니다: {exc}"
    picked = list_collected_views(
        [_row_dict(row) for row in rows],
        strong,
        sort,
        order,
    )
    players = [player_view(row, active_strong=row["strong"]) for row in picked]
    return players, total, filtered_count, None


def _load_player_choice(spid: int, strong: int):
    grades = list_player_grades(spid)
    stored = [_row_dict(grade) for grade in grades]
    return grades, stored, choose_collected_player(stored, strong)


def _collected_player_view(stored: list[dict], choice: dict) -> dict:
    player = player_detail_view(
        row_with_chosen_detail(choice),
        stored,
        active_strong=choice["shown_strong"],
    )
    player["grade_note"] = choice["note"]
    return player


def _detail_context(
    player: dict,
    strong: int,
    nav: str,
    list_path: str,
    collect_strongs: list[int],
) -> dict:
    return {
        "player": player,
        "strong": strong,
        "nav_current": nav,
        "list_href": f"{list_path}?strong={strong}",
        "detail_prefix": list_path,
        "collect_strongs": collect_strongs,
    }


def _cards_page(
    request: Request,
    *,
    name: str,
    strong: int,
    sort: str,
    order: str,
    players: list[dict],
    total: int,
    message: str | None,
    error: str | None,
):
    return _page(
        request,
        "datacenter/cards.html",
        _view(
            "cards",
            name=name,
            strong=strong,
            sort=sort,
            order=order,
            players=players,
            total=total,
            result_count=len(players),
            message=message,
            error=error,
            form_action="/datacenter/cards",
            detail_prefix="/datacenter/cards",
        ),
    )


def _card_dict(row: CardRow) -> dict:
    return {
        "spid": row.spid,
        "name": row.name,
        "season": row.class_name or str(row.season_id),
        "season_img": _http_image(row.season_img),
    }


def _row_dict(row: PlayerRow) -> dict:
    return {
        "spid": row.spid,
        "name": row.name,
        "season": row.season or "",
        "strong": row.strong,
        "price": row.price,
        "photo_url": row.photo_url,
        "card_meta": row.card_meta,
        "crawled_at": row.crawled_at.astimezone(KST).strftime("%Y-%m-%d %H:%M"),
    }


@router.get("/datacenter/players", response_class=HTMLResponse)
def datacenter_players_local(
    request: Request,
    name: str = "",
    strong: int = Query(default=1, ge=VIEW_MIN_STRONG, le=MAX_STRONG),
    sort: str = Query(default="price", pattern="^(name|season|price)$"),
    order: str = Query(default="desc", pattern="^(asc|desc)$"),
    page: int = Query(default=1, ge=1),
):
    page_size = 100
    offset = (page - 1) * page_size
    players, total, filtered_count, error = _load_local_players(name, strong, sort, order, page_size, offset)
    total_pages = (filtered_count + page_size - 1) // page_size if filtered_count > 0 else 1
    base = str(request.url.path)
    return templates.TemplateResponse(
        request,
        "datacenter/players.html",
        {
            "name": name,
            "strong": strong,
            "sort": sort,
            "order": order,
            "players": players,
            "total": total,
            "filtered_count": filtered_count,
            "result_count": len(players),
            "page": page,
            "page_size": page_size,
            "total_pages": total_pages,
            "error": error,
            "form_action": base,
            "nav_current": "players",
            "detail_prefix": "/datacenter/players",
        },
    )


@router.get("/", response_class=HTMLResponse, include_in_schema=False)
def datacenter_home(request: Request):
    token = request.cookies.get("fc_insight_plan", "")
    plan = None
    try:
        if len(token) == 32 and all(char in "0123456789abcdef" for char in token):
            plan = get_squad_agent_plan(token)
        watches = list_price_watches()
        judgments = list_price_judgments()
        notices = list_notices()
        error = None
    except SQLAlchemyError:
        watches, judgments, notices = [], [], []
        error = "시세 데이터를 불러오지 못했습니다. 잠시 후 다시 확인해 주세요."
    context = _view("home", **build_home(plan, watches, judgments, notices, token if plan else None), error=error)
    return _page(request, "datacenter/home.html", context)


@router.get("/datacenter/players/{spid}", response_class=HTMLResponse)
def datacenter_player(
    request: Request,
    spid: int,
    strong: int = Query(default=1, ge=VIEW_MIN_STRONG, le=MAX_STRONG),
):
    try:
        grades, stored, choice = _load_player_choice(spid, strong)
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="PostgreSQL에 연결하지 못했습니다.") from exc
    if choice is None:
        raise HTTPException(status_code=404, detail="선수를 찾을 수 없습니다.")
    player = _collected_player_view(stored, choice)
    return templates.TemplateResponse(
        request,
        "datacenter/player.html",
        _detail_context(
            player,
            strong,
            "players",
            "/datacenter/players",
            strongs_needing_detail(grades),
        ),
    )


@router.post("/datacenter/players/{spid}/collect")
def datacenter_player_collect(
    spid: int,
    strong: int = Query(ge=VIEW_MIN_STRONG, le=MAX_STRONG),
):
    try:
        ok = collect_player_grade(spid, strong)
    except UnknownPlayerError as exc:
        raise HTTPException(status_code=404, detail="선수를 찾을 수 없습니다.") from exc
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="PostgreSQL에 연결하지 못했습니다.") from exc
    return {"spid": spid, "strong": strong, "ok": ok}


@router.post("/api/players/{spid}/forecast")
def player_price_forecast(
    spid: int,
    strong: int = Query(ge=VIEW_MIN_STRONG, le=MAX_STRONG),
):
    try:
        player = _forecast_subject(spid, strong)
    except SQLAlchemyError:
        logger.exception("선수 조회에 실패했습니다. spid=%s strong=%s", spid, strong)
        result = hold_forecast()
        try:
            _save_forecast(spid, strong, result)
        except SQLAlchemyError:
            logger.exception("시세 예측 저장에 실패했습니다. spid=%s strong=%s", spid, strong)
        return _forecast_payload(result)
    if player is None:
        raise HTTPException(status_code=404, detail="선수를 찾을 수 없습니다.")
    try:
        result = forecast_player(player, strong)
    except GeminiConfigError as exc:
        raise HTTPException(status_code=503, detail="시세 예측 키가 없습니다.") from exc
    except GeminiRequestError as exc:
        raise HTTPException(status_code=502, detail="시세 예측 분류에 실패했습니다.") from exc
    _save_forecast(spid, strong, result)
    return _forecast_payload(result)


def _forecast_subject(spid: int, strong: int) -> dict | None:
    grades, stored, choice = _load_player_choice(spid, strong)
    if choice is None:
        card = get_card(spid)
        if card is None:
            return None
        return card_only_detail_view(_card_dict(card))
    return _collected_player_view(stored, choice)


def _save_forecast(spid: int, strong: int, result: ForecastResult) -> None:
    insert_forecast(
        spid,
        strong,
        result.signal,
        result.score,
        [
            {
                "rule_id": factor.rule_id,
                "evidence": factor.evidence,
                "source_label": factor.source_label,
                "score": decimal_text(factor.score),
                "incident_key": factor.incident_key,
            }
            for factor in result.factors
        ],
        datetime.now(timezone.utc),
    )


def _forecast_payload(result: ForecastResult) -> dict:
    return {
        "signal": result.signal,
        "score": None if result.score is None else decimal_text(result.score),
        "up_factors": [_factor_payload(factor) for factor in result.up_factors],
        "down_factors": [_factor_payload(factor) for factor in result.down_factors],
    }


def _factor_payload(factor) -> dict:
    return {
        "rule_id": factor.rule_id,
        "evidence": factor.evidence,
        "source_label": factor.source_label,
        "score": decimal_text(factor.score),
    }


@router.get("/datacenter/cards", response_class=HTMLResponse)
def datacenter_cards(
    request: Request,
    name: str = "",
    strong: int = Query(default=1, ge=VIEW_MIN_STRONG, le=MAX_STRONG),
    sort: str = Query(default="price", pattern="^(name|season|price)$"),
    order: str = Query(default="desc", pattern="^(asc|desc)$"),
):
    query = name.strip()
    try:
        rows, total = search_cards(query)
        players: list[dict] = []
        if query and rows:
            grades = list_player_grades_for_spids([row.spid for row in rows])
            players = list_card_search_views(
                [_card_dict(row) for row in rows],
                [_row_dict(grade) for grade in grades],
                strong,
                sort,
                order,
            )
    except SQLAlchemyError as exc:
        return _cards_page(
            request,
            name=query,
            strong=strong,
            sort=sort,
            order=order,
            players=[],
            total=0,
            message=None,
            error=_db_error(exc),
        )
    if total == 0:
        message = _CARD_EMPTY
    elif query == "":
        message = "선수명을 입력하면 카드를 찾습니다."
    elif not players:
        message = "조건에 맞는 카드가 없습니다."
    else:
        message = None
    return _cards_page(
        request,
        name=query,
        strong=strong,
        sort=sort,
        order=order,
        players=players,
        total=total,
        message=message,
        error=None,
    )


@router.get("/datacenter/cards/{spid}", response_class=HTMLResponse)
def datacenter_card(
    request: Request,
    spid: int,
    strong: int = Query(default=1, ge=VIEW_MIN_STRONG, le=MAX_STRONG),
):
    try:
        grades, stored, choice = _load_player_choice(spid, strong)
        if choice is None:
            card = get_card(spid)
            if card is None:
                raise HTTPException(status_code=404, detail="카드를 찾을 수 없습니다.")
            player = card_only_detail_view(_card_dict(card))
        else:
            player = _collected_player_view(stored, choice)
        collect_strongs = strongs_needing_detail(grades)
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="PostgreSQL에 연결하지 못했습니다.") from exc
    return templates.TemplateResponse(
        request,
        "datacenter/player.html",
        _detail_context(player, strong, "cards", "/datacenter/cards", collect_strongs),
    )


@router.get("/datacenter/seasons", response_class=HTMLResponse)
def datacenter_seasons(request: Request):
    try:
        rows = list_seasons()
    except SQLAlchemyError as exc:
        return _page(
            request,
            "datacenter/seasons.html",
            _view("seasons", seasons=[], message=None, error=_db_error(exc)),
        )
    if not rows:
        return _page(
            request,
            "datacenter/seasons.html",
            _view("seasons", seasons=[], message=_SEASON_EMPTY, error=None),
        )
    return _page(
        request,
        "datacenter/seasons.html",
        _view(
            "seasons",
            seasons=[
                {
                    "season_id": row.season_id,
                    "class_name": row.class_name,
                    "season_img": _http_image(row.season_img),
                }
                for row in rows
            ],
            message=None,
            error=None,
        ),
    )


@router.get("/datacenter/notices", response_class=HTMLResponse)
def datacenter_notices(request: Request):
    try:
        rows = list_notices()
        schedule = get_notice_schedule()
    except SQLAlchemyError as exc:
        return _page(
            request,
            "datacenter/notices.html",
            _view(
                "notices",
                notices=[],
                message=None,
                error=_db_error(exc),
                last_run_at="-",
                next_run_at="-",
            ),
        )
    last_run_at = format_kst(schedule.last_run_at) if schedule else "-"
    next_run_at = format_kst(schedule.next_run_at) if schedule else "-"
    notices = [
        {
            "source_url": row.source_url,
            "title": row.title,
            "posted_at": format_kst(row.posted_at),
            "body": row.body,
            "images": _http_images(row.images),
            "crawled_at": format_kst(row.crawled_at),
            "interpretation": row.interpretation,
        }
        for row in rows
    ]
    return _page(
        request,
        "datacenter/notices.html",
        _view(
            "notices",
            notices=notices,
            message=None if notices else _NOTICE_EMPTY,
            error=None,
            last_run_at=last_run_at,
            next_run_at=next_run_at,
        ),
    )


@router.get("/datacenter/talk", response_class=HTMLResponse)
def datacenter_talk(request: Request):
    try:
        events = list_talk_events()
        quotes = list_talk_quotes()
        schedule = get_talk_schedule()
    except SQLAlchemyError as exc:
        return _page(
            request,
            "datacenter/talk.html",
            _view(
                "talk",
                events=[],
                message=None,
                error=_db_error(exc),
                last_run_at="-",
                next_run_at="-",
                quote_count=0,
                channel_count=0,
            ),
        )
    last_run_at = format_kst(schedule.last_run_at) if schedule else "-"
    next_run_at = format_kst(schedule.next_run_at) if schedule else "-"
    viewed = _talk_events(events, quotes)
    return _page(
        request,
        "datacenter/talk.html",
        _view(
            "talk",
            events=viewed,
            message=None if viewed else _TALK_EMPTY,
            error=None,
            last_run_at=last_run_at,
            next_run_at=next_run_at,
            quote_count=len(quotes),
            channel_count=len({quote.channel_name for quote in quotes}),
        ),
    )


@router.get("/datacenter/squad-purchase", response_class=HTMLResponse)
def datacenter_squad_purchase(request: Request, feed_id: str = Query(default="", alias="feedId")):
    context = _view("squad_purchase", feed_id=feed_id, result=None, error=None, agent_token=None, budget="", deadline="")
    if feed_id:
        try:
            context["feed_id"] = parse_feed_id(feed_id)
            context["result"] = analyze_squad(fetch_squad(context["feed_id"]))
        except SquadPurchaseError as exc:
            context["error"] = str(exc)
    return _page(request, "datacenter/squad_purchase.html", context)


@router.post("/datacenter/squad-purchase/agent", response_class=HTMLResponse)
async def datacenter_start_squad_agent(request: Request):
    body = await request.body()
    if len(body) > 4096:
        raise HTTPException(status_code=413, detail="입력 크기가 너무 큽니다.")
    fields = parse_qs(body.decode("utf-8", errors="replace"), keep_blank_values=True)
    feed_id = fields.get("feedId", [""])[0]
    budget_text = fields.get("budget", [""])[0]
    deadline_text = fields.get("deadline", [""])[0]
    try:
        budget_bp, deadline = parse_goal(budget_text, deadline_text)
        token = start_plan(feed_id, budget_bp, deadline)
    except (SquadPurchaseError, SQLAlchemyError) as exc:
        context = _view("squad_purchase", feed_id=feed_id, result=None, error=str(exc), agent_token=None, budget=budget_text, deadline=deadline_text)
        return _page(request, "datacenter/squad_purchase.html", context)
    return RedirectResponse(f"/datacenter/squad-purchase/agent/{token}", status_code=303)


@router.get("/datacenter/squad-purchase/agent/{token}", response_class=HTMLResponse)
def datacenter_squad_agent_report(request: Request, token: str):
    if len(token) != 32 or any(char not in "0123456789abcdef" for char in token):
        raise HTTPException(status_code=404, detail="구매 계획을 찾지 못했습니다.")
    plan = get_squad_agent_plan(token)
    if plan is None:
        raise HTTPException(status_code=404, detail="구매 계획을 찾지 못했습니다.")
    context = _agent_context(plan, error=None)
    response = _page(request, "datacenter/squad_purchase.html", context)
    response.set_cookie("fc_insight_plan", token, max_age=60 * 60 * 24 * 30, httponly=True, samesite="lax", secure=request.url.scheme == "https")
    return response


def _agent_context(plan, *, error: str | None):
    return _view("squad_purchase", feed_id=plan.feed_id, result=plan.report, error=error, agent_token=plan.token, budget=format_eok(plan.budget_bp, digits=8, grouping=False) if plan.budget_bp else "", deadline=plan.deadline.isoformat() if plan.deadline else "", creator_choices=CHANNEL_NAMES)


@router.get("/datacenter/squad-purchase/agent/{token}/status")
def datacenter_squad_agent_status(token: str):
    if len(token) != 32 or any(char not in "0123456789abcdef" for char in token):
        raise HTTPException(status_code=404, detail="구매 계획을 찾지 못했습니다.")
    plan = get_squad_agent_plan(token)
    if plan is None:
        raise HTTPException(status_code=404, detail="구매 계획을 찾지 못했습니다.")
    next_check = plan.next_check_at
    if next_check is not None and next_check.tzinfo is None:
        next_check = next_check.replace(tzinfo=timezone.utc)
    return {"events": plan.report.get("alert_events", []), "checked_at": plan.report.get("checked_at"), "due": next_check is not None and next_check <= datetime.now(timezone.utc)}


@router.post("/datacenter/squad-purchase/agent/{token}/preferences", response_class=HTMLResponse)
async def datacenter_squad_agent_preferences(request: Request, token: str):
    if len(token) != 32 or any(char not in "0123456789abcdef" for char in token):
        raise HTTPException(status_code=404, detail="구매 계획을 찾지 못했습니다.")
    body = await request.body()
    if len(body) > 4096:
        raise HTTPException(status_code=413, detail="입력 크기가 너무 큽니다.")
    fields = parse_qs(body.decode("utf-8", errors="replace"), keep_blank_values=True)
    try:
        set_plan_preferences(token, fields.get("held", []), fields.get("creator", [""])[0])
    except LookupError:
        raise HTTPException(status_code=404, detail="구매 계획을 찾지 못했습니다.")
    except SquadPurchaseError as exc:
        plan = get_squad_agent_plan(token)
        return _page(request, "datacenter/squad_purchase.html", _agent_context(plan, error=str(exc)))
    return RedirectResponse(f"/datacenter/squad-purchase/agent/{token}", status_code=303)


@router.post("/datacenter/squad-purchase/agent/{token}/refresh", response_class=HTMLResponse)
def datacenter_refresh_squad_agent(request: Request, token: str):
    if len(token) != 32 or any(char not in "0123456789abcdef" for char in token):
        raise HTTPException(status_code=404, detail="구매 계획을 찾지 못했습니다.")
    try:
        refresh_plan(token)
    except LookupError:
        raise HTTPException(status_code=404, detail="구매 계획을 찾지 못했습니다.")
    except SquadPurchaseError as exc:
        plan = get_squad_agent_plan(token)
        return _page(request, "datacenter/squad_purchase.html", _agent_context(plan, error=str(exc)))
    return RedirectResponse(f"/datacenter/squad-purchase/agent/{token}", status_code=303)


@router.get("/datacenter/daily/{kind}", response_class=HTMLResponse)
def datacenter_daily(
    request: Request,
    kind: str,
    on: str | None = Query(default=None, alias="date"),
):
    if kind not in DAILY_KINDS:
        raise HTTPException(status_code=404, detail="지원하지 않는 데일리 차트입니다.")
    snapshot_on, date_error = _parse_snapshot_date(on)
    context = _view(
        "daily",
        kind=kind,
        title=DAILY_LABELS[kind],
        kinds=[
            {"kind": item, "label": DAILY_LABELS[item], "current": item == kind}
            for item in DAILY_KINDS
        ],
        dates=[],
        sections=[],
        snapshot_date="",
        selected_date="",
        crawled_at="-",
        message=date_error,
        error=None,
    )
    try:
        context["dates"] = [item.isoformat() for item in list_daily_dates(kind)]
        if date_error:
            return _page(request, "datacenter/daily.html", context)
        row = (
            latest_daily_snapshot(kind)
            if snapshot_on is None
            else get_daily_snapshot(kind, snapshot_on)
        )
    except SQLAlchemyError as exc:
        context["error"] = _db_error(exc)
        context["message"] = None
        context["dates"] = []
        return _page(request, "datacenter/daily.html", context)
    if row is None:
        context["message"] = _DAILY_EMPTY if snapshot_on is None else _DAILY_DATE_EMPTY
        return _page(request, "datacenter/daily.html", context)
    sections = _snapshot_sections(row)
    if not sections:
        context["message"] = _DAILY_EMPTY
        context["snapshot_date"] = row.snapshot_date.isoformat()
        context["selected_date"] = row.snapshot_date.isoformat()
        context["crawled_at"] = format_kst(row.crawled_at)
        return _page(request, "datacenter/daily.html", context)
    context["sections"] = sections
    context["snapshot_date"] = row.snapshot_date.isoformat()
    context["selected_date"] = row.snapshot_date.isoformat()
    context["crawled_at"] = format_kst(row.crawled_at)
    context["message"] = None
    return _page(request, "datacenter/daily.html", context)


@router.get("/datacenter/watches", response_class=HTMLResponse)
def datacenter_watches(request: Request):
    try:
        rows = list_price_watches()
    except SQLAlchemyError as exc:
        return _page(
            request,
            "datacenter/watches.html",
            _view("watches", watches=[], message=None, error=_db_error(exc)),
        )
    if not rows:
        return _page(
            request,
            "datacenter/watches.html",
            _view("watches", watches=[], message=_WATCH_EMPTY, error=None),
        )
    return _page(
        request,
        "datacenter/watches.html",
        _view(
            "watches",
            watches=[_watch_view(row) for row in rows],
            message=None,
            error=None,
        ),
    )


@router.get("/datacenter/watches/{spid}", response_class=HTMLResponse)
def datacenter_watch(
    request: Request,
    spid: int,
    strong: int = Query(default=1, ge=VIEW_MIN_STRONG, le=MAX_STRONG),
):
    try:
        row = get_price_watch(spid, strong)
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="PostgreSQL에 연결하지 못했습니다.") from exc
    if row is None:
        raise HTTPException(status_code=404, detail="등록된 시세를 찾을 수 없습니다.")
    return _page(
        request,
        "datacenter/watch.html",
        _view("watches", watch=_watch_detail_view(row)),
    )


@router.get("/datacenter/judgments", response_class=HTMLResponse)
def datacenter_judgments(request: Request):
    try:
        rows = list_price_judgments()
    except SQLAlchemyError as exc:
        return _page(
            request,
            "datacenter/judgments.html",
            _view("judgments", judgments=[], message=None, error=_db_error(exc)),
        )
    if not rows:
        return _page(
            request,
            "datacenter/judgments.html",
            _view("judgments", judgments=[], message=_JUDGMENT_EMPTY, error=None),
        )
    return _page(
        request,
        "datacenter/judgments.html",
        _view(
            "judgments",
            judgments=[_judgment_view(row) for row in rows],
            message=None,
            error=None,
        ),
    )


@router.get("/datacenter/alerts", response_class=HTMLResponse)
def datacenter_alerts(request: Request, user_id: str | None = None):
    parsed = _parse_user_id(user_id)
    context = _view(
        "alerts",
        user_id=user_id or "",
        inbox=[],
        alerts=[],
        inbox_message=_ALERT_USER if parsed is None else None,
        alerts_message=None,
        error=None,
    )
    try:
        if parsed is not None:
            inbox = list_user_alerts(parsed)
            if inbox:
                context["inbox"] = [_alert_view(row) for row in inbox]
            else:
                context["inbox_message"] = _ALERT_EMPTY
        stored = list_price_alerts()
        if stored:
            context["alerts"] = [_alert_view(row) for row in stored]
        else:
            context["alerts_message"] = _ALERT_STORE_EMPTY
    except SQLAlchemyError as exc:
        context["error"] = _db_error(exc)
        context["inbox"] = []
        context["alerts"] = []
        context["alerts_message"] = None
        if parsed is not None:
            context["inbox_message"] = None
    return _page(request, "datacenter/alerts.html", context)


def _page(request: Request, template: str, context: dict):
    return templates.TemplateResponse(request, template, context)


def _view(nav: str, **context) -> dict:
    return {"nav_current": nav, **context}


def _db_error(exc: SQLAlchemyError) -> str:
    return f"PostgreSQL에 연결하지 못했습니다: {exc}"


def _http_image(value: object) -> str | None:
    if isinstance(value, str) and is_remote_image_url(value):
        return value
    return None


def _http_images(value: object) -> list[str]:
    if isinstance(value, str) or not isinstance(value, (list, tuple)):
        return []
    return [url for url in value if isinstance(url, str) and is_remote_image_url(url)]


def _parse_snapshot_date(value: str | None) -> tuple[date | None, str | None]:
    if value is None or value.strip() == "":
        return None, None
    text = value.strip()
    try:
        parsed = date.fromisoformat(text)
    except ValueError:
        return None, _DAILY_DATE_FORMAT
    if parsed.isoformat() != text:
        return None, _DAILY_DATE_FORMAT
    return parsed, None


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
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return f"{text}%"


def _snapshot_sections(row: DailySnapshotRow) -> list[dict]:
    payload = row.payload if isinstance(row.payload, dict) else {}
    sections = payload.get("sections")
    if not isinstance(sections, list):
        return []
    return _daily_sections(sections)


def _daily_sections(sections: list) -> list[dict]:
    viewed = []
    for section in sections:
        if not isinstance(section, dict):
            continue
        columns = section.get("columns")
        names = (
            [name for name in columns if isinstance(name, str) and name != "images"]
            if isinstance(columns, list)
            else []
        )
        rows = []
        raw_rows = section.get("rows")
        if isinstance(raw_rows, list):
            for raw in raw_rows:
                if not isinstance(raw, dict):
                    continue
                rows.append(
                    {
                        "cells": {name: _cell(raw.get(name)) for name in names},
                        "images": _http_images(raw.get("images")),
                    }
                )
        viewed.append(
            {
                "title": section.get("title") or "",
                "columns": names,
                "rows": rows,
                "images": _http_images(section.get("images")),
            }
        )
    return viewed


def _cell(value: object) -> str:
    if value is None:
        return ""
    return str(value)


def _watch_view(row: PriceWatchRow) -> dict:
    return {
        "name": row.name,
        "spid": row.spid,
        "strong": row.strong,
        "href": f"/datacenter/watches/{row.spid}?strong={row.strong}",
        "photo_url": _http_image(row.photo_url),
        "season": row.season or "",
        "season_badge": season_badge_url(row.card_meta, row.season),
        "last_current_text": row.last_current_text or "-",
    }


def _watch_detail_view(row: PriceWatchRow) -> dict:
    view = _watch_view(row)
    view["price_points"] = chart_price_points(row.points, _watch_anchor_date(row))
    return view


def _watch_anchor_date(row: PriceWatchRow) -> date:
    moment = price_point_anchor(row.points, row.last_run_at, row.registered_at)
    if moment.tzinfo is None:
        return moment.date()
    return moment.astimezone(KST).date()


def _judgment_view(row: PriceJudgmentRow) -> dict:
    return {
        "spid": row.spid,
        "strong": row.strong,
        "name": row.name,
        "href": f"/datacenter/players/{row.spid}?strong={row.strong}",
        "label": row.label,
        "verdict": row.verdict,
        "previous_label": row.previous_label or "-",
        "current_value": _money(row.current_value),
        "previous_value": _money(row.previous_value),
        "pct": _pct_text(row.pct),
        "judged_at": format_kst(row.judged_at),
    }


def _talk_events(events: list[TalkEventRow], quotes: list[TalkQuoteRow]) -> list[dict]:
    grouped: dict[str, list[dict]] = {}
    for quote in quotes:
        channel = CHANNELS.get(quote.channel_code or "")
        grouped.setdefault(quote.event_key, []).append(
            {
                "direction": _talk_direction(quote.direction),
                "channel_name": quote.channel_name,
                "spoken_on": quote.spoken_on.isoformat() if quote.spoken_on else "-",
                "subject": quote.subject or "-",
                "quote": quote.quote,
                "video_title": quote.video_title or "영상",
                "video_url": quote.video_url,
                "video_thumbnail": video_thumbnail(quote.video_id),
                "channel_url": channel[0] if channel else None,
                "channel_avatar": channel[1] if channel else None,
                "player_photo": player_photo(quote.subject),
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


def _signed_pct(value: Decimal | None) -> str:
    if value is None:
        return "-"
    number = format(value, "f")
    if "." in number:
        number = number.rstrip("0").rstrip(".")
    if value > 0 and not number.startswith("+"):
        number = f"+{number}"
    return f"{number}%"


def _alert_view(row: AlertInboxRow) -> dict:
    return {
        "name": row.name,
        "spid": row.spid,
        "strong": row.strong,
        "href": f"/datacenter/players/{row.spid}?strong={row.strong}",
        "direction": row.direction,
        "label": row.label,
        "previous_value": _money(row.previous_value),
        "current_value": _money(row.current_value),
        "pct": _pct_text(row.pct),
        "created_at": format_kst(row.created_at),
    }
