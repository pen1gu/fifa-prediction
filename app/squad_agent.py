"""Goal-driven squad purchase checks and explainable on-site alerts."""

from datetime import date, datetime, timedelta, timezone
from uuid import uuid4
from zoneinfo import ZoneInfo

from app.db import (
    get_squad_agent_plan,
    list_due_squad_agent_plans,
    list_notices,
    list_talk_quotes,
    save_squad_agent_plan,
    update_squad_agent_plan,
)
from app.squad_purchase import SquadPurchaseError, analyze_squad, fetch_squad, parse_feed_id

KST = ZoneInfo("Asia/Seoul")


def parse_goal(budget_text: str, deadline_text: str, *, today: date | None = None) -> tuple[int | None, date | None]:
    today = today or datetime.now(KST).date()
    budget = None
    if budget_text.strip():
        try:
            budget = int(budget_text.replace(",", "").strip())
        except ValueError as exc:
            raise SquadPurchaseError("예산은 BP 숫자로 입력해 주세요.") from exc
        if not 0 < budget <= 10**18:
            raise SquadPurchaseError("예산은 1~1,000,000,000,000,000,000 BP 사이로 입력해 주세요.")
    deadline = None
    if deadline_text.strip():
        try:
            deadline = date.fromisoformat(deadline_text.strip())
        except ValueError as exc:
            raise SquadPurchaseError("구매 기한은 날짜 형식으로 입력해 주세요.") from exc
        if not today <= deadline <= today + timedelta(days=30):
            raise SquadPurchaseError("구매 기한은 오늘부터 30일 이내로 설정해 주세요.")
    return budget, deadline


def _evidence(card, notices, quotes, now: datetime) -> list[dict]:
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
        if name in (notice.title or "") or name in (notice.body or ""):
            found.append({"type": "공식 공지", "label": notice.title, "url": notice.source_url})
            if len(found) == 2:
                return found
    for quote in quotes:
        spoken = getattr(quote, "spoken_on", None)
        if spoken is None or spoken < cutoff.astimezone(KST).date():
            continue
        if name in (quote.subject or "") or name in (quote.quote or ""):
            found.append({"type": "유튜버 의견", "label": quote.channel_name + " · " + quote.video_title, "url": quote.video_url})
            if len(found) == 2:
                break
    return found


def build_report(result: dict, budget_bp: int | None, deadline: date | None, notices: list, quotes: list, *, now: datetime, previous: dict | None = None) -> tuple[dict, datetime | None]:
    cards = []
    previous_verdicts = {str(item["spid"]) + ":" + str(item["strong"]): item["verdict"] for item in (previous or {}).get("cards", [])}
    alerts = list((previous or {}).get("alerts", []))[-8:]
    for card in result["cards"]:
        key = f"{card.spid}:{card.strong}"
        item = {"spid": card.spid, "name": card.name, "season": card.season, "role": card.role, "strong": card.strong, "price": card.price, "verdict": card.verdict, "reason": card.reason, "change_pct": card.change_pct, "evidence": _evidence(card, notices, quotes, now)}
        cards.append(item)
        if previous and card.verdict == "지금 검토" and previous_verdicts.get(key) != "지금 검토":
            message = f"{card.name} {card.strong}강이 지금 검토 대상으로 바뀌었습니다."
            if message not in alerts:
                alerts.append(message)
    total = result["total_price"]
    priced_count = result["priced_count"]
    budget_status = "미설정" if budget_bp is None else "확인 불가" if priced_count != len(cards) else "예산 이내" if total <= budget_bp else "예산 초과"
    if previous and budget_status == "예산 이내" and previous.get("budget_status") == "예산 초과":
        alerts.append("스쿼드 기준가 합계가 설정한 예산 이내로 내려왔습니다.")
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
    report = {"name": result["name"], "formation": result["formation"], "cards": cards, "total_price": total, "priced_count": priced_count, "buy_count": result["buy_count"], "wait_count": result["wait_count"], "budget_bp": budget_bp, "budget_status": budget_status, "deadline": deadline.isoformat() if deadline else None, "checked_at": local_now.strftime("%Y-%m-%d %H:%M"), "next_check_at": next_check.astimezone(KST).strftime("%Y-%m-%d %H:%M") if next_check else None, "status": status, "summary": summary, "alerts": alerts[-10:]}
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
