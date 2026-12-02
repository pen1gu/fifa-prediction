import json
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy.exc import SQLAlchemyError

from app.db import list_notices, list_talk_events, list_talk_quotes
from app.forecast_rules import BASE_SCORES, ForecastResult, hold_forecast, score_events
from app.gemini_client import classify_events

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
        notices = list_notices()
        quotes = list_talk_quotes()
        talk_events = list_talk_events()
    except SQLAlchemyError:
        # 공지·발언을 읽지 못하면 분류하지 않고 판단을 보류한다.
        return hold_forecast()
    classified = classify_events(build_prompt(_context(player, strong, notices, quotes, talk_events)))
    return score_events(classified, player_name=name, season=season, now=moment)


def _label(player: dict, key: str) -> str:
    value = player.get(key)
    if not isinstance(value, str):
        return ""
    return value.strip()


def _context(player: dict, strong: int, notices, quotes, talk_events) -> dict:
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
        },
        "price_history": {
            "note": "검증용이다. 가격 숫자로 규칙을 만들지 마라.",
            "current": _plain(player.get("price_current")),
            "points": _plain(player.get("price_points")),
        },
        "notices": [
            {"title": row.title, "body": row.body, "posted_at": _plain(row.posted_at)}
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
            }
            for row in talk_events
        ],
    }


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
