"""Data shown on the agent-first landing page."""

from datetime import datetime
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from app.datacenter.present import chart_price_points, price_point_anchor
from app.squad_agent import format_eok
from app.squad_value import weekly_squad_index

KST = ZoneInfo("Asia/Seoul")
ACTION_ORDER = {"보유 재검토": 0, "구매 검토": 1, "지금 검토": 1, "구매 관망": 2, "1~3일 관망": 2}
SOURCE_HOSTS = {"fconline.nexon.com", "m.fconline.nexon.com", "youtube.com", "www.youtube.com", "youtu.be"}


def _change(value) -> str:
    if value is None:
        return "비교 자료 없음"
    return f"{float(value):+.2f}%"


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


def _short(value: object, limit: int = 78) -> str:
    cleaned = " ".join(str(value or "").split())
    return cleaned if len(cleaned) <= limit else cleaned[:limit].rstrip() + "…"


def _price_story(card: dict) -> str:
    change = card.get("change_pct")
    if change is None:
        movement = "비교할 가격 기록은 아직 부족해요."
    elif change < 0:
        movement = f"최근 관측 구간에서 가격이 {abs(change):.2f}% 내려왔어요."
    elif change > 0:
        movement = f"최근 관측 구간에서 가격이 {change:.2f}% 올랐어요."
    else:
        movement = "최근 관측 구간에서 가격 변화가 거의 없어요."
    if card.get("verdict") == "지금 검토":
        return movement + " 현재가는 관측 범위의 낮은 쪽이에요."
    if card.get("verdict") == "1~3일 관망":
        return movement + " 지금은 가격이 오르는 중이거나 관측 범위의 높은 쪽이에요."
    return movement


def _story(card: dict) -> str:
    evidence = [item for item in (card.get("evidence") or []) if isinstance(item, dict)]
    creator = next((item for item in evidence if item.get("type") == "유튜버 의견"), None)
    notice = next((item for item in evidence if item.get("type") == "공식 공지"), None)
    price = _price_story(card)
    recommendation = card.get("recommendation") or card.get("verdict")
    directions = {item.get("direction") for item in evidence if item.get("type") == "유튜버 의견" and item.get("direction") in {"up", "down"}}
    if len(directions) > 1:
        return f"유튜버들의 의견이 서로 달라요. {price} 한쪽 말만 따라가기보다 원문과 다음 가격을 함께 확인해요."
    if creator:
        speaker = _short(creator.get("speaker") or str(creator.get("label") or "유튜버").split(" · ")[0], 30)
        quote = _short(creator.get("quote"), 65)
        said = f"{speaker}가 “{quote}”라고 말했어요." if quote else f"{speaker}의 관련 발언이 확인됐어요."
        if creator.get("direction") == "down":
            action = "보유 중인 선수라면 매물과 거래량을 보고 보유 여부를 다시 점검해요." if card.get("held") else "지금 바로 사기보다 다음 점검까지 기다려봐요."
        elif creator.get("direction") == "up" and recommendation == "구매 검토":
            action = "상승 의견과 낮은 가격 구간이 겹쳐서, 실제 매물을 확인할 타이밍이에요."
        elif creator.get("direction") == "up":
            action = "상승 의견은 있지만 지금 가격이 싼지는 확인되지 않아 조금 더 지켜봐요."
        else:
            action = "발언의 방향은 분명하지 않으니 가격과 원문을 함께 확인해요."
        return f"{said} {price} {action}"
    if notice:
        title = _short(notice.get("label"), 52)
        if card.get("verdict") == "1~3일 관망":
            return f"공식 공지 ‘{title}’에 이 선수의 이름이 나왔어요. {price} 공지 적용 대상과 시세 반응을 확인할 때까지 관망해요."
        return f"공식 공지 ‘{title}’에 이 선수의 이름이 나왔어요. {price} 공지가 가격을 올릴지 내릴지는 아직 몰라요. 원문부터 확인해요."
    if recommendation == "구매 검토":
        return f"{price} 직접 관련된 새 발언이나 공지는 없지만, 지금 매물을 확인해볼 만해요."
    if recommendation in {"구매 관망", "1~3일 관망", "가격 확인 후 관망"}:
        return f"{price} 급하게 사기보다 다음 점검에서 가격이 안정되는지 봐요."
    if card.get("held"):
        return f"{price} 보유 중인 선수에 직접 연결된 새 소식은 아직 없어요."
    return f"{price} 지금은 판단 근거가 부족해 다음 시세를 기다려요."


def _sources(card: dict) -> list[dict]:
    found = []
    for item in card.get("evidence") or []:
        if not isinstance(item, dict):
            continue
        url = item.get("url")
        try:
            parsed = urlsplit(url) if isinstance(url, str) else None
        except ValueError:
            parsed = None
        safe_url = url if parsed and parsed.scheme == "https" and parsed.hostname in SOURCE_HOSTS else None
        if item.get("type") == "유튜버 의견":
            speaker = _short(item.get("speaker") or str(item.get("label") or "유튜버").split(" · ")[0], 30)
            quote = _short(item.get("quote"), 85)
            label = f"{speaker}: “{quote}”" if quote else _short(item.get("label"), 90)
        else:
            label = _short(item.get("label"), 90)
        found.append({"type": item.get("type") or "관련 자료", "label": label, "url": safe_url, "scope": item.get("scope") or ""})
        if len(found) == 2:
            break
    return found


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
        selected.append({
            "name": card.get("name") or "선수",
            "season": card.get("season") or "-",
            "strong": card.get("strong") or "-",
            "photo_url": card.get("photo_url"),
            "change": _change(card.get("change_pct")),
            "trend": _trend(card.get("change_pct")),
            "recommendation": card.get("recommendation") or card.get("verdict") or "가격 확인",
            "story": _story(card),
            "sources": _sources(card),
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
        "team_index": weekly_squad_index(report),
        "market_chart": _chart(watches[0]) if watches else None,
        "watch_count": len(watches),
        "latest_moves": latest,
        "notices": [{"title": row.title, "url": row.source_url, "date": row.posted_at.astimezone(KST).strftime("%m.%d") if row.posted_at else "-"} for row in notices[:2]],
        "today": datetime.now(KST).strftime("%Y.%m.%d"),
    }
