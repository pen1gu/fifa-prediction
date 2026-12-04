"""Data shown on the agent-first landing page."""

from datetime import datetime
from zoneinfo import ZoneInfo

from app.datacenter.present import chart_price_points, price_point_anchor
from app.squad_agent import format_eok

KST = ZoneInfo("Asia/Seoul")
ACTION_ORDER = {"보유 재검토": 0, "구매 검토": 1, "지금 검토": 1, "구매 관망": 2, "1~3일 관망": 2}


def _change(value) -> str:
    if value is None:
        return "비교 자료 없음"
    return f"{float(value):+.1f}%"


def _trend(value) -> str:
    if value is None:
        return "neutral"
    return "up" if float(value) > 0 else "down" if float(value) < 0 else "neutral"


def _price(value: int) -> tuple[str, str]:
    if value >= 100_000_000:
        return format_eok(value), "억 BP"
    if value >= 10_000:
        return f"{value / 10_000:,.2f}".rstrip("0").rstrip("."), "만 BP"
    return f"{value:,}", "BP"


def _chart(watch) -> dict | None:
    if not watch or len(watch.points) < 2:
        return None
    anchor = price_point_anchor(watch.points, watch.last_run_at, watch.registered_at)
    anchor_date = anchor.astimezone(KST).date() if anchor.tzinfo else anchor.date()
    ordered = chart_price_points(watch.points, anchor_date)[-18:]
    if len(ordered) < 2:
        return None
    values = [point["value"] for point in ordered]
    low, high = min(values), max(values)
    spread = high - low or 1
    points = [(round(i * 520 / (len(values) - 1), 1), round(146 - (value - low) * 122 / spread, 1)) for i, value in enumerate(values)]
    line = " ".join(f"{x},{y}" for x, y in points)
    change = (values[-1] - values[0]) / values[0] * 100 if values[0] else None
    price, unit = _price(values[-1])
    return {
        "name": watch.name,
        "strong": watch.strong,
        "href": f"/datacenter/watches/{watch.spid}?strong={watch.strong}",
        "line": line,
        "area": f"0,156 {line} 520,156",
        "first_label": ordered[0]["label"],
        "last_label": ordered[-1]["label"],
        "latest_price": price,
        "latest_unit": unit,
        "change": _change(change),
        "trend": _trend(change),
        "observations": len(ordered),
        "collected_at": anchor.astimezone(KST).strftime("%Y.%m.%d") if anchor.tzinfo else anchor.strftime("%Y.%m.%d"),
    }


def build_home(plan, watches: list, judgments: list, notices: list, token: str | None) -> dict:
    report = plan.report if plan else None
    cards = list(report.get("cards", [])) if isinstance(report, dict) else []
    cards.sort(key=lambda item: (ACTION_ORDER.get(item.get("recommendation"), 3), -abs(item.get("change_pct") or 0)))
    selected = []
    for card in cards[:5]:
        reason = card.get("recommendation_reason") or card.get("reason") or "최근 가격과 관련 자료를 다시 확인해 주세요."
        price_reason = card.get("reason") if card.get("recommendation_reason") and card.get("reason") != card.get("recommendation_reason") else None
        evidence = next((item for item in card.get("evidence", []) if isinstance(item, dict)), None)
        selected.append({
            "name": card.get("name") or "선수",
            "season": card.get("season") or "-",
            "strong": card.get("strong") or "-",
            "photo_url": card.get("photo_url"),
            "change": _change(card.get("change_pct")),
            "trend": _trend(card.get("change_pct")),
            "recommendation": card.get("recommendation") or card.get("verdict") or "가격 확인",
            "reason": reason,
            "price_reason": price_reason,
            "evidence": f"{evidence.get('type', '관련 자료')} · {evidence.get('label', '')}" if evidence else None,
            "held": bool(card.get("held")),
        })
    squad = None
    if report:
        squad = {
            "name": report.get("name") or "내 스쿼드",
            "formation": report.get("formation") or "-",
            "status": report.get("status") or "점검 중",
            "summary": report.get("summary") or "시세를 확인하고 있습니다.",
            "total": format_eok(report.get("total_price") or 0),
            "budget": format_eok(report["budget_bp"]) if report.get("budget_bp") else None,
            "budget_status": report.get("budget_status") or "미설정",
            "checked_at": report.get("checked_at") or "-",
            "next_check_at": report.get("next_check_at") or "-",
            "buy_count": report.get("recommended_buy_count") or 0,
            "wait_count": sum(card.get("recommendation") in ("구매 관망", "1~3일 관망") for card in cards),
            "held_count": sum(bool(card.get("held")) for card in cards),
            "up_count": sum((card.get("change_pct") or 0) > 0 for card in cards),
            "down_count": sum((card.get("change_pct") or 0) < 0 for card in cards),
            "cards": selected,
            "href": f"/datacenter/squad-purchase/agent/{token}",
            "alert": (report.get("alerts") or [None])[-1],
        }
    latest = []
    seen = set()
    for row in judgments:
        key = (row.spid, row.strong)
        if key in seen:
            continue
        seen.add(key)
        latest.append({"name": row.name, "strong": row.strong, "change": _change(row.pct), "trend": _trend(row.pct), "date": row.judged_at.astimezone(KST).strftime("%m.%d") if row.judged_at.tzinfo else row.judged_at.strftime("%m.%d"), "href": f"/datacenter/players/{row.spid}?strong={row.strong}"})
        if len(latest) == 3:
            break
    return {
        "squad": squad,
        "market_chart": _chart(watches[0]) if watches else None,
        "watch_count": len(watches),
        "latest_moves": latest,
        "notices": [{"title": row.title, "url": row.source_url, "date": row.posted_at.astimezone(KST).strftime("%m.%d") if row.posted_at else "-"} for row in notices[:2]],
        "today": datetime.now(KST).strftime("%Y.%m.%d"),
    }
