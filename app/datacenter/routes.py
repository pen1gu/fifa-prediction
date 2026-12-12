import logging
import threading
import time
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from urllib.parse import parse_qs
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field
import httpx
from sqlalchemy.exc import SQLAlchemyError

from app.crawler import MAX_STRONG, is_remote_image_url
from app.datacenter.media import CHANNELS, CHANNEL_NAMES, player_photo, video_thumbnail
from app.datacenter.home import build_home
from app.datacenter.present import (
    card_only_detail_view,
    chart_price_points,
    choose_collected_player,
    list_card_page_views,
    player_detail_view,
    price_point_anchor,
    row_with_chosen_detail,
    season_badge_url,
)
from app.db import (
    CardRow,
    PlayerRow,
    PriceJudgmentRow,
    PriceWatchRow,
    TalkEventRow,
    TalkQuoteRow,
    get_card,
    get_squad_agent_plan,
    get_notice_schedule,
    get_price_watch,
    get_talk_schedule,
    insert_forecast,
    list_datacenter_cards,
    list_notices,
    list_player_grades,
    list_player_grades_for_spids,
    save_registered_price_watch,
    list_price_judgments,
    list_price_watches,
    list_talk_events,
    list_talk_quotes,
)
from app.forecast_rules import (
    HOLD,
    RULE_LABELS,
    ForecastResult,
    breakdown_text,
    decimal_text,
    hold_forecast,
    signal_band,
)
from app.gemini_client import (
    GeminiBusyError,
    GeminiConfigError,
    GeminiQuotaError,
    GeminiRequestError,
    GeminiTimeoutError,
)
from app.ingest import UnknownPlayerError, collect_player_grade, strongs_needing_detail
from app.price_forecast import forecast_player
from app.snapshots import PRICE_WATCH_INTERVAL, format_kst
from app.squad_agent import format_eok, parse_goal, refresh_plan, set_plan_preferences, start_plan
from app.squad_purchase import SquadPurchaseError, analyze_squad, fetch_squad, parse_feed_id
from app.squad_products import official_catalog, recommend_products
from app.player_research import research_view, refresh_research

logger = logging.getLogger(__name__)
_FORECAST_TTL = 600.0
_forecast_cache: dict[tuple[int, int], tuple[float, dict]] = {}
router = APIRouter()
templates = Jinja2Templates(
    directory=str(Path(__file__).resolve().parent.parent / "templates")
)
templates.env.filters["eok"] = format_eok


def _short_bp(value: int | None) -> str:
    if value is None:
        return "미확인"
    remaining = int(value)
    parts = []
    for unit, label in ((10**12, "조"), (10**8, "억"), (10**4, "만"), (1, "")):
        count, remaining = divmod(remaining, unit)
        if count:
            parts.append(f"{count:,}{label}")
    return " ".join(parts or ["0"]) + " BP"


templates.env.filters["bp_short"] = _short_bp
templates.env.globals["season_badge_url"] = season_badge_url
KST = ZoneInfo("Asia/Seoul")
VIEW_MIN_STRONG = 1
_NOTICE_EMPTY = "수집된 공지가 없습니다. poetry run python scripts/load_notices.py"
_TALK_EMPTY = "수집된 유튜버 발언이 없습니다. poetry run python scripts/load_talk.py"
_WATCH_EMPTY = "등록된 시세가 없습니다."


def _load_local_players(name: str, strong: int, sort: str, order: str, limit: int, offset: int):
    try:
        cards, total, filtered_count = list_datacenter_cards(
            name.strip(),
            limit,
            offset,
            strong,
            sort,
            order,
        )
        grades = list_player_grades_for_spids([card.spid for card in cards])
    except SQLAlchemyError as exc:
        return [], 0, 0, f"PostgreSQL에 연결하지 못했습니다: {exc}"
    players = list_card_page_views(
        [_card_dict(card) for card in cards],
        [_row_dict(row) for row in grades],
        strong,
    )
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
        "price_watch_registered": _price_watch_registered(player["spid"], strong),
    }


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


@router.get("/datacenter/api/player-research")
def player_research_data():
    return research_view()


@router.post("/datacenter/api/player-research/refresh", status_code=202)
def player_research_refresh():
    view = research_view()
    if (view.get('status') or {}).get('status') != 'running':
        threading.Thread(target=refresh_research, daemon=True, name='player-research').start()
    return {"status": "running"}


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
        if choice is None:
            card = get_card(spid)
            if card is None:
                raise HTTPException(status_code=404, detail="선수를 찾을 수 없습니다.")
            player = card_only_detail_view(_card_dict(card))
        else:
            player = _collected_player_view(stored, choice)
        collect_strongs = strongs_needing_detail(grades)
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="PostgreSQL에 연결하지 못했습니다.") from exc
    return templates.TemplateResponse(
        request,
        "datacenter/player.html",
        _detail_context(
            player,
            strong,
            "players",
            "/datacenter/players",
            collect_strongs,
        ),
    )


def _price_watch_registered(spid: int, strong: int) -> bool:
    try:
        return get_price_watch(spid, strong) is not None
    except SQLAlchemyError:
        return False


def _stored_watch_price(spid: int, strong: int) -> tuple[list[tuple[str, int]], str | None]:
    grade = next((row for row in list_player_grades(spid) if row.strong == strong), None)
    meta = grade.card_meta if grade is not None and isinstance(grade.card_meta, dict) else {}
    detail = meta.get("detail") if isinstance(meta.get("detail"), dict) else {}
    price = detail.get("price") if isinstance(detail.get("price"), dict) else {}
    found: dict[str, int] = {}
    for point in price.get("points") or []:
        if not isinstance(point, dict):
            continue
        label = point.get("label")
        value = point.get("value")
        if not isinstance(label, str) or not label or isinstance(value, bool):
            continue
        try:
            found[label] = int(value)
        except (TypeError, ValueError):
            continue
    points = list(found.items())
    current = price.get("current_text")
    if isinstance(current, str) and current.strip():
        return points, current.strip()
    if points:
        return points, f"{points[-1][1]:,}"
    if grade is not None and grade.price is not None:
        return points, f"{grade.price:,}"
    return points, None


@router.post("/datacenter/players/{spid}/watch")
def datacenter_player_watch(
    spid: int,
    strong: int = Query(ge=VIEW_MIN_STRONG, le=MAX_STRONG),
):
    try:
        if get_card(spid) is None and not list_player_grades(spid):
            raise HTTPException(status_code=404, detail="선수를 찾을 수 없습니다.")
        points, current = _stored_watch_price(spid, strong)
        now = datetime.now(timezone.utc)
        save_registered_price_watch(
            spid=spid,
            strong=strong,
            registered_at=now,
            next_run_at=now + PRICE_WATCH_INTERVAL,
            last_run_at=now,
            last_current_text=current,
            points=points,
            crawled_at=now,
            image_urls=[],
        )
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="PostgreSQL에 연결하지 못했습니다.") from exc
    return {"ok": True, "href": f"/datacenter/watches/{spid}?strong={strong}"}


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
    key = (spid, strong)
    cached = _forecast_cache.get(key)
    if cached is not None and cached[0] > time.monotonic():
        return cached[1]
    try:
        player = _forecast_subject(spid, strong)
    except SQLAlchemyError:
        logger.exception("선수 조회에 실패했습니다. spid=%s strong=%s", spid, strong)
        return _forecast_payload(hold_forecast())
    if player is None:
        raise HTTPException(status_code=404, detail="선수를 찾을 수 없습니다.")
    try:
        result = forecast_player(player, strong)
    except GeminiConfigError as exc:
        raise HTTPException(status_code=503, detail="예측 키 없음") from exc
    except GeminiQuotaError as exc:
        raise HTTPException(status_code=429, detail="한도 초과") from exc
    except GeminiBusyError as exc:
        raise HTTPException(status_code=503, detail="일시 혼잡") from exc
    except GeminiTimeoutError as exc:
        raise HTTPException(status_code=504, detail="응답 지연") from exc
    except GeminiRequestError as exc:
        raise HTTPException(status_code=502, detail="시세 예측 분류에 실패했습니다.") from exc
    # 근거 부족은 새 예측으로 남기지 않는다.
    if result.signal != HOLD:
        try:
            _save_forecast(spid, strong, result)
        except SQLAlchemyError:
            logger.exception("시세 예측 저장에 실패했습니다. spid=%s strong=%s", spid, strong)
    payload = _forecast_payload(result)
    _forecast_cache[key] = (time.monotonic() + _FORECAST_TTL, payload)
    return payload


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
                "explanation": factor.explanation,
                "impact": factor.impact,
                "source_quote": factor.source_quote,
                "breakdown": factor.breakdown,
            }
            for factor in result.factors
        ],
        datetime.now(timezone.utc),
        detail={
            "summary": result.summary,
            "risks": list(result.risks),
            **(result.context or {}),
        },
    )


def _forecast_payload(result: ForecastResult) -> dict:
    return {
        "signal": result.signal,
        "score": None if result.score is None else _ui_decimal(result.score),
        "up_factors": [_factor_payload(factor) for factor in result.up_factors],
        "down_factors": [_factor_payload(factor) for factor in result.down_factors],
        "band": signal_band(result.score),
        "summary": result.summary,
        "risks": list(result.risks),
        "price": (result.context or {}).get("price"),
        "judgments": (result.context or {}).get("judgments", []),
        "alerts": (result.context or {}).get("alerts", []),
    }


def _factor_payload(factor) -> dict:
    return {
        "rule_id": factor.rule_id,
        "label": RULE_LABELS.get(factor.rule_id, factor.rule_id),
        "evidence": factor.evidence,
        "source_label": factor.source_label,
        "score": _ui_decimal(factor.score),
        "explanation": factor.explanation,
        "impact": factor.impact,
        "source_quote": factor.source_quote,
        "formula": breakdown_text(factor.breakdown),
    }


@router.get("/datacenter/cards/{spid}")
def datacenter_card(
    spid: int,
    strong: int = Query(default=1, ge=VIEW_MIN_STRONG, le=MAX_STRONG),
):
    return RedirectResponse(f"/datacenter/players/{spid}?strong={strong}")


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


class SquadProductCard(BaseModel):
    name: str = Field(max_length=80)
    season: str = Field(max_length=32)
    strong: int = Field(ge=1, le=13)
    price: int | None = Field(default=None, gt=0, le=10**20)
    held: bool = False


class SquadProductGoal(BaseModel):
    cards: list[SquadProductCard] = Field(min_length=1, max_length=11)
    owned_bp: int = Field(default=0, ge=0, le=10**20)
    fc_budget: int | None = Field(default=None, ge=0, le=10**9)
    fallback_bp_per_fc: int = Field(default=80_000, ge=1, le=10**9)


@router.post("/datacenter/api/squad-products")
def squad_product_recommendations(goal: SquadProductGoal):
    try:
        catalog = official_catalog()
    except (httpx.HTTPError, ValueError):
        raise HTTPException(status_code=503, detail="공식 상점 정보를 불러오지 못했습니다. 잠시 후 다시 조회해 주세요.")
    return recommend_products([card.model_dump() for card in goal.cards], goal.owned_bp, goal.fc_budget, catalog, goal.fallback_bp_per_fc)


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


@router.get("/datacenter/watches", response_class=HTMLResponse)
def datacenter_watches(request: Request):
    try:
        rows = list_price_watches()
        judgments = _latest_judgments(list_price_judgments())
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
            watches=[
                _watch_view(row, judgments.get((row.spid, row.strong)))
                for row in rows
            ],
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


@router.get("/datacenter/judgments")
def datacenter_judgments():
    return RedirectResponse("/datacenter/watches")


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


def _ui_decimal(value: Decimal) -> str:
    number = value if isinstance(value, Decimal) else Decimal(str(value))
    text = format(number.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def _pct_text(value: Decimal | None) -> str:
    if value is None:
        return "-"
    return f"{_ui_decimal(value)}%"


def _latest_judgments(rows: list[PriceJudgmentRow]) -> dict[tuple[int, int], PriceJudgmentRow]:
    latest: dict[tuple[int, int], PriceJudgmentRow] = {}
    for row in rows:
        latest.setdefault((row.spid, row.strong), row)
    return latest


def _watch_view(row: PriceWatchRow, judgment: PriceJudgmentRow | None = None) -> dict:
    return {
        "name": row.name,
        "spid": row.spid,
        "strong": row.strong,
        "href": f"/datacenter/watches/{row.spid}?strong={row.strong}",
        "photo_url": _http_image(row.photo_url),
        "season": row.season or "",
        "season_badge": season_badge_url(row.card_meta, row.season),
        "last_current_text": row.last_current_text or "-",
        "verdict": "-" if judgment is None else judgment.verdict,
        "pct": "-" if judgment is None else _pct_text(judgment.pct),
        "judged_at": "-" if judgment is None else format_kst(judgment.judged_at),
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
    number = _ui_decimal(value)
    if value > 0 and not number.startswith("+"):
        number = f"+{number}"
    return f"{number}%"
