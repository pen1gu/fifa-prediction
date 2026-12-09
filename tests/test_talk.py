from datetime import date, datetime
from decimal import Decimal

import pytest

from app.crawler import CrawlError, parse_talk_page, resolve_talk_date
from app.snapshots import KST, next_talk_slot, talk_should_fetch

TODAY = date(2026, 11, 11)

TALK_HTML = """
<section class="now" id="e1112">
  <header class="now-h">
    <p class="when"><b class="num">11.12</b></p>
  </header>
  <h2>강화 확률 조정 <span class="est">예상</span></h2>
  <p class="what">공식 예고가 있다. <a href="https://fconline.nexon.com/news/notice/view?n4ArticleSN=1">공지</a></p>
  <ul class="stc s-up">
    <li class="sh up">오른다 <b class="num">1</b></li>
    <li>
      <p class="sn"><b>미리</b> <span class="num">11.10 영상</span> <span class="tg">수비수</span></p>
      <p class="q">곧 오른다</p>
      <a class="play" href="https://www.youtube.com/watch?v=soonvid&t=3" data-play="soonvid" data-t="3" data-ch="miri" data-title="예정 영상"></a>
    </li>
  </ul>
</section>
<section class="past">
  <ol class="evs">
    <li class="ev" id="e1105">
      <button class="ev-row" type="button">
        <span class="d"><b class="num">11.05</b></span>
        <span class="tt"><b>강화 이벤트</b><small>지난 설명</small></span>
        <span class="r">+3.6%</span>
      </button>
      <div class="ev-body">
        <p class="src">시장 지수 11.04 → 11.07 · <a href="https://www.youtube.com/watch?v=src1">감스트</a></p>
        <ul class="ql">
          <li>
            <i class="ar up"></i>
            <p class="sn"><b>감스트</b> <span class="num">11.06 영상</span> <span class="tg">공격수</span></p>
            <p class="q">오른다</p>
            <a class="play" href="https://www.youtube.com/watch?v=upvid&t=15" data-play="upvid" data-t="15" data-ch="gamst" data-title="상승 영상"></a>
          </li>
          <li>
            <i class="ar down"></i>
            <p class="sn"><b>철수</b> <span class="num">11.07 영상</span></p>
            <p class="q">내린다</p>
            <a class="play" href="https://www.youtube.com/watch?v=downvid&t=40" data-play="downvid" data-t="40" data-ch="cs" data-title="하락 영상"></a>
          </li>
        </ul>
      </div>
    </li>
  </ol>
</section>
<section class="season">
  <h2><img alt="SHOULD_NOT_APPEAR" src="https://fconlab.com/static/season/26tots.png"> 26 TOTS</h2>
  <a class="pin up" href="https://www.youtube.com/watch?v=pinvid&t=8" data-play="pinvid" data-t="8" data-ch="mj" data-title="시즌 영상" title="엠제이 TV 9.22: 시즌 인용" style="left:12%;top:40%">
    <img alt="엠제이 TV" src="https://fconlab.com/ch/mj.png">
  </a>
</section>
"""


def _by_key(events, key: str):
    return next(event for event in events if event.event_key == key)


def test_parse_talk_page_reads_upcoming_past_and_season():
    events = parse_talk_page(TALK_HTML, TODAY)
    assert [event.event_key for event in events] == ["e1112", "e1105", "26tots"]

    upcoming = _by_key(events, "e1112")
    assert upcoming.kind == "upcoming"
    assert upcoming.event_on == date(2026, 11, 12)
    assert upcoming.title == "강화 확률 조정"
    assert "예상" not in upcoming.title
    assert upcoming.expected is True
    assert upcoming.detail == "공식 예고가 있다. 공지"
    assert upcoming.source_name == "공지"
    assert upcoming.source_url == "https://fconline.nexon.com/news/notice/view?n4ArticleSN=1"
    assert len(upcoming.quotes) == 1
    assert upcoming.quotes[0].direction == "up"
    assert upcoming.quotes[0].channel_name == "미리"
    assert upcoming.quotes[0].spoken_on == date(2026, 11, 10)
    assert upcoming.quotes[0].subject == "수비수"
    assert upcoming.quotes[0].quote == "곧 오른다"
    assert upcoming.quotes[0].video_id == "soonvid"
    assert upcoming.quotes[0].video_url == "https://www.youtube.com/watch?v=soonvid&t=3"

    past = _by_key(events, "e1105")
    assert past.kind == "past"
    assert past.event_on == date(2026, 11, 5)
    assert past.title == "강화 이벤트"
    assert past.detail == "지난 설명"
    assert past.index_pct == Decimal("3.6")
    assert past.index_from == date(2026, 11, 4)
    assert past.index_to == date(2026, 11, 7)
    assert past.source_name == "감스트"
    assert past.source_url == "https://www.youtube.com/watch?v=src1"
    assert [quote.direction for quote in past.quotes] == ["up", "down"]
    up, down = past.quotes
    assert up.channel_name == "감스트"
    assert up.spoken_on == date(2026, 11, 6)
    assert up.subject == "공격수"
    assert up.quote == "오른다"
    assert up.video_id == "upvid"
    assert up.start_sec == 15
    assert up.channel_code == "gamst"
    assert up.video_title == "상승 영상"
    assert up.video_url == "https://www.youtube.com/watch?v=upvid&t=15"
    assert down.channel_name == "철수"
    assert down.subject is None
    assert down.quote == "내린다"
    assert down.video_url == "https://www.youtube.com/watch?v=downvid&t=40"

    negative = parse_talk_page(TALK_HTML.replace("+3.6%", "-0.5%"), TODAY)
    assert _by_key(negative, "e1105").index_pct == Decimal("-0.5")
    plain = TALK_HTML.replace(
        '<a href="https://www.youtube.com/watch?v=src1">감스트</a>',
        "넥슨 공지",
    )
    plain_past = _by_key(parse_talk_page(plain, TODAY), "e1105")
    assert plain_past.source_name == "넥슨 공지"
    assert plain_past.source_url is None

    season = _by_key(events, "26tots")
    assert season.kind == "season"
    assert season.title == "26 TOTS"
    assert "SHOULD_NOT_APPEAR" not in season.title
    assert season.event_on is None
    assert season.detail is None
    assert season.expected is False
    assert season.source_name is None
    assert season.source_url is None
    assert season.index_from is None
    assert season.index_to is None
    assert season.index_pct is None
    assert len(season.quotes) == 1
    pin = season.quotes[0]
    assert pin.direction == "up"
    assert pin.channel_name == "엠제이 TV"
    assert pin.spoken_on == date(2026, 9, 22)
    assert pin.subject is None
    assert pin.quote == "시즌 인용"
    assert pin.video_id == "pinvid"
    assert pin.start_sec == 8
    assert pin.channel_code == "mj"
    assert pin.video_title == "시즌 영상"
    assert pin.video_url == "https://www.youtube.com/watch?v=pinvid&t=8"


def test_parse_talk_page_errors_and_missing_upcoming():
    # test_parse_talk_page_allows_missing_upcoming_section
    start = TALK_HTML.index('<section class="past">')
    events = parse_talk_page(TALK_HTML[start:], TODAY)
    assert [event.event_key for event in events] == ["e1105", "26tots"]
    # test_parse_talk_page_raises_when_body_empty
    with pytest.raises(CrawlError):
        parse_talk_page("", TODAY)
    # test_parse_talk_page_raises_when_quote_has_no_video_id
    html = TALK_HTML.replace('data-play="upvid"', 'data-play=""', 1)
    with pytest.raises(CrawlError):
        parse_talk_page(html, TODAY)


def test_talk_date_and_slot():
    # test_resolve_talk_date_keeps_this_year_until_the_date_is_far_ahead
    assert resolve_talk_date("9.22", date(2026, 11, 11)) == date(2026, 9, 22)
    assert resolve_talk_date("11.12", date(2027, 1, 5)) == date(2026, 11, 12)
    # test_next_talk_slot_is_once_a_day_at_kst_18
    assert next_talk_slot(datetime(2026, 11, 11, 17, 59, tzinfo=KST)) == datetime(2026, 11, 11, 18, tzinfo=KST)
    assert next_talk_slot(datetime(2026, 11, 11, 18, tzinfo=KST)) == datetime(2026, 11, 12, 18, tzinfo=KST)
    assert next_talk_slot(datetime(2026, 11, 11, 23, 30, tzinfo=KST)) == datetime(2026, 11, 12, 18, tzinfo=KST)
    # test_talk_should_fetch_skips_only_before_the_slot
    slot = datetime(2026, 11, 11, 18, tzinfo=KST)
    assert talk_should_fetch(None, datetime(2026, 11, 11, 1, tzinfo=KST)) is True
    assert talk_should_fetch(slot, datetime(2026, 11, 11, 17, 59, tzinfo=KST)) is False
    assert talk_should_fetch(slot, slot) is True


