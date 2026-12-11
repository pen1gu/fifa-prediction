from datetime import date, datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

from starlette.requests import Request

from app.datacenter.media import player_photo, video_thumbnail
from app.datacenter.routes import datacenter_notices, datacenter_talk


def _request(path):
    return Request({"type": "http", "method": "GET", "path": path, "headers": []})


def test_media_urls_only_use_known_ids_and_players():
    assert video_thumbnail("16Gx-YSIe4I") == "https://i.ytimg.com/vi/16Gx-YSIe4I/hqdefault.jpg"
    assert video_thumbnail("../../bad.png") is None
    assert player_photo("음바페") is not None
    assert player_photo("200억 이상 대장급 카드") is None


def test_talk_and_notice_pages_render_images(monkeypatch):
    # test_talk_page_renders_channel_and_video_images
    event = SimpleNamespace(event_key="test", title="시장 전망", expected=False, event_on=date(2026, 11, 12), index_pct=Decimal("3.6"), source_name="공지", source_url=None, detail="요약")
    quote = SimpleNamespace(event_key="test", direction="up", channel_name="엠제이 TV", channel_code="mj", spoken_on=date(2026, 11, 11), subject="음바페", quote="오를 것 같습니다", video_title="영상 제목", video_url="https://www.youtube.com/watch?v=16Gx-YSIe4I", video_id="16Gx-YSIe4I")
    monkeypatch.setattr("app.datacenter.routes.list_talk_events", lambda: [event])
    monkeypatch.setattr("app.datacenter.routes.list_talk_quotes", lambda: [quote])
    monkeypatch.setattr("app.datacenter.routes.get_talk_schedule", lambda: None)
    html = datacenter_talk(_request("/datacenter/talk")).body.decode()
    assert "i.ytimg.com/vi/16Gx-YSIe4I/hqdefault.jpg" in html
    assert "yt3.googleusercontent.com" in html
    assert "playersAction/p854231747_26.png" in html
    assert "영상 의견 <strong>1</strong>" in html
    # test_notice_page_renders_official_image_and_collapsible_body
    notice = SimpleNamespace(source_url="https://fconline.nexon.com/news/notice/view?n4ArticleSN=1", title="공식 공지", posted_at=datetime(2026, 11, 1, tzinfo=timezone.utc), body="긴 공지 본문", images=["https://file.nexon.com/example.png"], crawled_at=datetime(2026, 11, 2, tzinfo=timezone.utc), interpretation=None)
    monkeypatch.setattr("app.datacenter.routes.list_notices", lambda: [notice])
    monkeypatch.setattr("app.datacenter.routes.get_notice_schedule", lambda: None)
    html = datacenter_notices(_request("/datacenter/notices")).body.decode()
    assert "file.nexon.com/example.png" in html
    assert "notice-details" in html
    assert "긴 공지 본문" in html


