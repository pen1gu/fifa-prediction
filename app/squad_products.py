"""Official sale products with explicitly labeled, third-party BP/FC estimates."""

import re
import threading
import time
from datetime import datetime
from urllib.parse import urljoin, urlparse
from zoneinfo import ZoneInfo

import httpx
from bs4 import BeautifulSoup

SHOP = "https://shop.fconline.nexon.com/"
PROBABILITY = "https://iteminfo.nexon.com/probability/fco"
EFFICIENCY_URL = "https://fc-info.com/products/fc"
_cache: tuple[float, dict] | None = None
_lock = threading.Lock()


def _text(node) -> str:
    return node.get_text(" ", strip=True) if node else ""


def _image_url(raw: str) -> str | None:
    url = urljoin(SHOP, raw)
    parsed = urlparse(url)
    if parsed.scheme == "https" and parsed.hostname in {"fco.dn.nexoncdn.co.kr", "ssl.nexon.com"}:
        return url
    return None


def _on_sale(period: str, now: datetime) -> bool:
    """The list also contains hidden items; honor explicit sales dates."""
    match = re.search(r"(\d{4})\.(\d{2})\.(\d{2})(?:\([^)]*\))?\s*(\d{2}):(\d{2})\s*~\s*(?:(\d{4})\.)?(\d{2})\.(\d{2})(?:\([^)]*\))?\s*(\d{2}):(\d{2})", period)
    if not match:
        return True  # Open-ended products are listed by the official shop itself.
    year, month, day, hour, minute = map(int, match.group(1, 2, 3, 4, 5))
    end_month, end_day, end_hour, end_minute = map(int, match.group(7, 8, 9, 10))
    end_year = int(match[6]) if match[6] else year + ((end_month, end_day) < (month, day))
    try:
        start = datetime(year, month, day, hour, minute, tzinfo=now.tzinfo)
        end = datetime(end_year, end_month, end_day, end_hour, end_minute, tzinfo=now.tzinfo)
    except ValueError:
        return False
    return start <= now < end


def parse_shop_products(html: str) -> list[dict]:
    products = []
    seen = set()
    for node in BeautifulSoup(html, "html.parser").select("li:has(.product-inner)"):
        inner = node.select_one(".product-inner")
        link = inner.select_one('a[href*="/Shop/View?strPid="]')
        match = re.fullmatch(r"/Shop/View\?strPid=(\d+)", link.get("href", "") if link else "")
        name = _text(inner.select_one(".text"))
        price = re.fullmatch(r"([\d,]+)\s*FC", _text(inner.select_one(".price")))
        if not match or not price or not name or match[1] in seen:
            continue
        seen.add(match[1])
        components = node.select(".component")
        rewards = _text(components[-1].select_one(".system")) if len(components) > 1 else ""
        # Only a product explicitly sold as a fixed BP card is guaranteed here.
        fixed = re.fullmatch(r"BP 카드\s*([\d,]+)\s*(억|만)?", name)
        guaranteed = int(fixed[1].replace(",", "")) * {"억": 100_000_000, "만": 10_000, None: 1}[fixed[2]] if fixed else None
        image = inner.select_one(".thumb img")
        limit_text = _text(inner.select_one(".state.limit"))
        limit = re.search(r"(\d+)회", limit_text)
        products.append({
            "id": match[1], "name": name, "price_fc": int(price[1].replace(",", "")),
            "image_url": _image_url(image.get("src", "")) if image else None,
            "url": urljoin(SHOP, link["href"]), "period": _text(inner.select_one(".date")),
            "limit_text": limit_text, "limit": int(limit[1]) if limit else None,
            "rewards": rewards, "guaranteed_bp": guaranteed,
        })
    return products


def parse_efficiency_rates(html: str) -> dict[str, dict]:
    rates = {}
    for row in BeautifulSoup(html, "html.parser").select("tr"):
        cells = row.select("td")
        link = row.select_one('a[href^="/products/"]')
        matched = re.fullmatch(r"/products/(\d+)", link.get("href", "") if link else "")
        if not matched or len(cells) != 6:
            continue
        try:
            price = int(_text(cells[3]).replace(",", ""))
            rate = int(_text(cells[4]).replace(",", ""))
        except ValueError:
            continue
        if price > 0 and 0 < rate <= 10**9:
            rates[matched[1]] = {"price_fc": price, "bp_per_fc": rate,
                                 "source_url": "https://fc-info.com" + link["href"]}
    return rates


def official_catalog() -> dict:
    global _cache
    with _lock:
        if _cache and time.monotonic() < _cache[0]:
            return _cache[1]
        with httpx.Client(timeout=12, follow_redirects=True) as client:
            response = client.get(SHOP + "Shop/List", params={"n1TabType": 1, "n1OrderType": 1, "n1PageNo": 1, "strSType": "[]"})
            response.raise_for_status()
            rates = {}
            try:
                efficiency = client.get(EFFICIENCY_URL)
                efficiency.raise_for_status()
                rates = parse_efficiency_rates(efficiency.text)
            except httpx.HTTPError:
                pass  # Missing secondary data uses a visible, editable assumption.
        products = parse_shop_products(response.text)
        if not products:
            raise ValueError("공식 상품 목록을 읽지 못했습니다.")
        result = {"products": products, "rates": rates, "checked_at": datetime.now(ZoneInfo("Asia/Seoul")).strftime("%Y-%m-%d %H:%M"), "source_url": SHOP, "probability_url": PROBABILITY}
        _cache = (time.monotonic() + 600, result)
        return result


def recommend_products(cards: list[dict], owned_bp: int, fc_budget: int | None, catalog: dict, fallback_bp_per_fc: int = 80_000) -> dict:
    needed = [card for card in cards if not card.get("held")]
    known = all(card.get("price") is not None for card in needed)
    target = sum(card.get("price") or 0 for card in needed)
    shortage = max(0, target - owned_bp) if known else None
    candidates = []
    if shortage != 0:
        for product in catalog["products"]:
            if not _on_sale(product["period"], datetime.now(ZoneInfo("Asia/Seoul"))):
                continue
            if product["price_fc"] <= 0 or (fc_budget is not None and product["price_fc"] > fc_budget):
                continue
            text = product["name"] + " " + product["rewards"]
            matched = [card for card in needed if card["season"] != "-" and re.search(r"(?<![A-Za-z0-9])" + re.escape(card["season"]) + r"(?![A-Za-z0-9])", text)]
            # Match the main package's advertised enhancement range, separately from season.
            grade_match = re.search(r"(\d+)(?:\s*[~～]\s*(\d+))?강", product["name"])
            matching_grades = [c for c in matched if grade_match and int(grade_match[1]) <= c["strong"] <= int(grade_match[2] or grade_match[1])]
            fixed = product["guaranteed_bp"]
            rate = catalog.get("rates", {}).get(product["id"])
            if rate and rate["price_fc"] != product["price_fc"]:
                rate = None  # A changed FC price invalidates a cached third-party quote.
            bp_pack = "BP" in product["name"]
            if not fixed and not matched and not bp_pack and not rate and not re.search(r"선수팩|Top Price|설탕", product["name"]):
                continue
            bp_per_fc = fixed / product["price_fc"] if fixed else rate["bp_per_fc"] if rate else fallback_bp_per_fc
            unit_bp = fixed or int(product["price_fc"] * bp_per_fc)
            count = 1
            if shortage:
                count = min((shortage + unit_bp - 1) // unit_bp, product["limit"] or 999)
                if fc_budget is not None:
                    count = min(count, fc_budget // product["price_fc"])
            if count < 1:
                continue
            # A tiny fixed BP card is not useful funding for a billion-BP squad.
            if fixed and shortage and fixed * count < shortage * 0.01:
                continue
            item = dict(product, quantity=count, total_fc=product["price_fc"] * count,
                        total_guaranteed_bp=fixed * count if fixed else None,
                        expected_bp=unit_bp, total_expected_bp=unit_bp * count, bp_per_fc=bp_per_fc,
                        estimate_kind="fixed" if fixed else "reference" if rate else "assumption",
                        estimate_source_url=rate["source_url"] if rate and not fixed else None,
                        matched_players=[c["name"] + " " + str(c["strong"]) + "강" for c in matched],
                        grade_match=bool(matching_grades))
            if fixed:
                item["reason"] = "공식 고정 BP 보상 기준 · 구매 한도 내 필요 수량"
            elif matching_grades:
                item["reason"] = "스쿼드 선수의 시즌·강화 범위와 일치하는 상품"
            elif matched:
                item["reason"] = "스쿼드 선수의 시즌을 포함한 상품 · 강화 범위는 상세 확인"
            else:
                item["reason"] = "부족 BP를 채우기 위한 기대 BP 기준 상품"
            item["remaining_bp"] = max(0, shortage - unit_bp * count) if shortage is not None else None
            item["covers_shortage"] = shortage is not None and unit_bp * count >= shortage
            candidates.append(item)
    combination = _funding_combination(candidates, shortage, fc_budget)
    # Cheapest candidate that covers the target; otherwise most BP within budget.
    candidates.sort(key=lambda p: (not p["covers_shortage"], p["total_fc"] if p["covers_shortage"] else -p["total_expected_bp"], -p["bp_per_fc"]))
    return {"target_bp": target, "shortage_bp": shortage, "complete_prices": known,
            "needed_count": len(needed), "products": candidates[:3],
            "combination": combination, "fallback_bp_per_fc": fallback_bp_per_fc,
            "checked_at": catalog["checked_at"], "source_url": SHOP, "probability_url": PROBABILITY,
            "efficiency_source_url": EFFICIENCY_URL}


def _funding_combination(products: list[dict], shortage: int | None, fc_budget: int | None) -> dict | None:
    """Bounded FC-cost DP: cheapest covering combination, or best affordable partial."""
    from math import gcd
    from functools import reduce

    if not products or shortage is None or shortage <= 0:
        return None
    step = reduce(gcd, (p["price_fc"] for p in products))
    covering = [p["total_fc"] for p in products if p["covers_shortage"]]
    requested = min(covering) if covering else fc_budget if fc_budget is not None else sum(p["total_fc"] for p in products)
    if fc_budget is not None:
        requested = min(requested, fc_budget)
    # Keep interactive responses bounded, and disclose a capped search.
    cap = min(requested, 500_000)
    size = cap // step
    amounts = [-1] * (size + 1)
    plans = [None] * (size + 1)
    amounts[0] = 0
    for index, product in enumerate(products):
        limit = min(product["limit"] or 999, (shortage + product["expected_bp"] - 1) // product["expected_bp"], cap // product["price_fc"])
        chunk = 1
        while limit:
            count = min(chunk, limit)
            cost = product["price_fc"] * count // step
            value = product["expected_bp"] * count
            for budget in range(size, cost - 1, -1):
                if amounts[budget - cost] >= 0 and amounts[budget - cost] + value > amounts[budget]:
                    amounts[budget] = amounts[budget - cost] + value
                    plans[budget] = (index, count, plans[budget - cost])
            limit -= count
            chunk *= 2
    chosen = next((i for i, value in enumerate(amounts) if value >= shortage), None)
    if chosen is None:
        chosen = max(range(len(amounts)), key=lambda i: (amounts[i], -i))
    if chosen == 0:
        return None
    counts = {}
    node = plans[chosen]
    while node:
        index, count, node = node
        counts[index] = counts.get(index, 0) + count
    items = [{"name": products[i]["name"], "quantity": count, "price_fc": products[i]["price_fc"],
              "image_url": products[i]["image_url"], "url": products[i]["url"],
              "expected_bp": products[i]["expected_bp"] * count,
              "estimate_kind": products[i]["estimate_kind"], "bp_per_fc": products[i]["bp_per_fc"],
              "estimate_source_url": products[i]["estimate_source_url"]} for i, count in counts.items()]
    return {"items": items, "total_fc": chosen * step, "expected_bp": amounts[chosen],
            "remaining_bp": max(0, shortage - amounts[chosen]), "covers_shortage": amounts[chosen] >= shortage,
            "search_capped": cap < requested, "search_fc_limit": cap}
