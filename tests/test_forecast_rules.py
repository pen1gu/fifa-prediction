from datetime import datetime, timedelta, timezone
from decimal import Decimal


from app.forecast_rules import BASE_SCORES, ForecastFactor, add_factor, hold_forecast, score_events

NOW = datetime(2026, 11, 14, 12, tzinfo=timezone.utc)


def _event(rule_id: str, **overrides) -> dict:
    event = {
        "rule_id": rule_id,
        "incident_key": rule_id,
        "source_tier": "official",
        "influence": "normal",
        "relevance": "direct",
        "observed_at": NOW,
        "valid_until": None,
        "effective_at": None,
        "is_ad": False,
        "evidence": "근거",
        "source_label": "출처",
    }
    event.update(overrides)
    return event


def _score(events: list[dict], *, player_name: str = "손흥민", season: str = "23TOTY"):
    return score_events(events, player_name=player_name, season=season, now=NOW)


def test_example_sums_to_weak_rise_and_drops_community():
    result = _score(
        [
            _event(
                "C-001",
                source_tier="famous_creator",
                influence="very_high",
                incident_key="creator",
                evidence="매수",
                source_label="유튜버",
            ),
            _event("E-001", incident_key="event", evidence="지급", source_label="공식"),
            _event("N-003", incident_key="notice", evidence="종료", source_label="공지"),
            _event(
                "C-002",
                source_tier="community",
                influence="high",
                relevance="same_player_season",
                incident_key="community",
            ),
        ]
    )

    assert result.signal == "약한 상승"
    assert result.score == Decimal("19")
    assert [(factor.rule_id, factor.score) for factor in result.factors] == [
        ("C-001", Decimal("24")),
        ("E-001", Decimal("-30")),
        ("N-003", Decimal("25")),
    ]
    assert [factor.rule_id for factor in result.up_factors] == ["C-001", "N-003"]
    assert [factor.rule_id for factor in result.down_factors] == ["E-001"]


def test_same_incident_keeps_the_higher_weight_or_first_event():
    # test_same_incident_keeps_the_higher_source_weight
    result = _score(
        [
            _event(
                "C-001",
                source_tier="famous_creator",
                influence="very_high",
                incident_key="same",
                evidence="크리에이터",
            ),
            _event("N-003", incident_key="same", evidence="공지"),
        ]
    )

    assert result.score == Decimal("25")
    assert len(result.factors) == 1
    assert result.factors[0].evidence == "공지"
    assert result.factors[0].rule_id == "N-003"
    # test_same_incident_and_weight_keeps_the_first_event
    result = _score(
        [
            _event("N-003", incident_key="same", evidence="먼저"),
            _event("N-001", incident_key="same", evidence="나중"),
        ]
    )

    assert result.score == Decimal("25")
    assert result.factors[0].evidence == "먼저"


def test_score_clamps_between_minus_and_plus_one_hundred():
    positive = _score([_event("N-001", incident_key=str(index)) for index in range(3)])
    negative = _score([_event("N-002", incident_key=str(index)) for index in range(3)])

    assert positive.score == Decimal("100")
    assert positive.signal == "강한 상승"
    assert sum(factor.score for factor in positive.factors) == Decimal("105")
    assert negative.score == Decimal("-100")
    assert negative.signal == "강한 하락"
    assert sum(factor.score for factor in negative.factors) == Decimal("-105")


def test_no_events_or_blank_name_or_season_holds():
    # test_no_events_holds
    result = _score([])

    assert result.signal == "근거 부족"
    assert result.score is None
    assert result.factors == ()
    # test_blank_name_or_season_holds_without_using_events
    event = _event("N-001")
    blank_name = _score([event], player_name=" ")
    blank_season = _score([event], season="")

    assert blank_name.signal == "근거 부족"
    assert blank_name.score is None
    assert blank_name.factors == ()
    assert blank_season.signal == "근거 부족"
    assert blank_season.score is None
    # 멘션뿐인 C-008도 작은 점수는 남긴다.
    assert _score([_event("C-008")]).score == Decimal("2")


def test_unknown_rule_and_excluded_rows_are_ignored():
    result = _score(
        [
            _event("Z-999", incident_key="unknown-rule"),
            _event("N-003", relevance="none", incident_key="none"),
            _event("N-003", source_tier="community", incident_key="community"),
            _event("N-003", source_tier="unknown", incident_key="unknown-source"),
            _event("N-003", source_tier="forum", incident_key="forum"),
            _event("N-003", incident_key="keep"),
        ]
    )

    assert result.score == Decimal("25")
    assert [factor.incident_key for factor in result.factors] == ["keep"]


def test_ad_halves_influence_after_official_is_fixed_at_one():
    advertised = _score(
        [_event("C-001", source_tier="famous_creator", influence="very_high", is_ad=True)]
    )
    official = _score([_event("N-003", influence="very_high")])
    official_ad = _score([_event("N-003", influence="very_high", is_ad=True)])

    assert advertised.score == Decimal("12")
    assert official.score == Decimal("25")
    assert official_ad.score == Decimal("12.5")


def test_valid_until_and_effective_at_set_the_recency_anchor():
    # test_future_valid_until_forces_full_recency
    result = _score(
        [
            _event(
                "N-003",
                observed_at=NOW - timedelta(days=30),
                valid_until=NOW + timedelta(hours=1),
            )
        ]
    )

    assert result.score == Decimal("25")
    # test_valid_until_equal_to_now_uses_age
    result = _score(
        [
            _event(
                "N-003",
                observed_at=NOW - timedelta(days=30),
                valid_until=NOW,
            )
        ]
    )

    assert result.score == Decimal("2.5")
    # test_effective_at_is_the_recency_anchor
    result = _score(
        [
            _event(
                "N-003",
                observed_at=NOW - timedelta(days=30),
                effective_at=NOW,
            )
        ]
    )

    assert result.score == Decimal("25")


def test_naive_timestamp_is_read_as_korean_time():
    naive = _score([_event("N-003", observed_at=datetime(2026, 11, 14, 12))])
    mixed = _score(
        [
            _event(
                "N-003",
                observed_at=NOW,
                effective_at=datetime(2026, 11, 14, 12),
            )
        ]
    )

    # 한국 시각 12시는 UTC 3시이므로 9시간 지난 0.8배로 센다.
    assert naive.score == Decimal("20")
    assert mixed.score == Decimal("20")


def test_zero_score_rule_stays_out_of_up_and_down_lists():
    result = _score(
        [
            _event("N-009", incident_key="zero"),
            _event("N-003", incident_key="up"),
        ]
    )

    assert [factor.rule_id for factor in result.factors] == ["N-009", "N-003"]
    assert result.factors[0].score == Decimal("0")
    assert [factor.rule_id for factor in result.up_factors] == ["N-003"]
    assert result.down_factors == ()
    assert result.signal == "약한 상승"


def test_signal_boundaries():
    assert _score([_event("N-001", incident_key="a"), _event("N-003", incident_key="b")]).signal == "강한 상승"
    assert _score([_event("N-001", incident_key="a"), _event("N-003", incident_key="b")]).score == Decimal("60")
    assert _score([_event("E-005", incident_key="a"), _event("E-005", incident_key="b")]).signal == "상승"
    assert _score([_event("E-005", incident_key="a"), _event("E-005", incident_key="b")]).score == Decimal("30")
    assert _score([_event("A-003")]).signal == "약한 상승"
    assert _score([_event("A-003")]).score == Decimal("10")
    assert _score([_event("N-009")]).signal == "중립"
    assert _score([_event("N-009")]).score == Decimal("0")
    assert _score([_event("A-004")]).signal == "약한 하락"
    assert _score([_event("A-004")]).score == Decimal("-10")
    assert _score([_event("E-001")]).signal == "하락"
    assert _score([_event("E-001")]).score == Decimal("-30")
    assert _score([_event("N-002", incident_key="a"), _event("N-004", incident_key="b")]).signal == "강한 하락"
    assert _score([_event("N-002", incident_key="a"), _event("N-004", incident_key="b")]).score == Decimal("-60")


def test_recency_includes_the_boundary_and_steps_down_after_it():
    cases = [
        (timedelta(hours=6), Decimal("25")),
        (timedelta(hours=6, seconds=1), Decimal("20")),
        (timedelta(hours=24), Decimal("20")),
        (timedelta(hours=24, seconds=1), Decimal("15")),
        (timedelta(hours=72), Decimal("15")),
        (timedelta(hours=72, seconds=1), Decimal("7.5")),
        (timedelta(days=7), Decimal("7.5")),
        (timedelta(days=7, seconds=1), Decimal("2.5")),
    ]
    for age, expected in cases:
        result = _score([_event("N-003", observed_at=NOW - age)])

        assert result.score == expected, age


def test_add_factor_rescores_hold_and_clamps_the_total():
    factor = ForecastFactor(
        rule_id="E-009",
        evidence="판매 패키지에 26KB가 포함되어 공급이 늘 수 있습니다.",
        source_label="공지",
        score=Decimal("-12"),
        incident_key="pack-season",
    )
    held = add_factor(hold_forecast(), factor)

    assert "E-009" not in BASE_SCORES
    assert held.signal == "약한 하락"
    assert held.score == Decimal("-12")
    assert held.factors == (factor,)

    combined = add_factor(_score([_event("N-003")]), factor)
    assert combined.score == Decimal("13")
    assert combined.signal == "약한 상승"
    assert [item.rule_id for item in combined.factors] == ["N-003", "E-009"]

    clamped = add_factor(
        _score([_event("N-002", incident_key=str(index)) for index in range(3)]),
        factor,
    )
    assert clamped.score == Decimal("-100")
    assert clamped.signal == "강한 하락"
    assert [item.rule_id for item in clamped.factors] == ["N-002", "N-002", "N-002", "E-009"]
