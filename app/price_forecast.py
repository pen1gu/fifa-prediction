import json
import re
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from zoneinfo import ZoneInfo

from sqlalchemy.exc import SQLAlchemyError

from app.crawler import CrawlError, fetch_player_price, parse_player_price
from app.db import (
    list_forecasts,
    list_notices,
    list_price_alerts_for,
    list_price_judgments_for,
    list_talk_events,
    list_talk_quotes,
)
from app.forecast_rules import (
    BASE_SCORES,
    ForecastFactor,
    ForecastResult,
    add_factor,
    decimal_text,
    hold_forecast,
    score_events,
)
from app.gemini_client import classify_events

_KST = ZoneInfo("Asia/Seoul")
_NOTICE_LOOKBACK = timedelta(days=7)
_MATERIAL_LIMIT = 3000
_QUOTE_SUMMARY_LIMIT = 80
_NOTICE_SUMMARY_LIMIT = 300
_SUMMARY_SEGMENT_LIMIT = 110
_SUMMARY_MIN_SEGMENT = 8
_SUMMARY_JOIN = " / "
_SUMMARY_SPLIT = re.compile(r"(?<=[.!?])\s+|\s*[■※▶◆●•·∙]\s*|\s+-\s+")
_SUMMARY_SKIP = re.compile(r"안녕하세요|감사합니다|많은 관심|GM\s.*입니다")
_SUMMARY_KEYWORDS = re.compile(
    r"EVO|클래스|\d{2}[A-Z]{2,}|시즌|패키지|선수팩|상점|판매|기간|일정|지급|보상|이적시장|기준가"
    r"|즉시 구매|특성|\d+강|확률|페이백|BP|\d{1,2}/\d{1,2}|\d{4}\.\d{1,2}\.\d{1,2}"
)
_PRICE_POINT_LIMIT = 30
_PACK_TEXT_WINDOW = 48
_PACK_SEASON_SCORE = Decimal("-12")
_PACK_KEYWORDS = ("패키지", "선수팩")
_SEASON_MARK = " ("

_RULE_MEANINGS = {
    "N-001": "성능 상향",
    "N-002": "성능 하향",
    "N-003": "유리한 메타",
    "N-004": "불리한 메타",
    "N-005": "시즌 공급 종료",
    "N-006": "상위 시즌 출시",
    "N-007": "팀컬러 등 활용 가치 증가",
    "N-008": "활용 가치 감소",
    "N-009": "일반 점검",
    "E-001": "시즌 팩 대량 공급",
    "E-002": "시즌 팩 공급 감소",
    "E-003": "강화 재료 수요 증가",
    "E-004": "강화 재료 대량 공급",
    "E-005": "BP 지급으로 구매력 증가",
    "E-006": "고강화 카드 대량 공급",
    "E-007": "이벤트로 특정 선수 수요 증가",
    "E-008": "거래 제한·이적시장 정책 변경. 점수는 엔진이 0으로 두므로 분류만 한다.",
    "E-010": "빠칭코·크리스탈 상점 선수 공급(일시 하락)",
    "E-011": "BP가 주가 되는 패키지(금고) 신규 출시(상승)",
    "E-012": "BP 없이 선수팩이 주가 되는 패키지 신규 출시(하락)",
    "E-013": "신규 클래스·EVO·신규 특성 출시로 수요가 대상 카드로 옮겨감(대상 밖 하락)",
    "C-001": "강력 추천",
    "C-002": "긍정",
    "C-003": "성능 소개",
    "C-004": "부정",
    "C-005": "구매 비추천",
    "C-006": "대체 선수 추천",
    "C-007": "가성비 강조",
    "C-008": "단순 언급",
    "A-001": "사용률 증가",
    "A-002": "사용률 감소",
    "A-003": "경기 성과 개선",
    "A-004": "경기 성과 악화",
    "A-005": "상위 랭커 사용률 증가",
    "A-006": "상위 랭커 사용률 감소. 사용률은 직접 수요가 아니다.",
}


def build_prompt(context: dict) -> str:
    rule_lines = "\n".join(f"- {rule_id}: {_RULE_MEANINGS[rule_id]}" for rule_id in BASE_SCORES)
    material = json.dumps(_fit_material(context), ensure_ascii=False)
    return f"""너는 FC 온라인 선수 시세의 방향을 점수로 매기지 않는다. 공지, 이벤트, 유튜버 발언을 허용된 rule_id로만 분류한다. 점수를 계산하지 말고, 최종 신호를 정하지 마라. score와 signal은 출력하지 마라.

분류 원칙:
- 수요가 늘거나 공급이 줄면 상승 방향의 규칙이고, 수요가 줄거나 공급이 늘면 하락 방향의 규칙이다.
- 수요와 공급이 같이 늘거나 같이 줄면 해당하는 규칙을 각각 따로 분류한다. 합산하지 마라.
- 분류 축은 성능, 메타, 시즌 공급, 카드 공급, 강화 이벤트, BP·구매력, 크리에이터 평가, 사용률, 대체 선수다.
- 사용률은 직접 수요가 아니다. 사용률과 랭커 증감은 A 규칙으로만 분류한다.
- 사용률·랭커 증감 시계열이 없으면 A-001부터 A-006을 만들지 마라. 현재값 하나, 최고값, 최저값은 증감 시계열이 아니다.
- 선수, 시즌, 강화를 특정할 수 없으면 그 항목을 빼거나 relevance를 none으로 둬라. 단, E-010부터 E-013은 아래 시장 공급 규칙을 따른다.
- 확인되지 않은 출처, 루머, 커뮤니티 글은 항목으로 만들지 마라. source_tier에 community와 unknown을 쓰지 마라.
- 방향 없이 이름만 나온 단순 언급은 C-008이다.
- prices는 이 선수·강화의 최근 일별 시세(BP)다. 방향을 읽는 맥락이며, 가격 숫자 하나로 규칙을 만들지 말고 공지·이벤트와 맞을 때만 기존 rule_id의 보조 근거로 써라.
- 빠칭코나 크리스탈 상점이 공지나 talk_events에 나오면 선수가 시장에 풀린다. E-010이다.
- 금고는 BP가 주 보상인 패키지(BP 패키지, BP 상자, BP 카드)다. 새 패키지의 주 보상이 BP면 E-011, BP 없이 선수팩이 주면 E-012다.
- 신규 클래스, EVO, 신규 특성 상향이 나오면 수요가 대상 카드로 옮겨간다. 이 선수의 시즌이 대상이거나 재료면 E-007(direct), 아니면 E-013이다.
- E-010부터 E-013은 시장 전체 공급 사건이다. 이 선수의 시즌을 직접 말하면 relevance는 direct, 아니면 market이다. 이 네 규칙에는 none을 쓰지 마라. market은 이 네 규칙에만 쓴다.
- 팀컬러·비교 선수는 공지·발언과 맞을 때 N-007, N-008, C-006 근거로 쓸 수 있다.
- 공지에 interpretation이 있으면 기간과 패키지는 그 해석을 본문보다 우선한다. 해석에 없는 규칙을 만들지 마라.
- 공지의 summary는 본문 내용을 줄인 것이다. 본문에 없는 내용을 만들지 마라.
- 시세 판정, 시세 알림, 이벤트 지수(index_from/index_to/index_pct), 과거 예측은 맥락이며 그 자체로 새 규칙을 만들지 마라.
- 같은 사건은 같은 incident_key를 써라.
- observed_at, valid_until, effective_at은 ISO 8601(날짜만 써도 된다)이거나 null이다. 시간대가 없으면 한국 시각으로 읽는다.
- 광고나 협찬이면 is_ad를 true로 둬라.

허용 rule_id:
{rule_lines}

허용 source_tier: official, api, famous_creator, general_creator
허용 influence: very_high, high, normal, low
허용 relevance: direct, same_player_season, other_season, similar, market, none

공식 공지는 official, API 원문은 api, 잘 알려진 유튜버는 famous_creator, 그 밖 확인된 크리에이터는 general_creator다.
direct는 이 선수·이 시즌·이 강화, same_player_season은 같은 선수와 시즌이되 강화가 불분명한 경우, other_season은 같은 선수의 다른 시즌, similar는 대체에 가까운 다른 선수, market은 시장 전체 공급 사건, none은 특정할 수 없는 경우다.

출력은 events 배열과 summary, risks다. events 각 항목의 필드는 rule_id, incident_key, source_tier, influence, relevance, observed_at, valid_until, effective_at, is_ad, evidence, source_label, explanation, impact, source_quote다.
evidence는 근거가 된 문장이고, source_label은 공지 제목이나 채널 이름이다.
explanation은 이 규칙을 이 선수·시즌·강화에 왜 적용했는지 한국어 2~4문장으로 풀어 쓴다. 공지의 기간, 패키지, 대상 시즌 같은 구체 사실을 쓰고, prices에 시세 흐름이 있으면 그 흐름과 연결해라.
impact는 시세가 어떤 경로(수요 증가, 공급 증가 등)로 어느 방향에 영향을 받는지 한국어 한 문장이다. 점수와 신호는 쓰지 마라.
source_quote는 자료에 있는 원문 문구를 그대로 짧게 옮긴 것이다. 자료에 없으면 빈 문자열이다. 지어내지 마라.
summary는 이 선수·강화의 시세 근거를 자료 안에서만 정리한 한국어 3~5문장이다. 점수, 신호 이름, 상승·하락 단정 표현을 쓰지 마라.
risks는 결과가 틀릴 수 있는 불확실한 점이나 뒤집을 수 있는 요인을 한국어 문장 2~4개로 쓴다.

자료:
{material}
"""


def forecast_player(player: dict, strong: int, *, now: datetime | None = None) -> ForecastResult:
    moment = now if now is not None else datetime.now(timezone.utc)
    name = _label(player, "name")
    season = _label(player, "season")
    if not name or not season:
        return hold_forecast()
    try:
        notices = _recent_notices(list_notices(), moment)
        quotes = list_talk_quotes()
        talk_events = list_talk_events()
        spid = _spid(player)
        if spid is None:
            judgments = []
            alerts = []
            past_forecasts = []
        else:
            judgments = list_price_judgments_for(spid, strong)
            alerts = list_price_alerts_for(spid, strong)
            past_forecasts = list_forecasts(spid, strong)
    except SQLAlchemyError:
        # 공지·발언·시세 맥락을 읽지 못하면 분류하지 않고 판단을 보류한다.
        return hold_forecast()
    context = _context(
        player,
        strong,
        notices,
        quotes,
        talk_events,
        judgments,
        alerts,
        past_forecasts,
        moment,
    )
    context["prices"] = _price_material(player, strong)
    classified = classify_events(build_prompt(context))
    analysis = getattr(classified, "analysis", None)
    result = score_events(classified, player_name=name, season=season, now=moment)
    # 최근 1주 판매 패키지에 요청 시즌이 있으면 공급 증가로 -12를 더한다.
    factor = _pack_season_factor(notices, season)
    if factor is not None:
        result = add_factor(result, factor)
    return _with_detail(result, context, analysis if isinstance(analysis, dict) else {})


_DETAIL_ROWS = 3


def _with_detail(result: ForecastResult, context: dict, analysis: dict) -> ForecastResult:
    # 점수는 건드리지 않고, 사용자에게 보여 줄 풀어쓴 근거만 붙인다.
    if not result.factors and not analysis:
        return result
    summary = analysis.get("summary")
    risks = analysis.get("risks")
    detail = {
        "price": _price_summary(context.get("prices")),
        "judgments": _head(context.get("price_judgments")),
        "alerts": _head(context.get("price_alerts")),
    }
    return replace(
        result,
        summary=summary if isinstance(summary, str) else "",
        risks=tuple(item for item in risks if isinstance(item, str)) if isinstance(risks, list) else (),
        context=detail,
    )


def _head(rows: object) -> list:
    return list(rows)[:_DETAIL_ROWS] if isinstance(rows, list) else []


def _percent_text(change: int, base: int) -> str | None:
    if base <= 0:
        return None
    value = (Decimal(change) * 100 / Decimal(base)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return format(value, "f")


def _price_summary(prices: object) -> dict:
    # 이미 받아 둔 일별 시세에서 현재가, 기간 등락, 최고·최저를 계산한다. Gemini 숫자는 쓰지 않는다.
    rows = [
        item
        for item in (prices if isinstance(prices, list) else [])
        if isinstance(item, dict) and isinstance(item.get("bp"), int) and isinstance(item.get("date"), str)
    ]
    if not rows:
        return {"count": 0}
    first, last = rows[0], rows[-1]
    high = max(rows, key=lambda item: item["bp"])
    low = min(rows, key=lambda item: item["bp"])
    summary: dict = {
        "count": len(rows),
        "from": first["date"],
        "to": last["date"],
        "start": first["bp"],
        "current": last["bp"],
        "change_pct": _percent_text(last["bp"] - first["bp"], first["bp"]),
        "high": high["bp"],
        "high_date": high["date"],
        "low": low["bp"],
        "low_date": low["date"],
        "last_step_pct": None,
    }
    if len(rows) >= 2:
        summary["last_step_pct"] = _percent_text(last["bp"] - rows[-2]["bp"], rows[-2]["bp"])
    return summary



def _price_material(player: dict, strong: int) -> list[dict]:
    # 데이터센터 시세 그래프를 바로 읽고, 실패하면 저장된 시세를 쓴다.
    points: object = player.get("price_points")
    spid = _spid(player)
    if spid is not None:
        try:
            points = parse_player_price(fetch_player_price(spid, strong))["points"]
        except CrawlError:
            pass
    rows = []
    for point in points if isinstance(points, list) else []:
        if isinstance(point, dict) and isinstance(point.get("label"), str) and _int_number(point.get("value")) is not None:
            rows.append({"date": point["label"], "bp": _int_number(point["value"])})
    return rows[-_PRICE_POINT_LIMIT:]


def _label(player: dict, key: str) -> str:
    value = player.get(key)
    if not isinstance(value, str):
        return ""
    return value.strip()


def _spid(player: dict) -> int | None:
    value = player.get("spid")
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _context(
    player: dict,
    strong: int,
    notices,
    quotes,
    talk_events,
    judgments,
    alerts,
    past_forecasts,
    now: datetime | None,
) -> dict:
    return {
        "player": _player_material(player, strong),
        "notices": [_notice_material(row) for row in notices],
        "talk_quotes": [_quote_material(row) for row in _recent_quotes(quotes, now)],
        "talk_events": [_event_material(row) for row in _recent_events(talk_events, now)],
        "price_judgments": [_judgment_material(row) for row in judgments],
        "price_alerts": [_alert_material(row) for row in alerts],
        "past_forecasts": [_forecast_material(row) for row in past_forecasts],
    }


def _fit_material(context: dict) -> dict:
    # 비교 시즌과 스탯만 앞에서 빼 자료 JSON을 3000자 이하로 맞춘다.
    if _material_length(context) <= _MATERIAL_LIMIT:
        return context
    fitted = dict(context)
    source = context.get("player")
    player = dict(source) if isinstance(source, dict) else {}
    fitted["player"] = player
    raw_compare = player.get("compare")
    raw_abilities = player.get("abilities")
    compare = list(raw_compare) if isinstance(raw_compare, list) else []
    abilities = dict(raw_abilities) if isinstance(raw_abilities, dict) else {}
    player["compare"] = compare
    player["abilities"] = abilities
    while _material_length(fitted) > _MATERIAL_LIMIT:
        if compare:
            del compare[0]
            continue
        if abilities:
            del abilities[next(iter(abilities))]
            continue
        break
    if not compare:
        player.pop("compare", None)
    if not abilities:
        player.pop("abilities", None)
    return fitted


def _material_length(context: dict) -> int:
    return len(json.dumps(context, ensure_ascii=False))


def _player_material(player: dict, strong: int) -> dict:
    material: dict = {
        "name": _label(player, "name"),
        "season": _label(player, "season"),
        "strong": strong,
    }
    ovr = _profile_ovr(player)
    if ovr is not None:
        material["ovr"] = ovr
    abilities = _ability_numbers(player.get("abilities"))
    if abilities:
        material["abilities"] = abilities
    positions = _position_numbers(player.get("position_ovr"))
    if positions:
        material["position_ovr"] = positions
    colors = _team_color_names(player.get("team_colors"))
    if colors:
        material["team_colors"] = colors
    seasons = _compare_seasons(player.get("compare"))
    if seasons:
        material["compare"] = seasons
    return material


def _profile_ovr(player: dict) -> int | None:
    profile = player.get("profile")
    if not isinstance(profile, dict):
        return None
    return _int_number(profile.get("ovr"))


def _ability_numbers(value: object) -> dict[str, int]:
    found: dict[str, int] = {}
    _collect_ability_numbers(value, found)
    return found


def _collect_ability_numbers(value: object, found: dict[str, int]) -> None:
    if isinstance(value, list):
        for item in value:
            _collect_ability_numbers(item, found)
        return
    if not isinstance(value, dict):
        return
    stats = value.get("stats")
    if isinstance(stats, list):
        for item in stats:
            _collect_named_number(item, found)
        return
    if "name" in value and "value" in value:
        _collect_named_number(value, found)
        return
    for key, item in value.items():
        number = _int_number(item)
        if isinstance(key, str) and number is not None:
            _put_ability(found, key, number)
            continue
        _collect_ability_numbers(item, found)


def _collect_named_number(item: object, found: dict[str, int]) -> None:
    if not isinstance(item, dict):
        return
    name = item.get("name")
    if not isinstance(name, str):
        return
    number = _int_number(item.get("value"))
    if number is None:
        return
    _put_ability(found, name, number)


def _put_ability(found: dict[str, int], name: str, number: int) -> None:
    label = name.strip()
    if label and label not in found:
        found[label] = number


def _position_numbers(value: object) -> list[dict]:
    if not isinstance(value, list):
        return []
    rows = []
    for item in value:
        if not isinstance(item, dict):
            continue
        pos = item.get("pos")
        if not isinstance(pos, str) or pos.strip() == "":
            continue
        ovr = _int_number(item.get("ovr"))
        if ovr is None:
            continue
        rows.append({"pos": pos.strip(), "ovr": ovr})
    return rows


def _team_color_names(value: object) -> list[str]:
    names: list[str] = []
    seen: set[str] = set()
    for name in _iter_color_names(value):
        if name in seen:
            continue
        seen.add(name)
        names.append(name)
    return names


def _iter_color_names(value: object):
    if isinstance(value, str):
        text = value.strip()
        if text:
            yield text
        return
    if isinstance(value, list):
        for item in value:
            yield from _iter_color_names(item)
        return
    if not isinstance(value, dict):
        return
    name = value.get("name")
    if isinstance(name, str) and name.strip():
        yield name.strip()
        return
    for item in value.values():
        yield from _iter_color_names(item)


def _compare_seasons(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    seasons: list[str] = []
    seen: set[str] = set()
    for item in value:
        code = _compare_season_code(item)
        if code == "" or code in seen:
            continue
        seen.add(code)
        seasons.append(code)
    return seasons


def _compare_season_code(item: object) -> str:
    if isinstance(item, str):
        raw = item
    elif isinstance(item, dict):
        raw = item.get("season")
        if not isinstance(raw, str):
            return ""
    else:
        return ""
    return _season_code(raw).strip()


def _notice_material(row) -> dict:
    interpretation = getattr(row, "interpretation", None)
    periods: list = []
    items: list = []
    if isinstance(interpretation, dict):
        raw_periods = interpretation.get("periods")
        raw_items = interpretation.get("items")
        if isinstance(raw_periods, list):
            periods = _plain(raw_periods)
        if isinstance(raw_items, list):
            items = _plain(raw_items)
    return {
        "title": row.title,
        "posted_at": _plain(row.posted_at),
        "summary": _notice_summary(row, interpretation),
        "interpretation": {"periods": periods, "items": items},
    }


def _notice_summary(row, interpretation: object) -> str:
    # 해석의 summary가 있으면 그것을, 없으면 본문에서 시장에 관련된 문장만 골라 짧게 만든다.
    if isinstance(interpretation, dict):
        stored = interpretation.get("summary")
        if isinstance(stored, str) and stored.strip() != "":
            return _clip(" ".join(stored.split()), _NOTICE_SUMMARY_LIMIT)
    body = getattr(row, "body", None)
    if not isinstance(body, str):
        return ""
    return _extract_summary(body)


def _extract_summary(body: str) -> str:
    text = " ".join(body.split())
    text = re.sub(r"\s+([.,!?)\]%])", r"\1", text)
    text = re.sub(r"([(\[])\s+", r"\1", text)
    text = re.sub(r"(\d)\s+(년|월|일|강|시|분|초|종|명|회|개|판|점|화)", r"\1\2", text)
    segments: list[str] = []
    for piece in _SUMMARY_SPLIT.split(text):
        piece = piece.strip(" .,:;")
        if len(piece) < _SUMMARY_MIN_SEGMENT or _SUMMARY_SKIP.search(piece) or piece in segments:
            continue
        segments.append(_clip(piece, _SUMMARY_SEGMENT_LIMIT))
    ranked = sorted(
        range(len(segments)),
        key=lambda index: (-min(len(_SUMMARY_KEYWORDS.findall(segments[index])), 5), index),
    )
    chosen: list[int] = []
    used = 0
    for index in ranked:
        cost = len(segments[index]) + (len(_SUMMARY_JOIN) if chosen else 0)
        if used + cost > _NOTICE_SUMMARY_LIMIT:
            continue
        chosen.append(index)
        used += cost
    return _SUMMARY_JOIN.join(segments[index] for index in sorted(chosen))


def _clip(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


def _quote_material(row) -> dict:
    return {
        "spoken_on": row.spoken_on.isoformat(),
        "channel_name": row.channel_name,
        "direction": row.direction,
        "subject": row.subject,
        "summary": _quote_summary(row.quote),
    }


def _quote_summary(quote: object) -> str:
    if not isinstance(quote, str):
        return ""
    text = " ".join(quote.split())
    if len(text) <= _QUOTE_SUMMARY_LIMIT:
        return text
    return text[:_QUOTE_SUMMARY_LIMIT] + "…"


def _event_material(row) -> dict:
    return {
        "event_on": _plain(row.event_on),
        "index_from": _plain(row.index_from),
        "index_to": _plain(row.index_to),
        "index_pct": _short_number(row.index_pct),
        "title": row.title,
    }


def _judgment_material(row) -> dict:
    return {
        "judged_at": _plain(row.judged_at),
        "verdict": row.verdict,
        "previous_value": row.previous_value,
        "current_value": row.current_value,
        "pct": _short_number(row.pct),
    }


def _alert_material(row) -> dict:
    return {
        "created_at": _plain(row.created_at),
        "direction": row.direction,
        "label": row.label,
    }


def _forecast_material(row) -> dict:
    return {
        "created_at": _plain(row.created_at),
        "signal": row.signal,
        "score": _short_number(row.score),
    }


def _recent_quotes(quotes, now: datetime | None) -> list:
    # 한국 날짜 기준 7일 전부터 그날까지. 시간대 없는 now는 발언을 넣지 않는다.
    end = _absolute_utc(now)
    if end is None:
        return []
    end_day = end.astimezone(_KST).date()
    begin_day = end_day - timedelta(days=_NOTICE_LOOKBACK.days)
    recent = []
    for row in quotes:
        spoken = getattr(row, "spoken_on", None)
        if type(spoken) is not date or not begin_day <= spoken <= end_day:
            continue
        recent.append(row)
    return recent


def _recent_events(events, now: datetime | None) -> list:
    # 발언과 같은 한국 날짜 기준 7일 전부터 그날까지. 날짜 없는 이벤트는 기간을 알 수 없어 뺀다.
    end = _absolute_utc(now)
    if end is None:
        return []
    end_day = end.astimezone(_KST).date()
    begin_day = end_day - timedelta(days=_NOTICE_LOOKBACK.days)
    recent = []
    for row in events:
        day = getattr(row, "event_on", None)
        if type(day) is not date or not begin_day <= day <= end_day:
            continue
        recent.append(row)
    return recent


def _recent_notices(notices, now: datetime) -> list:
    # SQLite는 시간대를 떼고 저장하므로 시간대 없는 posted_at은 크롤러가 쓴 KST 시각으로 읽는다.
    end = _absolute_utc(now)
    if end is None:
        return list(notices)
    begin = end - _NOTICE_LOOKBACK
    recent = []
    for row in notices:
        posted = _posted_utc(getattr(row, "posted_at", None))
        if posted is not None and begin <= posted <= end:
            recent.append(row)
    return recent


def _posted_utc(value: object) -> datetime | None:
    if isinstance(value, datetime) and value.tzinfo is None:
        return value.replace(tzinfo=_KST).astimezone(timezone.utc)
    return _absolute_utc(value)


def _absolute_utc(value: object) -> datetime | None:
    if not isinstance(value, datetime):
        return None
    if value.tzinfo is None or value.tzinfo.utcoffset(value) is None:
        return None
    return value.astimezone(timezone.utc)


def _pack_season_factor(notices, season: str) -> ForecastFactor | None:
    code = _season_code(season)
    if code.strip() == "":
        return None
    matched = [row for row in notices if _notice_sells_season(row, code)]
    if not matched:
        return None
    chosen = max(matched, key=lambda row: row.posted_at)
    return ForecastFactor(
        rule_id="E-009",
        evidence=f"판매 패키지에 {code}가 포함되어 공급이 늘 수 있습니다.",
        source_label=chosen.title,
        score=_PACK_SEASON_SCORE,
        incident_key="pack-season",
        explanation=(
            f"최근 1주 안에 올라온 판매 패키지·선수팩 구성에 {code} 시즌이 들어 있습니다. "
            "패키지가 팔리면 이 시즌 카드가 시장에 더 풀릴 수 있어 공급 증가 쪽으로 반영했습니다."
        ),
        impact="공급이 늘어 시세에 하락 압력이 생길 수 있습니다.",
        breakdown={"fixed": decimal_text(_PACK_SEASON_SCORE)},
    )


def _season_code(season: str) -> str:
    if _SEASON_MARK in season:
        return season.split(_SEASON_MARK, 1)[0]
    return season.strip()


def _notice_sells_season(notice, code: str) -> bool:
    if _items_have_season(getattr(notice, "interpretation", None), code):
        return True
    return _body_has_pack_season(getattr(notice, "body", None), code)


def _items_have_season(interpretation: object, code: str) -> bool:
    if not isinstance(interpretation, dict):
        return False
    items = interpretation.get("items")
    if not isinstance(items, list):
        return False
    for item in items:
        if not isinstance(item, dict):
            continue
        for key in ("name", "reward"):
            value = item.get(key)
            if isinstance(value, str) and _has_season_token(value, code):
                return True
    return False


def _body_has_pack_season(body: object, code: str) -> bool:
    # 토큰 경계는 원문에서 보고, 48글자는 공백을 뺀 거리로 센다.
    if not isinstance(body, str):
        return False
    collapsed, origin_to_collapsed = _collapse_whitespace(body)
    token_spans = _collapsed_token_spans(body, code, origin_to_collapsed)
    if not token_spans:
        return False
    for keyword in _PACK_KEYWORDS:
        cursor = 0
        while True:
            found = collapsed.find(keyword, cursor)
            if found < 0:
                break
            window_start = found - _PACK_TEXT_WINDOW
            if any(start >= window_start and end <= found for start, end in token_spans):
                return True
            cursor = found + len(keyword)
    return False


def _collapse_whitespace(text: str) -> tuple[str, dict[int, int]]:
    chars: list[str] = []
    origin_to_collapsed: dict[int, int] = {}
    for index, char in enumerate(text):
        if char.isspace():
            continue
        origin_to_collapsed[index] = len(chars)
        chars.append(char)
    return "".join(chars), origin_to_collapsed


def _collapsed_token_spans(
    text: str,
    code: str,
    origin_to_collapsed: dict[int, int],
) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for match in _season_token(code).finditer(text):
        start = origin_to_collapsed.get(match.start())
        end = origin_to_collapsed.get(match.end() - 1)
        if start is None or end is None:
            continue
        spans.append((start, end + 1))
    return spans


def _has_season_token(text: str, code: str) -> bool:
    if code.strip() == "":
        return False
    return _season_token(code).search(text) is not None


def _season_token(code: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![A-Za-z0-9]){re.escape(code)}(?![A-Za-z0-9])")


def _int_number(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and re.fullmatch(r"-?\d+", value.strip()):
        return int(value.strip())
    if isinstance(value, Decimal) and value == value.to_integral_value():
        return int(value)
    return None


def _short_number(value: object) -> int | str | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, Decimal):
        text = format(value, "f")
    elif isinstance(value, float):
        text = format(value, "f")
    elif isinstance(value, str):
        text = value.strip()
    else:
        return None
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    if text in {"", "-0"}:
        return 0
    if re.fullmatch(r"-?\d+", text):
        return int(text)
    if re.fullmatch(r"-?\d+\.\d+", text):
        return text
    return None


def _plain(value):
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value
