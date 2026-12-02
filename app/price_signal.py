import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")

FLAT = "보합"
RISE = "상승"
FALL = "하락"
SURGE = "급등"
CRASH = "급락"
UNDETERMINED = "판정불가"

_ALERT_VERDICTS = frozenset({SURGE, CRASH})
_MONTH_DAY = re.compile(r"(\d{1,2})\.(\d{1,2})")


class PriceSignalError(Exception):
    pass


@dataclass(frozen=True)
class PriceMove:
    verdict: str
    label: str | None
    previous_label: str | None
    current_value: int | None
    previous_value: int | None
    pct: Decimal | None


@dataclass(frozen=True)
class PriceAlertKey:
    spid: int
    strong: int
    direction: str
    label: str


def judge_price_move(points: list[tuple[str, int]], fetched_at: datetime) -> PriceMove:
    if fetched_at.tzinfo is None:
        raise PriceSignalError("시각에 시간대가 없습니다.")
    if len(points) < 2:
        label = points[-1][0] if points else None
        current_value = points[-1][1] if points else None
        return _undetermined(label, None, current_value, None)
    current_label, current_value = points[-1]
    previous_label, previous_value = points[-2]
    current_date, previous_date = _adjacent_dates(current_label, previous_label, fetched_at)
    if current_date is None or previous_date is None or previous_date + timedelta(days=1) != current_date:
        return _undetermined(current_label, previous_label, current_value, previous_value)
    if previous_value == 0:
        return _undetermined(current_label, previous_label, current_value, previous_value)
    pct = (Decimal(current_value) - Decimal(previous_value)) / Decimal(previous_value) * Decimal(100)
    return PriceMove(
        verdict=_verdict(pct),
        label=current_label,
        previous_label=previous_label,
        current_value=current_value,
        previous_value=previous_value,
        pct=pct,
    )


def forecast_next_direction(current_price: int) -> None:
    """다음 날 방향 규칙은 없다. 상승·하락·보합을 추측하지 않는다."""
    if current_price < 0:
        raise ValueError("가격은 0 이상이어야 합니다.")
    return None


def price_alert_key(spid: int, strong: int, verdict: str, label: str | None) -> PriceAlertKey | None:
    if label is None or verdict not in _ALERT_VERDICTS:
        return None
    return PriceAlertKey(spid=spid, strong=strong, direction=verdict, label=label)


def should_open_price_alert(key: PriceAlertKey | None, existing: set[PriceAlertKey]) -> bool:
    if key is None:
        return False
    return key not in existing


def _undetermined(
    label: str | None,
    previous_label: str | None,
    current_value: int | None,
    previous_value: int | None,
) -> PriceMove:
    return PriceMove(
        verdict=UNDETERMINED,
        label=label,
        previous_label=previous_label,
        current_value=current_value,
        previous_value=previous_value,
        pct=None,
    )


def _verdict(pct: Decimal) -> str:
    if pct >= Decimal("20"):
        return SURGE
    if pct <= Decimal("-20"):
        return CRASH
    if abs(pct) <= Decimal("5"):
        return FLAT
    if pct > 0:
        return RISE
    return FALL


def _adjacent_dates(
    current_label: str,
    previous_label: str,
    fetched_at: datetime,
) -> tuple[date | None, date | None]:
    current_month_day = _month_day(current_label)
    previous_month_day = _month_day(previous_label)
    if current_month_day is None or previous_month_day is None:
        return None, None
    collected = fetched_at.astimezone(KST).date()
    current_year = collected.year
    if current_month_day > (collected.month, collected.day):
        current_year -= 1
    current_date = _safe_date(current_year, current_month_day[0], current_month_day[1])
    if current_date is None:
        return None, None
    previous_year = current_date.year
    if previous_month_day > (current_date.month, current_date.day):
        previous_year -= 1
    previous_date = _safe_date(previous_year, previous_month_day[0], previous_month_day[1])
    if previous_date is None:
        return None, None
    return current_date, previous_date


def _month_day(label: str) -> tuple[int, int] | None:
    matched = _MONTH_DAY.fullmatch(label.strip())
    if matched is None:
        return None
    month = int(matched.group(1))
    day = int(matched.group(2))
    if month < 1 or month > 12 or day < 1 or day > 31:
        return None
    return month, day


def _safe_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None
