import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)
_KST = ZoneInfo("Asia/Seoul")
_DOTTED_DATE = re.compile(r"^(\d{4})[./](\d{1,2})[./](\d{1,2})(?=$|[ T])")

HOLD = "근거 부족"
STRONG_UP = "강한 상승"
UP = "상승"
WEAK_UP = "약한 상승"
NEUTRAL = "중립"
WEAK_DOWN = "약한 하락"
DOWN = "하락"
STRONG_DOWN = "강한 하락"

BASE_SCORES: dict[str, Decimal] = {
    "N-001": Decimal("35"),
    "N-002": Decimal("-35"),
    "N-003": Decimal("25"),
    "N-004": Decimal("-25"),
    "N-005": Decimal("25"),
    "N-006": Decimal("-20"),
    "N-007": Decimal("20"),
    "N-008": Decimal("-20"),
    "N-009": Decimal("0"),
    "E-001": Decimal("-30"),
    "E-002": Decimal("25"),
    "E-003": Decimal("20"),
    "E-004": Decimal("-20"),
    "E-005": Decimal("15"),
    "E-006": Decimal("-25"),
    "E-007": Decimal("20"),
    "E-008": Decimal("0"),
    "E-010": Decimal("-15"),
    "E-011": Decimal("15"),
    "E-012": Decimal("-15"),
    "E-013": Decimal("-10"),
    "C-001": Decimal("20"),
    "C-002": Decimal("10"),
    "C-003": Decimal("15"),
    "C-004": Decimal("-15"),
    "C-005": Decimal("-20"),
    "C-006": Decimal("-15"),
    "C-007": Decimal("15"),
    "C-008": Decimal("2"),
    "A-001": Decimal("15"),
    "A-002": Decimal("-15"),
    "A-003": Decimal("10"),
    "A-004": Decimal("-10"),
    "A-005": Decimal("20"),
    "A-006": Decimal("-20"),
}

SOURCE_WEIGHTS: dict[str, Decimal] = {
    "official": Decimal("1"),
    "api": Decimal("1"),
    "famous_creator": Decimal("0.8"),
    "general_creator": Decimal("0.6"),
    "unknown": Decimal("0"),
    "community": Decimal("0"),
}

INFLUENCE_WEIGHTS: dict[str, Decimal] = {
    "very_high": Decimal("1.5"),
    "high": Decimal("1.2"),
    "normal": Decimal("1"),
    "low": Decimal("0.7"),
}

RELEVANCE_WEIGHTS: dict[str, Decimal] = {
    "direct": Decimal("1"),
    "same_player_season": Decimal("0.8"),
    "other_season": Decimal("0.5"),
    "similar": Decimal("0.3"),
    "market": Decimal("0.6"),
    "none": Decimal("0"),
}

MARKET_RULES = frozenset({"E-010", "E-011", "E-012", "E-013"})

RULE_LABELS: dict[str, str] = {
    "N-001": "성능 상향",
    "N-002": "성능 하향",
    "N-003": "유리한 메타",
    "N-004": "불리한 메타",
    "N-005": "시즌 공급 종료",
    "N-006": "상위 시즌 출시",
    "N-007": "활용 가치 증가",
    "N-008": "활용 가치 감소",
    "N-009": "점검",
    "E-001": "시즌 팩 대량 공급",
    "E-002": "시즌 팩 공급 감소",
    "E-003": "강화 재료 수요",
    "E-004": "강화 재료 공급",
    "E-005": "BP 지급",
    "E-006": "고강화 카드 공급",
    "E-007": "이벤트 수요",
    "E-008": "거래 정책 변경",
    "E-009": "패키지 시즌 공급",
    "E-010": "빠칭코·크리스탈 상점 공급",
    "E-011": "BP 패키지 출시",
    "E-012": "선수팩 패키지 출시",
    "E-013": "신규 클래스·EVO 출시",
    "C-001": "유튜버 강력 추천",
    "C-002": "유튜버 긍정",
    "C-003": "유튜버 성능 소개",
    "C-004": "유튜버 부정",
    "C-005": "유튜버 구매 비추천",
    "C-006": "유튜버 대체 선수 추천",
    "C-007": "유튜버 가성비 강조",
    "C-008": "유튜버 언급",
    "A-001": "사용률 증가",
    "A-002": "사용률 감소",
    "A-003": "경기 성과 개선",
    "A-004": "경기 성과 악화",
    "A-005": "랭커 사용률 증가",
    "A-006": "랭커 사용률 감소",
}

_OFFICIAL_TIERS = frozenset({"official", "api"})
_SCORE_QUANTUM = Decimal("0.0001")


@dataclass(frozen=True)
class ForecastFactor:
    rule_id: str
    evidence: str
    source_label: str
    score: Decimal
    incident_key: str
    # 아래는 사용자에게 보여 줄 풀어쓴 근거다. 점수 계산에는 쓰이지 않는다.
    explanation: str = ""
    impact: str = ""
    source_quote: str = ""
    breakdown: dict | None = field(default=None, compare=False)


@dataclass(frozen=True)
class ForecastResult:
    signal: str
    score: Decimal | None
    factors: tuple[ForecastFactor, ...]
    summary: str = ""
    risks: tuple[str, ...] = ()
    context: dict | None = field(default=None, compare=False)

    @property
    def up_factors(self) -> tuple[ForecastFactor, ...]:
        return tuple(factor for factor in self.factors if factor.score > 0)

    @property
    def down_factors(self) -> tuple[ForecastFactor, ...]:
        return tuple(factor for factor in self.factors if factor.score < 0)


@dataclass(frozen=True)
class _ScoredEvent:
    rule_id: str
    incident_key: str
    evidence: str
    source_label: str
    source_weight: Decimal
    score: Decimal
    explanation: str = ""
    impact: str = ""
    source_quote: str = ""
    breakdown: dict | None = None


def hold_forecast() -> ForecastResult:
    return ForecastResult(signal=HOLD, score=None, factors=())


def decimal_text(value: Decimal) -> str:
    text = format(value.quantize(_SCORE_QUANTUM), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def score_events(
    events: list[dict],
    *,
    player_name: str,
    season: str,
    now: datetime,
) -> ForecastResult:
    if now.tzinfo is None or now.tzinfo.utcoffset(now) is None:
        raise ValueError("기준 시각에 시간대가 없습니다.")
    if _blank(player_name) or _blank(season):
        return hold_forecast()
    scored: list[_ScoredEvent] = []
    for raw in events:
        item = _score_event(raw, now)
        if item is not None:
            scored.append(item)
    chosen = _dedupe(scored)
    if not chosen:
        return hold_forecast()
    factors = tuple(_factor(item) for item in chosen)
    return _result_from_factors(factors)


def add_factor(result: ForecastResult, factor: ForecastFactor) -> ForecastResult:
    return _result_from_factors((*result.factors, factor))


def _blank(value: object) -> bool:
    return not isinstance(value, str) or value.strip() == ""


def _dedupe(events: list[_ScoredEvent]) -> list[_ScoredEvent]:
    kept: dict[str, _ScoredEvent] = {}
    order: list[str] = []
    for event in events:
        current = kept.get(event.incident_key)
        if current is None:
            kept[event.incident_key] = event
            order.append(event.incident_key)
            continue
        if event.source_weight > current.source_weight:
            kept[event.incident_key] = event
    return [kept[key] for key in order]


def _score_event(raw: object, now: datetime) -> _ScoredEvent | None:
    if not isinstance(raw, dict):
        return None
    rule_id = _rule_id(raw.get("rule_id"))
    source_tier = _token(raw.get("source_tier"))
    relevance_name = _token(raw.get("relevance"))
    if rule_id is None or source_tier is None or relevance_name is None:
        return _drop("필수 값 없음", raw)
    incident_key = raw.get("incident_key")
    if not isinstance(incident_key, str) or incident_key.strip() == "":
        incident_key = rule_id
    # 모르는 영향력은 보통으로 읽는다.
    influence_name = _token(raw.get("influence")) or "normal"
    # 시장 전체 공급 사건은 선수를 특정하지 않아도 market으로 센다.
    if rule_id in MARKET_RULES and relevance_name == "none":
        relevance_name = "market"
    if relevance_name == "market" and rule_id not in MARKET_RULES:
        # 유튜버의 시장 전반 발언은 약한 관련으로 센다. 그 밖의 규칙은 선수 관련이 없으면 뺀다.
        if not rule_id.startswith("C-"):
            return _drop("시장 관련을 쓸 수 없는 규칙", raw)
        relevance_name = "similar"
    base = BASE_SCORES.get(rule_id)
    source_weight = SOURCE_WEIGHTS.get(source_tier)
    relevance = RELEVANCE_WEIGHTS.get(relevance_name)
    if base is None:
        return _drop("모르는 규칙", raw)
    if source_weight is None or source_weight == 0:
        return _drop("출처 가중치 없음", raw)
    if relevance is None or relevance == 0:
        return _drop("관련 없음", raw)
    observed, observed_bad = _read_time(raw.get("observed_at"))
    valid_until, valid_bad = _read_time(raw.get("valid_until"))
    effective, effective_bad = _read_time(raw.get("effective_at"))
    if observed_bad or valid_bad or effective_bad:
        return _drop("시각 형식 오류", raw)
    recency = _recency(observed, valid_until, effective, now)
    if recency is None:
        return _drop("기준 시각 없음", raw)
    influence = _influence(source_tier, influence_name, _truthy(raw.get("is_ad")))
    if influence is None:
        return _drop("영향력 오류", raw)
    score = (base * source_weight * recency * influence * relevance).quantize(_SCORE_QUANTUM)
    breakdown = {
        "base": decimal_text(base),
        "source_tier": source_tier,
        "source_weight": decimal_text(source_weight),
        "recency": decimal_text(recency),
        "influence_name": influence_name,
        "influence": decimal_text(influence),
        "relevance_name": relevance_name,
        "relevance": decimal_text(relevance),
        "is_ad": _truthy(raw.get("is_ad")),
    }
    return _ScoredEvent(
        rule_id=rule_id,
        incident_key=incident_key,
        evidence=raw.get("evidence") if isinstance(raw.get("evidence"), str) else "",
        source_label=raw.get("source_label") if isinstance(raw.get("source_label"), str) else "",
        source_weight=source_weight,
        score=score,
        explanation=_clean_text(raw.get("explanation")),
        impact=_clean_text(raw.get("impact")),
        source_quote=_clean_text(raw.get("source_quote")),
        breakdown=breakdown,
    )


def _clean_text(value: object) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


_TIER_LABELS = {
    "official": "공식",
    "api": "API 원문",
    "famous_creator": "유명 크리에이터",
    "general_creator": "일반 크리에이터",
}
_RELEVANCE_LABELS = {
    "direct": "직접",
    "same_player_season": "같은 선수·시즌",
    "other_season": "다른 시즌",
    "similar": "유사 선수",
    "market": "시장 전체",
}
_INFLUENCE_LABELS = {"very_high": "매우 높음", "high": "높음", "normal": "보통", "low": "낮음"}
_SIGNAL_BANDS = {
    STRONG_UP: "60점 이상 구간",
    UP: "30점 이상 60점 미만 구간",
    WEAK_UP: "10점 이상 30점 미만 구간",
    NEUTRAL: "-10점 초과 10점 미만 구간",
    WEAK_DOWN: "-30점 초과 -10점 이하 구간",
    DOWN: "-60점 초과 -30점 이하 구간",
    STRONG_DOWN: "-60점 이하 구간",
}


def breakdown_text(breakdown: object) -> str:
    # 점수가 어떤 곱으로 나왔는지 사람이 읽는 식으로 풀어 준다.
    if not isinstance(breakdown, dict):
        return ""
    fixed = breakdown.get("fixed")
    if isinstance(fixed, str) and fixed:
        return f"고정 값 {fixed}"
    try:
        tier = _TIER_LABELS.get(breakdown["source_tier"], breakdown["source_tier"])
        relevance = _RELEVANCE_LABELS.get(breakdown["relevance_name"], breakdown["relevance_name"])
        influence = _INFLUENCE_LABELS.get(breakdown["influence_name"], breakdown["influence_name"])
        text = (
            f"기본 {breakdown['base']} × 출처({tier}) {breakdown['source_weight']}"
            f" × 최신성 {breakdown['recency']}"
            f" × 영향력({influence}) {breakdown['influence']}"
            f" × 관련도({relevance}) {breakdown['relevance']}"
        )
    except KeyError:
        return ""
    if breakdown.get("is_ad") is True:
        text += " (광고·협찬이라 영향력 절반 반영)"
    return text


def signal_band(score: Decimal | None) -> str:
    if score is None:
        return ""
    return _SIGNAL_BANDS[_signal(score)]


def _drop(reason: str, raw: dict) -> None:
    logger.info("예측 이벤트 제외 reason=%s rule=%s", reason, raw.get("rule_id"))
    return None


def _token(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    text = re.sub(r"[\s-]+", "_", value.strip().lower())
    return text or None


def _rule_id(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip().upper().replace("_", "-")
    return text or None


def _truthy(value: object) -> bool:
    if isinstance(value, str):
        return value.strip().lower() == "true"
    return value is True


def _read_time(value: object) -> tuple[datetime | None, bool]:
    if value is None:
        return None, False
    if isinstance(value, str):
        text = value.strip()
        if text == "":
            return None, False
        text = _DOTTED_DATE.sub(lambda m: f"{m[1]}-{int(m[2]):02d}-{int(m[3]):02d}", text)
        if text[-1] in "Zz":
            text = text[:-1] + "+00:00"
        try:
            value = datetime.fromisoformat(text)
        except ValueError:
            return None, True
    if isinstance(value, datetime):
        # 시간대가 없으면 한국 시각으로 읽는다.
        if value.tzinfo is None or value.tzinfo.utcoffset(value) is None:
            value = value.replace(tzinfo=_KST)
        return value, False
    return None, True


def _recency(
    observed: datetime | None,
    valid_until: datetime | None,
    effective: datetime | None,
    now: datetime,
) -> Decimal | None:
    if valid_until is not None and valid_until > now:
        return Decimal("1")
    anchor = effective if effective is not None else observed
    if anchor is None:
        return None
    age = now - anchor
    if age <= timedelta(hours=6):
        return Decimal("1")
    if age <= timedelta(hours=24):
        return Decimal("0.8")
    if age <= timedelta(hours=72):
        return Decimal("0.6")
    if age <= timedelta(days=7):
        return Decimal("0.3")
    return Decimal("0.1")


def _influence(source_tier: str, name: str, is_ad: bool) -> Decimal | None:
    if source_tier in _OFFICIAL_TIERS:
        value = Decimal("1")
    else:
        found = INFLUENCE_WEIGHTS.get(name)
        if found is None:
            return None
        value = found
    if is_ad:
        value *= Decimal("0.5")
    return value


def _factor(event: _ScoredEvent) -> ForecastFactor:
    return ForecastFactor(
        rule_id=event.rule_id,
        evidence=event.evidence,
        source_label=event.source_label,
        score=event.score,
        incident_key=event.incident_key,
        explanation=event.explanation,
        impact=event.impact,
        source_quote=event.source_quote,
        breakdown=event.breakdown,
    )


def _result_from_factors(factors: tuple[ForecastFactor, ...]) -> ForecastResult:
    total = _clamp(sum((factor.score for factor in factors), Decimal("0")))
    return ForecastResult(signal=_signal(total), score=total, factors=factors)


def _clamp(total: Decimal) -> Decimal:
    if total > Decimal("100"):
        return Decimal("100")
    if total < Decimal("-100"):
        return Decimal("-100")
    return total


def _signal(score: Decimal) -> str:
    if score >= Decimal("60"):
        return STRONG_UP
    if score >= Decimal("30"):
        return UP
    if score >= Decimal("10"):
        return WEAK_UP
    if score > Decimal("-10"):
        return NEUTRAL
    if score > Decimal("-30"):
        return WEAK_DOWN
    if score > Decimal("-60"):
        return DOWN
    return STRONG_DOWN
