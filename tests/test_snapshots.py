import json
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from app.crawler import (
    CrawlError,
    parse_ability_image_urls,
    parse_daily_html,
    parse_match_record,
    parse_notice_article,
    parse_notice_list,
    parse_player_price,
    parse_season_meta,
    parse_spid_meta,
)
from app.snapshots import KST, next_notice_slot, notice_should_fetch

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _text(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def _json(name: str):
    return json.loads(_text(name))


def test_parse_season_meta_reads_class_name_and_image():
    seasons = parse_season_meta(_json("seasonid.json"))
    assert seasons[0].season_id == 864
    assert seasons[0].class_name == "TK (Team Korea)"
    assert seasons[0].season_img.endswith("tk.png")


def test_parse_season_meta_raises_without_class_name():
    with pytest.raises(CrawlError):
        parse_season_meta([{"seasonId": 864}])


def test_parse_spid_meta_uses_first_three_digits_as_season():
    cards = parse_spid_meta(_json("spid.json"))
    son = next(card for card in cards if card.name == "손흥민")
    assert son.spid == 864200104
    assert son.season_id == 864
    icon = next(card for card in cards if card.spid == 100000051)
    assert icon.season_id == 100


def test_parse_notice_list_reads_first_page_links_only():
    notices = parse_notice_list(_text("notice_list.html"))
    assert [item["title"] for item in notices] == [
        "[원스토어] 포인트백 안내",
        "원스토어 게임 페스타",
    ]
    assert notices[0]["source_url"] == "https://fconline.nexon.com/news/notice/view?n4ArticleSN=6360"
    assert notices[1]["source_url"] == "https://fconline.nexon.com/news/notice/view?n4ArticleSN=6356"
    assert all("n4articlesn=1" not in item["source_url"] for item in notices)


def test_parse_notice_article_reads_date_and_body_without_style():
    parsed = parse_notice_article(_text("notice_view.html"))
    assert parsed["title"] == "[원스토어] 포인트백 안내"
    assert parsed["posted_at"] == datetime(2026, 11, 7, tzinfo=ZoneInfo("Asia/Seoul"))
    assert parsed["body"] == "안녕하세요. 원스토어에서 이벤트를 진행하여 안내드립니다.\n프로모션 기간은 11/7입니다."
    assert "vertical-align" not in parsed["body"]
    assert parsed["images"] == ["https://file.nexon.com/NxFile/Download/FileDownloader.aspx?oidFile=1"]


def test_next_notice_slot_uses_kst_hours():
    assert next_notice_slot(datetime(2026, 11, 7, 5, 59, tzinfo=KST)) == datetime(2026, 11, 7, 6, tzinfo=KST)
    assert next_notice_slot(datetime(2026, 11, 7, 6, tzinfo=KST)) == datetime(2026, 11, 7, 12, tzinfo=KST)
    assert next_notice_slot(datetime(2026, 11, 7, 18, tzinfo=KST)) == datetime(2026, 11, 8, 0, tzinfo=KST)
    assert next_notice_slot(datetime(2026, 11, 7, 23, 30, tzinfo=KST)) == datetime(2026, 11, 8, 0, tzinfo=KST)
    midnight_utc = datetime(2026, 11, 6, 15, tzinfo=timezone.utc)
    assert next_notice_slot(midnight_utc) == datetime(2026, 11, 7, 6, tzinfo=KST)


def test_notice_should_fetch_skips_only_before_the_slot():
    slot = datetime(2026, 11, 7, 18, tzinfo=KST)
    assert notice_should_fetch(None, datetime(2026, 11, 7, 1, tzinfo=KST)) is True
    assert notice_should_fetch(slot, datetime(2026, 11, 7, 17, 59, tzinfo=KST)) is False
    assert notice_should_fetch(slot, slot) is True
    assert notice_should_fetch(slot, datetime(2026, 11, 7, 18, 1, tzinfo=KST)) is True


def test_parse_daily_squad_rows():
    parsed = parse_daily_html("dailysquad", _text("daily_squad.html"))
    assert parsed["snapshot_date"].isoformat() == "2026-11-06"
    titles = [section["title"] for section in parsed["sections"]]
    assert titles == ["포지션", "포메이션", "팀컬러"]
    assert parsed["sections"][0]["rows"][0]["포지션"] == "ST"
    assert parsed["sections"][0]["rows"][0]["이용률"] == "78.1%"
    assert parsed["sections"][0]["rows"][0]["images"] == [
        "https://fco.dn.nexoncdn.co.kr/live/externalAssets/common/position/st.png"
    ]
    assert parsed["sections"][0]["rows"][1]["images"] == []
    assert parsed["sections"][1]["rows"][0] == {
        "포메이션": "4-2-2-2",
        "이용": "2,173명 (39.3%)",
        "images": ["https://fco.dn.nexoncdn.co.kr/live/externalAssets/common/formation/vs_h.png"],
    }
    assert "images" not in parsed["sections"][1]["columns"]
    assert parsed["sections"][2]["rows"][0]["팀컬러"] == "레알 마드리드"
    assert parsed["sections"][2]["rows"][0]["images"] == [
        "https://fco.dn.nexoncdn.co.kr/live/externalAssets/common/teamcolor/crest.png"
    ]


def test_parse_daily_squad_raises_when_formation_missing():
    html = _text("daily_squad.html").replace("formation_list__item", "unused")
    with pytest.raises(CrawlError):
        parse_daily_html("dailysquad", html)


def test_parse_daily_record_table_and_match_query():
    parsed = parse_daily_html("dailyrecord", _text("daily_record.html"))
    assert parsed["match_query"] == {
        "str_date": "2026.11.06",
        "n1_type": "50",
        "start_rank": "1",
        "end_rank": "10000",
    }
    row = parsed["sections"][0]["rows"][0]
    assert row["선수 기본정보"] == "즐라탄"
    assert row["출전"] == "234"
    assert row["공격 포인트"] == "1.8 (417)"
    assert row["images"] == ["https://ssl.nexon.com/s2/game/fc/online/obt/externalAssets/new/season/TK.png"]
    assert "images" not in parsed["sections"][0]["columns"]


def test_parse_match_record_uses_latest_value():
    parsed = parse_match_record(_json("match_record.json"))
    assert parsed["rows"][0] == {"항목": "평균 골 수", "값": "2.8574", "images": []}
    assert all(row["images"] == [] for row in parsed["rows"])
    assert parsed["rows"][-1]["항목"] == "평균 평점"
    assert len(parsed["rows"]) == 42


def test_parse_match_record_raises_when_series_length_differs():
    payload = _json("match_record.json")
    payload["avggoaltot"] = payload["avggoaltot"][:-1]
    with pytest.raises(CrawlError):
        parse_match_record(payload)


def test_parse_daily_trade_and_rank():
    trade = parse_daily_html("dailytrade", _text("daily_trade.html"))
    assert trade["sections"][0]["rows"][0]["선수"] == "크리스티아누 호날두"
    assert trade["sections"][0]["rows"][0]["강화"] == "11"
    assert trade["sections"][0]["rows"][0]["가격"] == "2,880억"
    assert trade["sections"][0]["rows"][0]["images"] == [
        "https://fco.dn.nexoncdn.co.kr/live/externalAssets/common/playersAction/p877020801.png"
    ]
    assert "images" not in trade["sections"][0]["columns"]
    assert trade["sections"][1]["rows"][0]["구단주"] == "피스똘"
    assert trade["sections"][1]["rows"][0]["images"] == []
    rank = parse_daily_html("dailyrank", _text("daily_rank.html"))
    assert rank["sections"][0]["rows"][0] == {
        "순위": "1위",
        "구단주": "TBdfense",
        "기록": "30승",
        "구단가치": "211억 4,630만",
        "images": ["https://fco.dn.nexoncdn.co.kr/live/externalAssets/common/rank/rank1.png"],
    }


def test_parse_ability_image_urls_keeps_cdn_images_only():
    urls = parse_ability_image_urls(_text("player_ability_images.html"))
    assert urls == [
        "https://fco.dn.nexoncdn.co.kr/live/externalAssets/common/players/p864200104.png",
        "https://fco.dn.nexoncdn.co.kr/live/flag/kr.png",
    ]


def test_parse_player_price_fixture():
    parsed = parse_player_price(_text("player_price.html"))
    assert parsed["current_text"] == "2만 9,800"
    assert parsed["points"][0] == {"label": "10.17", "value": 1000}
    assert [point["value"] for point in parsed["points"]] == [1000, 980, 970]
