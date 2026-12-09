from datetime import datetime, timedelta, timezone

import pytest

from app.crawler import (
    CrawlError,
    PlayerCard,
    parse_card_meta,
    parse_player_ability,
    parse_player_info,
    parse_player_list,
    parse_player_price,
)
from app.datacenter.present import player_detail_view
from app.db import PlayerRow
from app.ingest import attach_ability, merge_stored_details, plan_grade_refresh

FIXTURE = """
<div id="area_playerunit_864200104">
  <div class="tr">
    <div class="td default">
      <div class="info_top"><span class="name">손흥민</span></div>
      <div class="info_middle">
        <span class="position fw"><span class="txt">ST</span><span class="skillData_864200104">122</span></span>
        <div class="foot">L5 - <strong>R5</strong></div>
      </div>
    </div>
    <div class="td td_ar">32</div>
    <div class="td td_ar">122</div>
    <div class="td td_ar_bp"><span class="span_bp1" alt="199000000" title="199,000,000">199M</span></div>
    <div class="td td_ar_score"><span>9.1<em>(152)</em></span></div>
  </div>
  <img src="https://fco.dn.nexoncdn.co.kr/live/externalAssets/common/playersAction/p864200104.png?rd=202610140810">
  <div class="season"><img src="https://ssl.nexon.com/s2/game/fc/online/obt/externalAssets/new/season/TK.png"></div>
</div>
"""


def test_parse_player_list_and_card_meta():
    # test_parse_player_list_includes_photo_url
    cards = parse_player_list(FIXTURE, strong=1)
    assert len(cards) == 1
    card = cards[0]
    assert card.spid == 864200104
    assert card.name == "손흥민"
    assert card.season == "TK"
    assert card.photo_url == (
        "https://fco.dn.nexoncdn.co.kr/live/externalAssets/common/playersAction/p864200104.png"
    )
    assert card.price == 199_000_000
    assert card.card_meta is not None
    assert card.card_meta["salary"] == "32"
    assert card.card_meta["base_ovr"] == "122"
    # test_parse_card_meta_positions
    from bs4 import BeautifulSoup

    unit = BeautifulSoup(FIXTURE, "html.parser").select_one("div[id^=area_playerunit_]")
    meta = parse_card_meta(unit)
    assert meta["positions"][0]["pos"] == "ST"
    assert meta["bp_by_strong"]["1"] == 199_000_000


ABILITY_HTML = """
<div class="playerCardInfoSide">
  <div class="ovr value">107</div>
  <div class="position">RW</div>
  <div class="pay"><span>24</span></div>
</div>
<div class="pay_side">24</div>
<div class="info_ab">
  <span class="position fw"><span class="txt">RW</span><span class="value">107</span></span>
  <span class="position mf"><span class="txt">RM</span><span class="value">107</span></span>
</div>
<div class="etc birth">2001.09.05</div>
<div class="etc skill"><span>★★★★</span>☆☆</div>
<div class="etc foot"><strong>L5</strong> –
                        R4</div>
<div class="etc nation"><span class="txt">잉글랜드</span></div>
<div class="skill_wrap">
  <span class="desc">예리한 감아차기</span>
  <span class="desc">테크니컬 드리블러</span>
</div>
<div class="content_middle">
  <ul>
    <li class="ab"><div class="txt">스피드</div><div class="value">110</div></li>
    <li class="ab"><div class="txt">슛</div><div class="value">104</div></li>
    <li class="ab"><div class="txt">패스</div><div class="value">104</div></li>
    <li class="ab"><div class="txt">드리블</div><div class="value">108</div></li>
    <li class="ab"><div class="txt">수비</div><div class="value">88</div></li>
    <li class="ab"><div class="txt">피지컬</div><div class="value">96</div></li>
  </ul>
</div>
<div class="content_bottom">
  <div class="position_tabs">
    <ul>
      <li><a onclick="fn_PositionTabChagePlayerInfo(this, 99);">총 능력치</a></li>
      <li><a onclick="fn_PositionTabChagePlayerInfo(this, 23);">RW</a></li>
    </ul>
  </div>
  <ul class="data_wrap data_wrap_playerinfo">
    <li class="ab" data-positon=",23,"><div class="txt">속력</div><div class="value">109 <span class="diff"></span></div></li>
    <li class="ab" data-positon=",23,"><div class="txt">가속력</div><div class="value">112</div></li>
    <li class="ab" data-positon=",0,"><div class="txt">GK 다이빙</div><div class="value">15</div></li>
  </ul>
</div>
"""


def test_parse_player_ability():
    # test_parse_player_ability_profile_summary_and_speed
    parsed = parse_player_ability(ABILITY_HTML)
    assert parsed["profile"]["main_pos"] == "RW"
    assert parsed["profile"]["traits"]
    assert parsed["profile"]["skill_stars"] == 4
    assert parsed["profile"]["weak_foot"] == "L5 – R4"
    assert [item["label"] for item in parsed["summary"]] == [
        "스피드",
        "슛",
        "패스",
        "드리블",
        "수비",
        "피지컬",
    ]
    speed = next(group for group in parsed["abilities"]["RW"] if group["label"] == "스피드")
    sprint = next(stat for stat in speed["stats"] if stat["name"] == "속력")
    assert sprint["value"] == "109"
    gk_labels = [group["label"] for group in parsed["abilities"]["RW"]]
    assert "GK" not in gk_labels
    total_gk = next(group for group in parsed["abilities"]["총 능력치"] if group["label"] == "GK")
    assert total_gk["stats"][0]["value"] == "15"
    assert parsed["position_ovr"] == []
    assert parsed["team_colors"] == {"affiliation": [], "relation": []}
    assert parsed["adaptations"] == []
    assert parsed["compare_spids"] == []
    assert parsed["compare"] == []
    # test_parse_player_ability_position_team_color_and_compare
    parsed = parse_player_ability(ABILITY_DETAIL_HTML)
    assert parsed["position_ovr"] == [{"pos": "ST", "ovr": "103"}]
    assert parsed["team_colors"]["affiliation"] == [{"id": 2006, "name": "잉글랜드"}]
    assert parsed["team_colors"]["relation"] == [{"id": 40261, "name": "2021 잉글랜드"}]
    assert parsed["compare"] == [{"spid": 238246669, "season": "20NG"}]
    assert parsed["compare_spids"] == [238246669]
    assert parsed["adaptations"] == []
    assert [item["label"] for item in parsed["summary"]] == [
        "스피드",
        "슛",
        "패스",
        "드리블",
        "수비",
        "피지컬",
    ]
    # test_parse_player_ability_rw_placeholders_and_compare_spids
    parsed = parse_player_ability(ABILITY_EXTRA_HTML)
    rw = next(item for item in parsed["position_ovr"] if item["pos"] == "RW")
    assert rw["ovr"] == "107"
    names = [
        item["name"]
        for item in parsed["team_colors"]["affiliation"] + parsed["team_colors"]["relation"]
    ]
    assert "소속 팀컬러" not in names
    assert "관계 팀컬러" not in names
    assert "강화 팀컬러" not in names
    assert "잉글랜드" in names
    assert parsed["adaptations"] == [{"text": "1", "grow": 0}, {"text": "5", "grow": 4}]
    assert 238246669 in parsed["compare_spids"]
    assert 253246669 in parsed["compare_spids"]
    assert 283246669 not in parsed["compare_spids"]
    # test_parse_player_ability_accepts_goalkeeper_summary
    html = (
        ABILITY_HTML.replace(">스피드<", ">다이빙<")
        .replace(">슛<", ">핸들링<")
        .replace(">패스<", ">킥<")
        .replace(">드리블<", ">반응속도<")
        .replace(">수비<", ">스피드<")
        .replace(">피지컬<", ">위치선정<")
    )
    parsed = parse_player_ability(html)
    assert [item["label"] for item in parsed["summary"]] == [
        "다이빙",
        "핸들링",
        "킥",
        "반응속도",
        "스피드",
        "위치선정",
    ]
    # test_parse_player_ability_raises_when_summary_missing
    with pytest.raises(CrawlError):
        parse_player_ability("<div class='ovr'>107</div>")


ABILITY_DETAIL_HTML = (
    ABILITY_HTML
    + """
<span class="position st"><span class="value">103</span></span>
<div class="selector_item tdefault" data-no="2006">잉글랜드</div>
<div class="selector_item tdefault" data-no="0">없음</div>
<div class="selector_item tspecial" data-no="40261">2021 잉글랜드</div>
<div class="compare_block">
  <div class="season"><img src="https://ssl.nexon.com/s2/game/fc/online/obt/externalAssets/new/season/20NG.png"></div>
  <a onclick="GetPlayerCompareForDetail(283246669, 238246669, 1)">비교</a>
</div>
"""
)


ABILITY_EXTRA_HTML = (
    ABILITY_DETAIL_HTML
    + """
<div class="position rw value">107</div>
<div class="selector_item tdefault9" data-no="9">소속 팀컬러</div>
<div class="selector_item tdefault8" data-no="8">강화 팀컬러</div>
<div class="selector_item tspecial7" data-no="7">관계 팀컬러</div>
<a class="selector_item adap0" onclick="DataCenter.GetPlayerAbility(283246669, 1, 0, 0, 1, 0, 1, 0);">1</a>
<a class="selector_item adap4" onclick="DataCenter.GetPlayerAbility(283246669, 1, 4, 0, 1, 0, 1, 0);">5</a>
<a onclick="GetPlayerCompareForDetail(283246669, 283246669, 1)">자기</a>
<a onclick="GetPlayerCompareForDetail(283246669, 253246669, 1)">다른</a>
"""
)


PRICE_HTML = """
<div>시세</div>
<div>현재가</div>
<div>2만 9,800</div>
<script>
var json1 = {"time":["10.17","10.16","10.15"], "value":["1000","980","970"]};
</script>
"""


def test_parse_player_price():
    # test_parse_player_price_three_points_are_int
    parsed = parse_player_price(PRICE_HTML)
    assert len(parsed["points"]) == 3
    assert parsed["points"][0] == {"label": "10.17", "value": 1000}
    assert all(isinstance(point["value"], int) for point in parsed["points"])
    assert parsed["current_text"] == "2만 9,800"
    # test_parse_player_price_raises_when_lengths_differ
    with pytest.raises(CrawlError):
        parse_player_price(
            '<script>var json1 = {"time":["10.17","10.16","10.15"], "value":["1000","1100"]};</script>'
        )
    # test_parse_player_price_raises_when_value_is_not_numeric
    with pytest.raises(CrawlError):
        parse_player_price('<script>var json1 = {"time":["10.17"], "value":["abc"]};</script>')
    # test_parse_player_price_raises_without_json1
    with pytest.raises(CrawlError):
        parse_player_price("<div>시세</div><div>현재가</div><div>2만 9,800</div>")


INFO_HTML = """
<div class="data_detail_club">
  <ul class="data_table">
    <li>
      <span class="td year">2024</span>
      <span class="td club">아스널</span>
      <span class="td rent"></span>
    </li>
  </ul>
</div>
<div class="ranker_record">랭커 정보를 불러올 수 없습니다</div>
"""


def test_parse_player_info():
    # test_parse_player_info_club_row_and_ranker_missing
    parsed = parse_player_info(INFO_HTML)
    assert parsed["career"] == [{"year": "2024", "club": "아스널", "loan": ""}]
    assert parsed["club_career"] == [{"year": "2024", "club": "아스널", "loan": ""}]
    assert parsed["ranker"] is None
    assert parsed["live"] is None
    # test_parse_player_info_live_numbers_and_ranker_row
    parsed = parse_player_info(
        """
        <div class="data_detail_live">
          <div>현재</div><div>112</div>
          <div>최고</div><div>120</div>
          <div>최저</div><div>98</div>
        </div>
        <div class="ranker_record">
          <p>업데이트 일시 2026-10-17 12:00</p>
          <table>
            <thead><tr><th>출전</th><th>득점</th><th>도움</th></tr></thead>
            <tbody><tr><td>10</td><td>3</td><td>2</td></tr></tbody>
          </table>
        </div>
        """
    )
    assert parsed["live"] == {"current": "112", "high": "120", "low": "98"}
    assert parsed["ranker"] == ["10", "3", "2"]


def test_attach_ability_merges_detail_price_and_stored():
    # test_attach_ability_merges_detail_only_on_target_strong
    shared = {"salary": "24", "positions": [{"pos": "RW", "ovr": "107"}]}
    cards = [
        PlayerCard(spid=1, name="부카요 사카", season="HG", strong=1, price=100, photo_url=None, card_meta=shared),
        PlayerCard(spid=1, name="부카요 사카", season="HG", strong=2, price=200, photo_url=None, card_meta=shared),
    ]
    calls = []

    def fetch(spid, strong):
        calls.append((spid, strong))
        return ABILITY_HTML

    def fetch_down(spid, strong):
        raise CrawlError(f"spid {spid} strong {strong} 실패")

    updated, failed = attach_ability(
        cards,
        None,
        fetch,
        fetch_price=fetch_down,
        fetch_info=fetch_down,
    )
    assert calls == [(1, 1)]
    assert failed == ()
    assert updated[0].card_meta["salary"] == "24"
    assert updated[0].card_meta["detail"]["profile"]["main_pos"] == "RW"
    assert "detail" not in updated[1].card_meta
    assert "detail" not in shared
    # test_attach_ability_merges_price_into_detail
    cards = [
        PlayerCard(spid=1, name="부카요 사카", season="HG", strong=1, price=100, photo_url=None, card_meta={"salary": "24"}),
        PlayerCard(spid=1, name="부카요 사카", season="HG", strong=2, price=200, photo_url=None, card_meta={"salary": "24"}),
    ]
    calls = {"ability": [], "price": [], "info": []}

    def fetch(spid, strong):
        calls["ability"].append((spid, strong))
        return ABILITY_HTML

    def fetch_price(spid, strong):
        calls["price"].append((spid, strong))
        return PRICE_HTML

    def fetch_info(spid, strong):
        calls["info"].append((spid, strong))
        return INFO_HTML

    updated, failed = attach_ability(
        cards,
        None,
        fetch,
        fetch_price=fetch_price,
        fetch_info=fetch_info,
    )
    assert calls == {"ability": [(1, 1)], "price": [(1, 1)], "info": [(1, 1)]}
    assert failed == ()
    assert updated[0].card_meta["salary"] == "24"
    price = updated[0].card_meta["detail"]["price"]
    assert len(price["points"]) == 3
    assert price["points"][0]["value"] == 1000
    assert updated[0].card_meta["detail"]["career"][0]["club"] == "아스널"
    assert updated[0].card_meta["detail"]["club_career"][0]["club"] == "아스널"
    assert "detail" not in updated[1].card_meta
    # test_merge_stored_details_attaches_without_list_html
    row = PlayerRow(
        spid=1,
        name="부카요 사카",
        season="HG",
        strong=1,
        price=100,
        photo_url=None,
        card_meta={"salary": "24"},
        crawled_at=datetime(2026, 10, 17, tzinfo=timezone.utc),
    )

    def fetch(spid, strong):
        return ABILITY_HTML

    def fetch_price(spid, strong):
        return PRICE_HTML

    def fetch_info(spid, strong):
        return INFO_HTML

    updated, failed = merge_stored_details(
        [row],
        1,
        fetch,
        fetch_price=fetch_price,
        fetch_info=fetch_info,
    )
    assert failed == ()
    assert updated[0].crawled_at == row.crawled_at
    assert updated[0].card_meta["salary"] == "24"
    assert updated[0].card_meta["detail"]["career"][0]["club"] == "아스널"
    assert len(updated[0].card_meta["detail"]["price"]["points"]) == 3


def test_attach_ability_keeps_card_when_fetch_fails():
    cards = [
        PlayerCard(spid=9, name="사카", season=None, strong=3, price=1, photo_url=None, card_meta={"salary": "24"}),
    ]

    def fetch(spid, strong):
        raise CrawlError(f"spid {spid} strong {strong} 실패")

    updated, failed = attach_ability(
        cards,
        3,
        fetch,
        fetch_price=fetch,
        fetch_info=fetch,
    )
    assert failed == (9,)
    assert updated[0].card_meta == {"salary": "24"}
    assert "detail" not in updated[0].card_meta


def test_attach_ability_keeps_partial_detail(caplog):
    cards = [
        PlayerCard(spid=9, name="사카", season=None, strong=1, price=1, photo_url=None, card_meta={"salary": "24"}),
    ]

    def fetch(spid, strong):
        raise CrawlError("ability down")

    def fetch_price(spid, strong):
        return PRICE_HTML

    def fetch_info(spid, strong):
        raise CrawlError("info down")

    updated, failed = attach_ability(
        cards,
        1,
        fetch,
        fetch_price=fetch_price,
        fetch_info=fetch_info,
    )
    assert failed == ()
    assert updated[0].card_meta["salary"] == "24"
    assert updated[0].card_meta["detail"]["price"]["current_text"] == "2만 9,800"
    assert "profile" not in updated[0].card_meta["detail"]
    assert "PlayerAbility" in caplog.text
    assert "PlayerInfo" in caplog.text


def test_attach_ability_marks_failed_when_every_source_fails():
    cards = [
        PlayerCard(spid=9, name="사카", season=None, strong=3, price=1, photo_url=None, card_meta={"salary": "24"}),
    ]

    def fetch(spid, strong):
        raise CrawlError("ability down")

    def fetch_price(spid, strong):
        raise CrawlError("price down")

    def fetch_info(spid, strong):
        raise CrawlError("info down")

    updated, failed = attach_ability(
        cards,
        3,
        fetch,
        fetch_price=fetch_price,
        fetch_info=fetch_info,
    )
    assert failed == (9,)
    assert updated[0].card_meta == {"salary": "24"}
    assert "detail" not in updated[0].card_meta


def test_player_detail_view_without_detail_is_none():
    view = player_detail_view(
        {
            "spid": 1,
            "name": "사카",
            "season": "HG",
            "strong": 1,
            "price": 10,
            "photo_url": None,
            "card_meta": {
                "salary": "24",
                "base_ovr": "107",
                "positions": [{"pos": "RW", "ovr": "107"}],
                "rating": "9.0",
            },
            "crawled_at": "2026-10-17 12:00",
        },
        [{"strong": 1, "price": 10}, {"strong": 2, "price": 20}],
        active_strong=1,
    )
    assert view["detail"] is None
    assert view["detail_missing"] is True
    assert view["display_ovr"] == "107"
    assert view["display_salary"] == "24"
    assert view["grades"][0]["current"] is True
    assert view["grades"][1]["bp_text"] == "20"


def test_player_detail_view_exposes_total_adaptations_and_compare():
    view = player_detail_view(
        {
            "spid": 1,
            "name": "사카",
            "season": "HG",
            "strong": 3,
            "price": 10,
            "photo_url": None,
            "card_meta": {
                "detail": {
                    "total": "512",
                    "adaptations": [
                        {"text": "1", "grow": 0},
                        {"text": " ", "grow": 1},
                        {"grow": 2},
                        "bad",
                        {"text": "5", "grow": True},
                        {"text": "5", "grow": 4},
                    ],
                    "compare": [
                        {"spid": 238246669, "season": "20NG"},
                        {"spid": "11", "season": "X"},
                        {"spid": 11},
                        {"spid": True},
                    ],
                    "compare_spids": [238246669, "253", 253246669, True],
                }
            },
            "crawled_at": "2026-10-17 12:00",
        },
        [{"strong": 3, "price": 10}],
        active_strong=3,
    )
    assert view["total"] == "512"
    assert view["adaptations"] == [{"text": "1", "grow": 0}, {"text": "5", "grow": 4}]
    assert view["compare"] == [
        {"spid": 238246669, "season": "20NG"},
        {"spid": 11},
    ]
    assert view["compare_spids"] == [238246669, 253246669]

    empty = player_detail_view(
        {
            "spid": 1,
            "name": "사카",
            "season": "HG",
            "strong": 1,
            "price": None,
            "photo_url": None,
            "card_meta": {},
            "crawled_at": "2026-10-17 12:00",
        },
        [],
        active_strong=1,
    )
    assert empty["total"] is None
    assert empty["adaptations"] == []
    assert empty["compare"] == []
    assert empty["compare_spids"] == []


def test_player_detail_view_shows_price_chart_without_profile():
    view = player_detail_view(
        {
            "spid": 1,
            "name": "사카",
            "season": "HG",
            "strong": 1,
            "price": 10,
            "photo_url": None,
            "card_meta": {
                "detail": {
                    "price": {
                        "current_text": "2만 9,800",
                        "points": [
                            {"label": "10.15", "value": 1000},
                            {"label": "10.17", "value": 1234567},
                        ],
                    }
                }
            },
            "crawled_at": "2026-10-17 12:00",
        },
        [{"strong": 1, "price": 10}],
        active_strong=1,
    )
    assert view["profile"] is None
    assert view["detail_missing"] is False
    assert view["summary"] == []
    chart = view["price_chart"]
    assert chart["headline"] == "2만 9,800"
    assert chart["min_text"] == "1,000"
    assert chart["max_text"] == "1,234,567"
    assert chart["first_label"] == "10.15"
    assert chart["last_label"] == "10.17"
    assert chart["polyline"].count(",") == 2
    assert float(chart["max_y"]) < float(chart["min_y"])


def _grade_row(strong: int, detail: dict | None = None) -> PlayerRow:
    meta = {"salary": "24"}
    if detail is not None:
        meta["detail"] = detail
        meta["bp_by_strong"] = {str(level): level * 100 for level in range(1, 14)}
    return PlayerRow(
        spid=1,
        name="부카요 사카",
        season="HG",
        strong=strong,
        price=strong * 100,
        photo_url=None,
        card_meta=meta,
        crawled_at=datetime(2026, 10, 17, tzinfo=timezone.utc),
    )


def test_plan_grade_refresh_covers_one_through_thirteen_and_skips_fresh():
    now = datetime(2026, 10, 17, 12, tzinfo=timezone.utc)
    fresh = {
        "fetched_at": (now - timedelta(hours=1)).isoformat(),
        "position_ovr": [{"pos": "RW", "ovr": "107"}],
        "price": {"points": [{"label": "10.17", "value": 1}]},
    }
    pending = plan_grade_refresh([_grade_row(1), _grade_row(2, fresh)], now)
    assert [row.strong for row in pending] == [1, *range(3, 14)]
    assert pending[1].price == 300
    assert "detail" not in (pending[1].card_meta or {})
