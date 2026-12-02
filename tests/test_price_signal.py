from datetime import datetime, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from app.price_signal import (
    PriceAlertKey,
    PriceSignalError,
    forecast_next_direction,
    judge_price_move,
    price_alert_key,
    should_open_price_alert,
)

KST = ZoneInfo("Asia/Seoul")


def _kst(year: int, month: int, day: int, hour: int = 12) -> datetime:
    return datetime(year, month, day, hour, tzinfo=KST)


def test_judge_surge_includes_twenty_and_above():
    fetched = _kst(2026, 10, 17)
    exactly = judge_price_move([("10.16", 100), ("10.17", 120)], fetched)
    above = judge_price_move([("10.16", 1000), ("10.17", 1500)], fetched)
    assert exactly.verdict == "급등"
    assert exactly.pct == Decimal("20")
    assert above.verdict == "급등"
    assert above.pct == Decimal("50")


def test_judge_crash_includes_minus_twenty_and_below():
    fetched = _kst(2026, 10, 17)
    exactly = judge_price_move([("10.16", 100), ("10.17", 80)], fetched)
    below = judge_price_move([("10.16", 1000), ("10.17", 500)], fetched)
    assert exactly.verdict == "급락"
    assert exactly.pct == Decimal("-20")
    assert below.verdict == "급락"
    assert below.pct == Decimal("-50")


def test_judge_flat_includes_exactly_five_percent():
    fetched = _kst(2026, 10, 17)
    up = judge_price_move([("10.16", 1000), ("10.17", 1050)], fetched)
    down = judge_price_move([("10.16", 1000), ("10.17", 950)], fetched)
    assert up.verdict == "보합"
    assert up.pct == Decimal("5")
    assert down.verdict == "보합"
    assert down.pct == Decimal("-5")


def test_judge_rise_and_fall_between_five_and_twenty():
    fetched = _kst(2026, 10, 17)
    rise = judge_price_move([("10.16", 1000), ("10.17", 1051)], fetched)
    near_surge = judge_price_move([("10.16", 1000), ("10.17", 1199)], fetched)
    fall = judge_price_move([("10.16", 1000), ("10.17", 949)], fetched)
    near_crash = judge_price_move([("10.16", 1000), ("10.17", 801)], fetched)
    assert rise.verdict == "상승"
    assert rise.pct == Decimal("5.1")
    assert near_surge.verdict == "상승"
    assert near_surge.pct == Decimal("19.9")
    assert fall.verdict == "하락"
    assert fall.pct == Decimal("-5.1")
    assert near_crash.verdict == "하락"
    assert near_crash.pct == Decimal("-19.9")


def test_judge_two_day_gap_is_undetermined():
    move = judge_price_move([("10.15", 100), ("10.17", 200)], _kst(2026, 10, 17))
    assert move.verdict == "판정불가"
    assert move.pct is None
    assert move.label == "10.17"
    assert move.previous_label == "10.15"


def test_judge_does_not_search_the_series_for_yesterday():
    move = judge_price_move(
        [("10.16", 100), ("10.15", 50), ("10.17", 400)],
        _kst(2026, 10, 17),
    )
    assert move.verdict == "판정불가"
    assert move.previous_label == "10.15"
    assert move.pct is None


def test_judge_single_point_zero_previous_and_bad_label_are_undetermined():
    fetched = _kst(2026, 10, 17)
    single = judge_price_move([("10.17", 100)], fetched)
    zero = judge_price_move([("10.16", 0), ("10.17", 100)], fetched)
    broken = judge_price_move([("10.16", 100), ("10/17", 120)], fetched)
    empty = judge_price_move([], fetched)
    assert single.verdict == "판정불가"
    assert single.pct is None
    assert single.current_value == 100
    assert zero.verdict == "판정불가"
    assert zero.pct is None
    assert zero.previous_value == 0
    assert broken.verdict == "판정불가"
    assert broken.pct is None
    assert empty.verdict == "판정불가"
    assert empty.label is None
    assert empty.verdict != "하락"
    assert empty.verdict != "급락"


def test_judge_new_year_uses_previous_day_across_december():
    points = [("12.31", 100), ("01.01", 110)]
    fetched = _kst(2026, 1, 2, 9)
    move = judge_price_move(points, fetched)
    assert move.verdict == "상승"
    assert move.pct == Decimal("10")
    assert move.label == "01.01"
    assert move.previous_label == "12.31"
    utc_evening = datetime(2026, 1, 1, 16, tzinfo=timezone.utc)
    assert judge_price_move(points, utc_evening).verdict == "상승"


def test_judge_rejects_fetched_at_without_timezone():
    with pytest.raises(PriceSignalError):
        judge_price_move([("10.16", 100), ("10.17", 120)], datetime(2026, 10, 17, 12))


def test_forecast_next_direction_returns_none_for_positive_price():
    assert forecast_next_direction(1) is None
    assert forecast_next_direction(1000) is None
    assert forecast_next_direction(0) is None
    assert forecast_next_direction(1000) != "보합"


def test_forecast_next_direction_rejects_negative_price():
    with pytest.raises(ValueError):
        forecast_next_direction(-1)


def test_alert_opens_only_for_surge_or_crash_and_only_once():
    fetched = _kst(2026, 10, 17)
    surge = judge_price_move([("10.16", 100), ("10.17", 120)], fetched)
    crash = judge_price_move([("10.16", 100), ("10.17", 80)], fetched)
    flat = judge_price_move([("10.16", 100), ("10.17", 105)], fetched)
    rise = judge_price_move([("10.16", 100), ("10.17", 110)], fetched)
    fall = judge_price_move([("10.16", 100), ("10.17", 90)], fetched)
    unknown = judge_price_move([("10.15", 100), ("10.17", 50)], fetched)
    surge_key = price_alert_key(864200104, 1, surge.verdict, surge.label)
    crash_key = price_alert_key(864200104, 1, crash.verdict, crash.label)
    assert surge_key == PriceAlertKey(spid=864200104, strong=1, direction="급등", label="10.17")
    assert crash_key == PriceAlertKey(spid=864200104, strong=1, direction="급락", label="10.17")
    assert price_alert_key(864200104, 1, flat.verdict, flat.label) is None
    assert price_alert_key(864200104, 1, rise.verdict, rise.label) is None
    assert price_alert_key(864200104, 1, fall.verdict, fall.label) is None
    assert price_alert_key(864200104, 1, unknown.verdict, unknown.label) is None
    assert should_open_price_alert(surge_key, set()) is True
    assert should_open_price_alert(surge_key, {surge_key}) is False
    repeated = price_alert_key(864200104, 1, "급등", "10.17")
    assert should_open_price_alert(repeated, {surge_key}) is False
    assert should_open_price_alert(price_alert_key(864200104, 1, "급등", "10.18"), {surge_key}) is True
    assert should_open_price_alert(crash_key, {surge_key}) is True
    assert should_open_price_alert(None, set()) is False
