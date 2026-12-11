"""Goal-driven squad purchase checks and explainable on-site alerts."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from uuid import uuid4
from zoneinfo import ZoneInfo

from app.datacenter.media import CHANNEL_NAMES
from app.db import (
    get_squad_agent_plan,
    list_due_squad_agent_plans,
    list_notices,
    list_talk_quotes,
    save_squad_agent_plan,
    update_squad_agent_plan,
)
from app.squad_purchase import SquadPurchaseError, analyze_squad, fetch_squad, parse_feed_id
from app.squad_value import merge_squad_history

KST = ZoneInfo("Asia/Seoul")
BP_PER_EOK = 100_000_000
ALERT_RECOMMENDATIONS = {"구매 검토", "보유 재검토", "구매 관망"}


def format_eok(value: int | None, *, digits: int = 2, grouping: bool = True) -> str:
    if value is None:
        return "-"
    amount = Decimal(value) / BP_PER_EOK
    formatted = f"{amount:{',' if grouping else ''}.{digits}f}"
    return formatted.rstrip("0").rstrip(".") if "." in formatted else formatted


def parse_goal(budget_text: str, deadline_text: str, *, today: date | None = None) -> tuple[int | None, date | None]:
    today = today or datetime.now(KST).date()
    budget = None
    if budget_text.strip():
        try:
            amount_eok = Decimal(budget_text.replace(",", "").strip())
        except InvalidOperation as exc:
            raise SquadPurchaseError("예산은 억 BP 숫자로 입력해 주세요. 예: 100") from exc
        amount_bp = amount_eok * BP_PER_EOK
        if not amount_eok.is_finite() or not 0 < amount_eok <= 10**10 or amount_bp != amount_bp.to_integral_value():
            raise SquadPurchaseError("예산은 0보다 크고 소수점 8자리 이하인 억 BP 숫자로 입력해 주세요.")
        budget = int(amount_bp)
    deadline = None
    if deadline_text.strip():
        try:
            deadline = date.fromisoformat(deadline_text.strip())
        except ValueError as exc:
            raise SquadPurchaseError("구매 기한은 날짜 형식으로 입력해 주세요.") from exc
        if not today <= deadline <= today + timedelta(days=30):
            raise SquadPurchaseError("구매 기한은 오늘부터 30일 이내로 설정해 주세요.")
    return budget, deadline


def _evidence(card, notices, quotes, now: datetime, creator_filter: str | None) -> list[dict]:
    found = []
    cutoff = now - timedelta(days=7)
    name = card.name.strip()
    if len(name) < 2:
        return found
    for notice in notices:
        posted = getattr(notice, "posted_at", None)
        if not isinstance(posted, datetime):
            continue
        if posted.tzinfo is None:
            posted = posted.replace(tzinfo=timezone.utc)
        if posted < cutoff:
            continue
        text = (notice.title or "") + " " + (notice.body or "")
        if name in text:
            scope = "선수·시즌 일치" if card.season and card.season in text else "선수명 일치 · 시즌 미확인"
            found.append({"key": "notice:" + notice.source_url, "type": "공식 공지", "label": notice.title, "url": notice.source_url, "direction": None, "scope": scope})
            if len(found) == 3:
                return found
    for quote in quotes:
        spoken = getattr(quote, "spoken_on", None)
        if spoken is None or spoken < cutoff.astimezone(KST).date():
            continue
        if creator_filter and getattr(quote, "channel_code", None) != creator_filter:
            continue
        text = (quote.subject or "") + " " + (quote.quote or "")
        if name in text:
            scope = "선수·시즌 일치" if card.season and card.season in text else "선수명 일치 · 시즌 미확인"
            found.append({"key": "video:" + quote.video_url + ":" + str(getattr(quote, "start_sec", 0)), "type": "유튜버 의견", "label": quote.channel_name + " · " + (quote.video_title or "영상"), "speaker": quote.channel_name, "quote": " ".join((quote.quote or "").split())[:160], "url": quote.video_url, "direction": quote.direction if quote.direction in {"up", "down"} else None, "scope": scope})
            if len(found) == 3:
                break
    return found


def _recommendation(held: bool, price_verdict: str, evidence: list[dict]) -> tuple[str, str]:
    directions = {item["direction"] for item in evidence if item["type"] == "유튜버 의견" and item["direction"]}
    if len(directions) > 1:
        return "의견 엇갈림", "최근 발언의 방향이 달라 원문과 가격을 함께 확인해 주세요."
    if held:
        if "down" in directions:
            return "보유 재검토", "최근 하락 의견이 확인됐습니다. 매도 여부는 현재 매물과 함께 판단하세요."
        if "up" in directions:
            return "보유 유지 검토", "최근 상승 의견이 확인됐습니다. 추가 구매는 가격 구간을 따로 확인하세요."
        if any(item["type"] == "공식 공지" for item in evidence):
            return "공지 확인", "관련 공식 공지가 있습니다. 적용 대상과 기간을 원문에서 확인하세요."
        return "보유 점검", "최근 직접 관련된 새 발언이나 공지가 없습니다."
    if "down" in directions:
        return "구매 관망", "최근 하락 의견이 확인돼 다음 가격 점검을 기다립니다."
    if "up" in directions:
        if price_verdict == "지금 검토":
            return "구매 검토", "최근 상승 의견과 낮은 가격 구간이 함께 확인됐습니다. 실제 매물을 확인하세요."
        return "가격 확인 후 관망", "상승 의견은 있지만 현재 가격이 낮은 구간이라는 근거는 부족합니다."
    if any(item["type"] == "공식 공지" for item in evidence):
        return "공지 확인", "관련 공식 공지가 있습니다. 시세 영향은 원문 확인 후 판단하세요."
    if price_verdict == "지금 검토":
        return "구매 검토", "최근 가격이 낮은 구간입니다. 실제 매물과 거래량을 확인하세요."
    return price_verdict, "최근 가격 흐름을 기준으로 판단했습니다."


def build_report(result: dict, budget_bp: int | None, deadline: date | None, notices: list, quotes: list, *, now: datetime, previous: dict | None = None) -> tuple[dict, datetime | None]:
    cards = []
    previous_cards = {str(item["spid"]) + ":" + str(item["strong"]): item for item in (previous or {}).get("cards", [])}
    owned_keys = set((previous or {}).get("owned_keys", []))
    creator_filter = (previous or {}).get("creator_filter") or None
    alerts = list((previous or {}).get("alerts", []))[-8:]
    alert_events = list((previous or {}).get("alert_events", []))[-8:]

    def add_alert(message: str) -> None:
        alerts.append(message)
        alert_events.append({"id": uuid4().hex, "message": message})

    for card in result["cards"]:
        key = f"{card.spid}:{card.strong}"
        held = key in owned_keys
        evidence = _evidence(card, notices, quotes, now, creator_filter)
        recommendation, recommendation_reason = _recommendation(held, card.verdict, evidence)
        item = {"spid": card.spid, "name": card.name, "season": card.season, "role": card.role, "strong": card.strong, "price": card.price, "photo_url": getattr(card, "photo_url", None), "verdict": card.verdict, "reason": card.reason, "change_pct": card.change_pct, "held": held, "recommendation": recommendation, "recommendation_reason": recommendation_reason, "evidence": evidence}
        for field, default in (("price_points", []), ("grade_prices", []), ("salary", None), ("ovr", None)):
            item[field] = getattr(card, field, default)
        cards.append(item)
        old = previous_cards.get(key, {})
        old_evidence = {source["key"] for source in old.get("evidence", []) if "key" in source}
        for source in evidence:
            if source["key"] not in old_evidence:
                add_alert(f"{card.name} {card.strong}강 관련 {source['type']}이 확인됐습니다: {source['label']}")
        if previous and recommendation in ALERT_RECOMMENDATIONS and old.get("recommendation") != recommendation:
            add_alert(f"{card.name} {card.strong}강: {recommendation} · {recommendation_reason}")
    total = result["total_price"]
    priced_count = result["priced_count"]
    budget_status = "미설정" if budget_bp is None else "확인 불가" if priced_count != len(cards) else "예산 이내" if total <= budget_bp else "예산 초과"
    if previous and budget_status == "예산 이내" and previous.get("budget_status") == "예산 초과":
        add_alert("스쿼드 기준가 합계가 설정한 예산 이내로 내려왔습니다.")
    local_now = now.astimezone(KST)
    if deadline and local_now.date() > deadline:
        next_check = None
        status = "기한 종료"
    else:
        interval = timedelta(hours=6) if deadline and deadline <= local_now.date() + timedelta(days=1) else timedelta(days=1)
        next_check = now + interval
        status = "재확인 예정"
    if budget_status == "예산 초과":
        summary = "현재 기준가 합계가 예산을 넘습니다. 관망 대상을 다시 확인하거나 스쿼드 구성을 조정해 보세요."
    elif budget_status == "확인 불가":
        summary = "일부 선수의 가격을 확인하지 못해 예산 충족 여부를 판단할 수 없습니다."
    elif result["wait_count"]:
        summary = f"{result['wait_count']}명의 가격이 높은 구간입니다. 다음 점검에서 다시 비교합니다."
    elif result["buy_count"]:
        summary = f"{result['buy_count']}명이 낮은 가격 구간입니다. 실제 매물과 거래량을 확인해 보세요."
    else:
        summary = "지금은 구매 판단을 뒷받침할 시세 근거가 부족합니다. 다음 점검을 기다려 주세요."
    report = {"name": result["name"], "formation": result["formation"], "cards": cards, "total_price": total, "priced_count": priced_count, "buy_count": result["buy_count"], "wait_count": result["wait_count"], "recommended_buy_count": sum(item["recommendation"] == "구매 검토" for item in cards), "review_hold_count": sum(item["recommendation"] == "보유 재검토" for item in cards), "budget_bp": budget_bp, "budget_status": budget_status, "deadline": deadline.isoformat() if deadline else None, "checked_at": local_now.strftime("%Y-%m-%d %H:%M"), "next_check_at": next_check.astimezone(KST).strftime("%Y-%m-%d %H:%M") if next_check else None, "status": status, "summary": summary, "owned_keys": sorted(owned_keys), "creator_filter": creator_filter, "alerts": alerts[-10:], "alert_events": alert_events[-10:]}
    report["value_history"] = merge_squad_history(result, previous, today=local_now.date())
    return report, next_check


def _check(feed_id: str, budget_bp: int | None, deadline: date | None, previous: dict | None = None) -> tuple[dict, datetime, datetime | None]:
    now = datetime.now(timezone.utc)
    result = analyze_squad(fetch_squad(feed_id))
    try:
        notices = list_notices()
        quotes = list_talk_quotes()
    except Exception:
        notices, quotes = [], []
    report, next_check = build_report(result, budget_bp, deadline, notices, quotes, now=now, previous=previous)
    return report, now, next_check


def start_plan(feed_id: str, budget_bp: int | None, deadline: date | None) -> str:
    feed_id = parse_feed_id(feed_id)
    report, checked_at, next_check = _check(feed_id, budget_bp, deadline)
    token = uuid4().hex
    save_squad_agent_plan(token, feed_id, budget_bp, deadline, report, checked_at, next_check)
    return token


def refresh_plan(token: str) -> None:
    plan = get_squad_agent_plan(token)
    if plan is None:
        raise LookupError("구매 계획을 찾지 못했습니다.")
    report, checked_at, next_check = _check(plan.feed_id, plan.budget_bp, plan.deadline, plan.report)
    update_squad_agent_plan(token, report, checked_at, next_check)


def set_plan_preferences(token: str, held_keys: list[str], creator_filter: str) -> None:
    plan = get_squad_agent_plan(token)
    if plan is None:
        raise LookupError("구매 계획을 찾지 못했습니다.")
    allowed = {f"{card['spid']}:{card['strong']}" for card in plan.report.get("cards", [])}
    selected = set(held_keys)
    if len(held_keys) > 11 or not selected <= allowed:
        raise SquadPurchaseError("보유 선수 선택을 다시 확인해 주세요.")
    if creator_filter and creator_filter not in CHANNEL_NAMES:
        raise SquadPurchaseError("선택한 유튜버를 찾지 못했습니다.")
    report = dict(plan.report)
    report["owned_keys"] = sorted(selected)
    report["creator_filter"] = creator_filter or None
    for card in report.get("cards", []):
        card["held"] = f"{card['spid']}:{card['strong']}" in selected
    update_squad_agent_plan(token, report, plan.checked_at, datetime.now(timezone.utc))
    refresh_plan(token)


def run_due_plans(now: datetime | None = None) -> tuple[int, int]:
    due = list_due_squad_agent_plans(now or datetime.now(timezone.utc))
    succeeded = 0
    for token in due:
        try:
            refresh_plan(token)
        except Exception:
            continue
        succeeded += 1
    return len(due), succeeded
