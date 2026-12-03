import json
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy.exc import SQLAlchemyError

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
    hold_forecast,
    score_events,
)
from app.gemini_client import classify_events

_NOTICE_LOOKBACK = timedelta(days=7)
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
    material = json.dumps(context, ensure_ascii=False)
    return f"""너는 FC 온라인 선수 시세의 방향을 점수로 매기지 않는다. 공지, 이벤트, 유튜버 발언을 허용된 rule_id로만 분류한다. 점수를 계산하지 말고, 최종 신호를 정하지 마라. score와 signal은 출력하지 마라.

분류 원칙:
- 수요가 늘거나 공급이 줄면 상승 방향의 규칙이고, 수요가 줄거나 공급이 늘면 하락 방향의 규칙이다.
- 수요와 공급이 같이 늘거나 같이 줄면 해당하는 규칙을 각각 따로 분류한다. 합산하지 마라.
- 분류 축은 성능, 메타, 시즌 공급, 카드 공급, 강화 이벤트, BP·구매력, 크리에이터 평가, 사용률, 대체 선수다.
- 사용률은 직접 수요가 아니다. 사용률과 랭커 증감은 A 규칙으로만 분류한다.
- 사용률·랭커 증감 시계열이 없으면 A-001부터 A-006을 만들지 마라. 현재값 하나, 최고값, 최저값은 증감 시계열이 아니다.
- 선수, 시즌, 강화를 특정할 수 없으면 그 항목을 빼거나 relevance를 none으로 둬라.
- 확인되지 않은 출처, 루머, 커뮤니티 글은 항목으로 만들지 마라. source_tier에 community와 unknown을 쓰지 마라.
- 방향 없이 이름만 나온 단순 언급은 C-008이다.
- 가격 숫자 자체로 규칙을 만들지 마라. price_history는 검증용 맥락이고 점수의 근거가 아니다.
- 팀컬러·비교 선수는 공지·발언과 맞을 때 N-007, N-008, C-006 근거로 쓸 수 있다.
- 공지에 interpretation이 있으면 기간과 패키지는 그 해석을 본문보다 우선한다. 해석에 없는 규칙을 만들지 마라.
- 시세 판정, 시세 알림, 이벤트 지수(index_from/index_to/index_pct), 과거 예측은 맥락이며 그 자체로 새 규칙을 만들지 마라.
- 같은 사건은 같은 incident_key를 써라.
- observed_at, valid_until, effective_at은 시간대가 있는 ISO 8601이거나 null이다.
- 광고나 협찬이면 is_ad를 true로 둬라.

허용 rule_id:
{rule_lines}

허용 source_tier: official, api, famous_creator, general_creator
허용 influence: very_high, high, normal, low
허용 relevance: direct, same_player_season, other_season, similar, none

공식 공지는 official, API 원문은 api, 잘 알려진 유튜버는 famous_creator, 그 밖 확인된 크리에이터는 general_creator다.
direct는 이 선수·이 시즌·이 강화, same_player_season은 같은 선수와 시즌이되 강화가 불분명한 경우, other_season은 같은 선수의 다른 시즌, similar는 대체에 가까운 다른 선수, none은 특정할 수 없는 경우다.

출력은 events 배열뿐이다. 각 항목의 필드는 rule_id, incident_key, source_tier, influence, relevance, observed_at, valid_until, effective_at, is_ad, evidence, source_label이다.
evidence는 근거가 된 문장이고, source_label은 공지 제목이나 채널 이름이다.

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
    classified = classify_events(
        build_prompt(
            _context(player, strong, notices, quotes, talk_events, judgments, alerts, past_forecasts)
        )
    )
    result = score_events(classified, player_name=name, season=season, now=moment)
    # 최근 1주 판매 패키지에 요청 시즌이 있으면 공급 증가로 -12를 더한다.
    factor = _pack_season_factor(notices, season)
    if factor is None:
        return result
    return add_factor(result, factor)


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


def _context(player: dict, strong: int, notices, quotes, talk_events, judgments, alerts, past_forecasts) -> dict:
    return {
        "player": {
            "name": _label(player, "name"),
            "season": _label(player, "season"),
            "strong": strong,
            "profile": _plain(player.get("profile")),
            "abilities": _plain(player.get("abilities")),
            "summary": _plain(player.get("summary")),
            "position_ovr": _plain(player.get("position_ovr")),
            "bp_by_strong": _plain(player.get("bp_by_strong")),
            "career": _plain(player.get("career")),
            "ranker": _plain(player.get("ranker")),
            "live": _plain(player.get("live")),
            "team_colors": _plain(player.get("team_colors")),
            "adaptations": _plain(player.get("adaptations")),
            "compare": _plain(player.get("compare")),
            "compare_spids": _plain(player.get("compare_spids")),
            "total": _plain(player.get("total")),
            "rating": _plain(player.get("rating")),
        },
        "price_history": {
            "note": "검증용이다. 가격 숫자로 규칙을 만들지 마라.",
            "current": _plain(player.get("price_current")),
            "points": _plain(player.get("price_points")),
        },
        "notices": [
            {
                "title": row.title,
                "body": row.body,
                "posted_at": _plain(row.posted_at),
                "interpretation": _plain(row.interpretation),
            }
            for row in notices
        ],
        "talk_quotes": [
            {
                "channel_name": row.channel_name,
                "spoken_on": _plain(row.spoken_on),
                "subject": row.subject,
                "quote": row.quote,
                "direction": row.direction,
                "video_title": row.video_title,
            }
            for row in quotes
        ],
        "talk_events": [
            {
                "title": row.title,
                "detail": row.detail,
                "event_on": _plain(row.event_on),
                "kind": row.kind,
                "source_name": row.source_name,
                "expected": row.expected,
                "index_from": _plain(row.index_from),
                "index_to": _plain(row.index_to),
                "index_pct": _plain(row.index_pct),
            }
            for row in talk_events
        ],
        "price_judgments": [
            {
                "judged_at": _plain(row.judged_at),
                "verdict": row.verdict,
                "previous_value": row.previous_value,
                "current_value": row.current_value,
                "pct": _plain(row.pct),
            }
            for row in judgments
        ],
        "price_alerts": [
            {
                "direction": row.direction,
                "label": row.label,
                "created_at": _plain(row.created_at),
            }
            for row in alerts
        ],
        "past_forecasts": [
            {
                "signal": row.signal,
                "score": _plain(row.score),
                "factors": _plain(row.factors),
                "created_at": _plain(row.created_at),
            }
            for row in past_forecasts
        ],
    }


def _recent_notices(notices, now: datetime) -> list:
    # 시간대 없는 posted_at은 버리고, 절대 시각으로 최근 1주만 남긴다.
    end = _absolute_utc(now)
    if end is None:
        return list(notices)
    begin = end - _NOTICE_LOOKBACK
    recent = []
    for row in notices:
        posted = _absolute_utc(getattr(row, "posted_at", None))
        if posted is not None and begin <= posted <= end:
            recent.append(row)
    return recent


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
