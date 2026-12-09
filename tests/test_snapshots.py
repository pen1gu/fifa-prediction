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
from app.db import NoticeRow
from app.gemini_client import GeminiError
from app.snapshots import KST, interpret_stored_notices, load_notices, next_notice_slot, notice_should_fetch

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _text(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def _json(name: str):
    return json.loads(_text(name))


def test_parse_season_and_spid_meta():
    # test_parse_season_meta_reads_class_name_and_image
    seasons = parse_season_meta(_json("seasonid.json"))
    assert seasons[0].season_id == 864
    assert seasons[0].class_name == "TK (Team Korea)"
    assert seasons[0].season_img.endswith("tk.png")
    # test_parse_season_meta_raises_without_class_name
    with pytest.raises(CrawlError):
        parse_season_meta([{"seasonId": 864}])
    # test_parse_spid_meta_uses_first_three_digits_as_season
    cards = parse_spid_meta(_json("spid.json"))
    son = next(card for card in cards if card.name == "손흥민")
    assert son.spid == 864200104
    assert son.season_id == 864
    icon = next(card for card in cards if card.spid == 100000051)
    assert icon.season_id == 100


def test_parse_notice_list_and_article():
    # test_parse_notice_list_reads_first_page_links_only
    notices = parse_notice_list(_text("notice_list.html"))
    assert [item["title"] for item in notices] == [
        "[원스토어] 포인트백 안내",
        "원스토어 게임 페스타",
    ]
    assert notices[0]["source_url"] == "https://fconline.nexon.com/news/notice/view?n4ArticleSN=6360"
    assert notices[1]["source_url"] == "https://fconline.nexon.com/news/notice/view?n4ArticleSN=6356"
    assert all("n4articlesn=1" not in item["source_url"] for item in notices)
    # test_parse_notice_article_reads_date_and_body_without_style
    parsed = parse_notice_article(_text("notice_view.html"))
    assert parsed["title"] == "[원스토어] 포인트백 안내"
    assert parsed["posted_at"] == datetime(2026, 11, 7, tzinfo=ZoneInfo("Asia/Seoul"))
    assert parsed["body"] == "안녕하세요. 원스토어에서 이벤트를 진행하여 안내드립니다.\n프로모션 기간은 11/7입니다."
    assert "vertical-align" not in parsed["body"]
    assert parsed["images"] == ["https://file.nexon.com/NxFile/Download/FileDownloader.aspx?oidFile=1"]


def test_notice_slot_and_should_fetch():
    # test_next_notice_slot_uses_kst_hours
    assert next_notice_slot(datetime(2026, 11, 7, 5, 59, tzinfo=KST)) == datetime(2026, 11, 7, 6, tzinfo=KST)
    assert next_notice_slot(datetime(2026, 11, 7, 6, tzinfo=KST)) == datetime(2026, 11, 7, 12, tzinfo=KST)
    assert next_notice_slot(datetime(2026, 11, 7, 18, tzinfo=KST)) == datetime(2026, 11, 8, 0, tzinfo=KST)
    assert next_notice_slot(datetime(2026, 11, 7, 23, 30, tzinfo=KST)) == datetime(2026, 11, 8, 0, tzinfo=KST)
    midnight_utc = datetime(2026, 11, 6, 15, tzinfo=timezone.utc)
    assert next_notice_slot(midnight_utc) == datetime(2026, 11, 7, 6, tzinfo=KST)
    # test_notice_should_fetch_skips_only_before_the_slot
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


def test_parse_match_record():
    # test_parse_match_record_uses_latest_value
    parsed = parse_match_record(_json("match_record.json"))
    assert parsed["rows"][0] == {"항목": "평균 골 수", "값": "2.8574", "images": []}
    assert all(row["images"] == [] for row in parsed["rows"])
    assert parsed["rows"][-1]["항목"] == "평균 평점"
    assert len(parsed["rows"]) == 42
    # test_parse_match_record_raises_when_series_length_differs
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


def _posted() -> datetime:
    return datetime(2026, 10, 29, 15, tzinfo=timezone.utc)


def _article(title: str, body: str) -> dict:
    return {
        "title": title,
        "body": body,
        "posted_at": _posted(),
        "images": ["https://img.example/a.png"],
    }


def _stub_notice_load(monkeypatch, articles: dict[str, dict]) -> dict:
    saved: dict = {}
    monkeypatch.setattr("app.snapshots.get_notice_schedule", lambda: None)
    monkeypatch.setattr("app.snapshots.fetch_notice_list", lambda: "list")
    monkeypatch.setattr(
        "app.snapshots.parse_notice_list",
        lambda html: [{"source_url": url} for url in articles],
    )
    monkeypatch.setattr("app.snapshots.fetch_notice_article", lambda url: url)
    monkeypatch.setattr("app.snapshots.parse_notice_article", lambda url: articles[url])

    def upsert(rows):
        saved["rows"] = rows
        return len(rows)

    monkeypatch.setattr("app.snapshots.upsert_notices", upsert)
    monkeypatch.setattr("app.snapshots.save_notice_schedule", lambda next_run_at, last_run_at: None)
    return saved


def _notice_row(source_url: str, title: str) -> NoticeRow:
    return NoticeRow(
        source_url=source_url,
        title=title,
        posted_at=_posted(),
        body=f"{title} 본문",
        images=(),
        crawled_at=_posted(),
    )


def test_load_notices_upserts_interpretation(monkeypatch):
    interpretation = {
        "summary": "주말 상점",
        "periods": [{"label": "판매", "start": "2026-10-29", "end": None}],
        "items": [{"name": "패키지", "per": "1", "reward": "선수"}],
        "model": "gemini-3.5-flash",
        "interpreted_at": "2026-11-01T00:00:00+00:00",
    }
    url = "https://example.com/notice"
    saved = _stub_notice_load(monkeypatch, {url: _article("상점", "본문")})

    def interpret(*, title, posted_at, body, images):
        assert title == "상점"
        assert body == "본문"
        assert images == ("https://img.example/a.png",)
        return interpretation

    monkeypatch.setattr("app.snapshots.interpret_notice", interpret)
    result = load_notices(now=_posted(), force=True)

    assert result.skipped is False
    assert result.fetched == 1
    row = saved["rows"][0]
    assert row.body == "본문"
    assert row.images == ("https://img.example/a.png",)
    assert row.interpretation == interpretation


def test_load_notices_saves_body_when_interpretation_fails(monkeypatch):
    saved = _stub_notice_load(
        monkeypatch,
        {
            "https://example.com/a": _article("하나", "본문하나"),
            "https://example.com/b": _article("둘", "본문둘"),
        },
    )

    def interpret(*, title, posted_at, body, images):
        if title == "하나":
            raise GeminiError("해석 실패")
        return {
            "summary": "둘요약",
            "periods": [],
            "items": [],
            "model": "m",
            "interpreted_at": "2026-11-01T00:00:00+00:00",
        }

    monkeypatch.setattr("app.snapshots.interpret_notice", interpret)
    result = load_notices(now=_posted(), force=True)

    assert result.fetched == 2
    assert saved["rows"][0].body == "본문하나"
    assert saved["rows"][0].interpretation is None
    assert saved["rows"][1].body == "본문둘"
    assert saved["rows"][1].interpretation["summary"] == "둘요약"


def test_interpret_stored_notices_saves_only_successes(monkeypatch):
    rows = [
        _notice_row("https://example.com/a", "하나"),
        _notice_row("https://example.com/b", "둘"),
        _notice_row("https://example.com/c", "셋"),
    ]
    saved: list[tuple[str, dict]] = []

    def fetch_notice_list():
        raise AssertionError("목록을 받지 않는다")

    def save_notice_schedule(*args, **kwargs):
        raise AssertionError("일정을 바꾸지 않는다")

    monkeypatch.setattr("app.snapshots.list_notices", lambda: rows)
    monkeypatch.setattr("app.snapshots.fetch_notice_list", fetch_notice_list)
    monkeypatch.setattr("app.snapshots.save_notice_schedule", save_notice_schedule)

    def interpret(*, title, posted_at, body, images):
        if title == "둘":
            raise GeminiError("실패")
        return {
            "summary": title,
            "periods": [],
            "items": [],
            "model": "m",
            "interpreted_at": "2026-11-01T00:00:00+00:00",
        }

    monkeypatch.setattr("app.snapshots.interpret_notice", interpret)
    monkeypatch.setattr(
        "app.snapshots.save_notice_interpretation",
        lambda source_url, interpretation: saved.append((source_url, interpretation)),
    )

    assert interpret_stored_notices() == 2
    assert [item[0] for item in saved] == ["https://example.com/a", "https://example.com/c"]
    assert saved[0][1]["summary"] == "하나"
    assert saved[1][1]["summary"] == "셋"
