"""Public Squad Maker feed lookup and conservative purchase timing."""

import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx

from app.crawler import CrawlError, PLAYERS_ACTION_CDN_BASE, fetch_player_price, parse_player_price
from app.squad_value import official_squad_history

FEED_URL = "https://fconline.nexon.com/squadmakerapi/SquadMakerFeedProc"
FEED_ID = re.compile(r"[A-Za-z0-9]{8,32}\Z")


class SquadPurchaseError(Exception):
    pass


@dataclass(frozen=True)
class PurchaseCard:
    spid: int
    name: str
    season: str
    role: str
    strong: int
    price: int | None
    photo_url: str | None
    verdict: str
    reason: str
    change_pct: float | None
    price_points: list[dict] = field(default_factory=list)
    grade_prices: list[dict] = field(default_factory=list)
    salary: int | None = None
    ovr: int | None = None


def parse_feed_id(value: str) -> str:
    feed_id = value.strip()
    if not FEED_ID.fullmatch(feed_id):
        raise SquadPurchaseError("피드 ID는 영문·숫자 8~32자로 입력해 주세요.")
    return feed_id


def fetch_squad(feed_id: str) -> dict:
    feed_id = parse_feed_id(feed_id)
    try:
        response = httpx.post(
            FEED_URL,
            json={"strFeedId": feed_id, "strMethod": "feedinfo"},
            headers={"Referer": "https://fconline.nexon.com/SquadMaker", "User-Agent": "Mozilla/5.0"},
            timeout=15.0,
        )
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise SquadPurchaseError("넥슨 스쿼드 정보를 불러오지 못했습니다. 잠시 후 다시 시도해 주세요.") from exc
    if payload.get("ResultCode") != 1:
        raise SquadPurchaseError("해당 피드 ID의 공개 스쿼드를 찾지 못했습니다.")
    info = (payload.get("ResultData") or {}).get("SquadInfo")
    if not isinstance(info, dict) or not isinstance(info.get("players"), list):
        raise SquadPurchaseError("스쿼드 선수 정보를 읽지 못했습니다.")
    return info


def _number(value: object) -> int | None:
    try:
        number = int(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _player(card: dict) -> dict | None:
    # state 1 is a starting player in the official Squad Maker response.
    if card.get("state") != 1:
        return None
    spid = _number(card.get("spid"))
    strong = _number(card.get("buildUp"))
    if spid is None or strong is None or strong > 13:
        return None
    return {
        "spid": spid,
        "name": str(card.get("name") or "선수"),
        "season": str(card.get("season") or "-"),
        "role": str(card.get("role") or "-"),
        "strong": strong,
        "price": _number(card.get("price")),
        "photo_url": _player_image_url(card),
        "salary": _number(card.get("pay")),
        "ovr": _number(card.get("ovr")),
        "grade_prices": [
            {"strong": grade, "price": price}
            for grade, raw in enumerate(card.get("eachPrice") or [])
            if 1 <= grade <= 13 and (price := _number(raw)) is not None
        ],
    }


def _player_image_url(card: dict) -> str | None:
    for key in ("thumb", "thumb_custom"):
        raw = card.get(key)
        if not isinstance(raw, str):
            continue
        path = raw.split("?", 1)[0].lstrip("/")
        if re.fullmatch(r"playersAction(?:High)?/p[0-9]+(?:_[0-9]+)?\.png", path):
            return PLAYERS_ACTION_CDN_BASE + path
    return None


def judge_purchase(price: int | None, points: list[dict]) -> tuple[str, str, float | None]:
    values = [p.get("value") for p in points if isinstance(p, dict)]
    values = [v for v in values if type(v) is int and v > 0]
    if price is None or price <= 0 or len(values) < 5:
        return "판단 보류", "비교할 최근 시세가 부족합니다.", None
    recent = values[-7:]
    previous = recent[0]
    change = (recent[-1] - previous) / previous * 100
    low, high = min(recent), max(recent)
    position = (price - low) / (high - low) if high > low else 0.5
    if change <= -5 and position <= 0.4:
        return "지금 검토", "최근 하락했고 관측 구간의 낮은 가격대입니다.", round(change, 1)
    if change >= 5 or position >= 0.8:
        return "1~3일 관망", "최근 상승했거나 관측 구간의 높은 가격대입니다.", round(change, 1)
    return "가격 확인", "최근 가격대가 중간 수준입니다. 매물과 거래량을 확인하세요.", round(change, 1)


def recent_price_points(points: list[dict], *, today: date | None = None) -> list[dict]:
    """Order official month/day observations across year boundaries; never fill gaps."""
    today = today or datetime.now(ZoneInfo("Asia/Seoul")).date()
    dated = {}
    for point in points:
        if not isinstance(point, dict) or type(point.get("value")) is not int or point["value"] <= 0:
            continue
        label = str(point.get("label", ""))
        try:
            if re.fullmatch(r"\d{1,2}\.\d{1,2}", label):
                month, day = map(int, label.split("."))
                year = today.year - ((month, day) > (today.month, today.day))
                observed = date(year, month, day)
            else:
                observed = date.fromisoformat(label)
        except ValueError:
            continue
        if today - timedelta(days=29) <= observed <= today:
            dated[observed] = {"label": observed.isoformat(), "value": point["value"]}
    return [dated[key] for key in sorted(dated)]


def _analyze_card(card: dict) -> PurchaseCard:
    points = []
    try:
        points = parse_player_price(fetch_player_price(card["spid"], card["strong"]))["points"]
    except (CrawlError, KeyError, ValueError):
        pass
    history = recent_price_points(points)
    verdict, reason, change = judge_purchase(card["price"], history)
    return PurchaseCard(**card, verdict=verdict, reason=reason, change_pct=change, price_points=history)


def analyze_squad(info: dict) -> dict:
    players = [_player(item) for item in info["players"] if isinstance(item, dict)]
    starters = [item for item in players if item is not None][:11]
    with ThreadPoolExecutor(max_workers=4) as pool:
        cards = list(pool.map(_analyze_card, starters))
    priced = [card.price for card in cards if card.price is not None]
    return {
        "name": str(info.get("squadName") or "내 스쿼드"),
        "formation": str(info.get("formation") or "-"),
        "cards": cards,
        "total_price": sum(priced),
        "priced_count": len(priced),
        "buy_count": sum(card.verdict == "지금 검토" for card in cards),
        "wait_count": sum(card.verdict == "1~3일 관망" for card in cards),
        "value_history": official_squad_history(info, sum(priced) if len(priced) == len(cards) and cards else None),
    }
