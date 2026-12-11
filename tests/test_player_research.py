from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.crawler import parse_talk_page
from app.player_research import (build_candidates, parse_upload_feed, save_snapshot, read_snapshot,
                                 _mentions, _scope, _initial_json, research_view)

NOW = datetime(2026, 12, 11, 12, tzinfo=timezone.utc)


def card(**extra):
    return dict({'spid': 123, 'name': '박지성', 'season': 'UC', 'price': 100, 'photo_url': None,
                 'traits': ['체이서'], 'meta': {}}, **extra)


def notice(**extra):
    return SimpleNamespace(**dict({'title': '특성 밸런스 상향', 'body': '체이서 가속도 효과가 상향됩니다.',
                                  'source_url': 'https://fconline.nexon.com/news/notice/view?n4ArticleSN=1',
                                  'posted_at': NOW - timedelta(days=1)}, **extra))


def quote(**extra):
    return SimpleNamespace(**dict({'channel_name': '존잘벅이', 'spoken_on': NOW.date(), 'subject': 'UC 박지성',
                                  'quote': '이 선수는 좋고 앞으로 가격이 오를 수 있다.', 'direction': 'up',
                                  'video_url': 'https://www.youtube.com/watch?v=abcdefghijk&t=42', 'video_title': '분석'}, **extra))


def video(**extra):
    return dict({'video_id': 'abcdefghijk', 'channel_name': '존잘벅이', 'title': 'UC 박지성 정말 좋다',
                 'description': '', 'published_at': NOW.isoformat(), 'url': 'https://www.youtube.com/watch?v=abcdefghijk',
                 'caption_status': 'unavailable', 'captions': []}, **extra)


def test_traits_require_ownership_and_recent_official_improvement():
    assert build_candidates([card()], [notice()], [], [], moment=NOW)[0]['score'] == 18
    assert not build_candidates([card(traits=[])], [notice()], [], [], moment=NOW)
    assert not build_candidates([card()], [notice(posted_at=NOW-timedelta(days=15))], [], [], moment=NOW)
    assert not build_candidates([card()], [notice(body='체이서 효과가 하향됩니다.')], [], [], moment=NOW)
    # Repeated coverage of the same buff is one event, not three independent buffs.
    repeated = notice(source_url='https://fconline.nexon.com/news/notice/view?n4ArticleSN=2')
    assert build_candidates([card()], [notice(), repeated], [], [], moment=NOW)[0]['score'] == 18


def test_quote_outweighs_title_and_one_speaker_is_not_multiple_confirmations():
    result = build_candidates([card(traits=[])], [], [quote()], [video()], moment=NOW)[0]
    assert result['score'] == 12
    assert result['source_count'] == 1
    assert result['evidence'][0]['kind'] == 'quote'
    videos = [video(video_id=f'other{i:06d}',url=f'https://www.youtube.com/watch?v=other{i:06d}') for i in range(6)]
    result = build_candidates([card(traits=[])], [], [], videos, moment=NOW)[0]
    assert result['score'] == 6
    assert result['signal'] == '관찰 후보'


def test_name_only_is_not_claimed_to_be_exact_season_and_negative_is_visible():
    item = build_candidates([card()], [notice()], [quote(subject='박지성',direction='down',quote='사지 마세요')], [], moment=NOW)[0]
    assert item['score'] == 13
    assert item['risks'][0]['scope'] == '선수명 일치 · 시즌 미확인'
    assert not build_candidates([card()], [], [quote(direction='down')], [], moment=NOW)
    assert not build_candidates([card()], [], [], [video(published_at=(NOW-timedelta(days=16)).isoformat())], moment=NOW)


def test_caption_is_distinct_from_title_and_keeps_video_timestamp():
    v=video(title='팀 교체', captions=[{'start': 42, 'text': 'UC 박지성은 정말 좋다 추천합니다.'}],caption_status='available')
    item=build_candidates([card(traits=[])],[],[],[v],moment=NOW)[0]
    assert item['evidence'][0]['kind']=='caption'
    assert item['evidence'][0]['url'].endswith('&t=42')
    assert item['score']==12


def test_matching_avoids_incidental_names_and_unknown_season():
    assert _mentions('박지성', '드디어 박지성의 플레이를 봤다')
    assert not _mentions('콜', '콜로 무아니')
    assert _scope('EVO_CU', 'EVO-CU 박지성')
    assert not _scope('UC', 'UCL 선수')
    assert not build_candidates([card(name='피파',traits=[])],[],[],[video(title='피파 떡상')],moment=NOW)
    assert not build_candidates([card(name='제가',traits=[])],[],[],[video(title='제가 추천합니다')],moment=NOW)


def test_upload_feed_uses_actual_publication_time_and_verified_channel():
    xml='''<feed xmlns="http://www.w3.org/2005/Atom" xmlns:yt="http://www.youtube.com/xml/schemas/2015" xmlns:media="http://search.yahoo.com/mrss/"><entry><yt:channelId>verified</yt:channelId><yt:videoId>abcdefghijk</yt:videoId><title>선수 평가</title><published>2026-12-10T10:00:00+00:00</published><media:group><media:description>설명</media:description></media:group></entry></feed>'''
    rows=parse_upload_feed(xml,'verified','bong',moment=NOW)
    assert rows[0]['channel_name']=='유봉훈'
    assert rows[0]['published_at']=='2026-12-10T10:00:00+00:00'
    assert rows[0]['caption_status']=='not_checked'
    assert not parse_upload_feed(xml,'other-channel','bong',moment=NOW)
    assert not parse_upload_feed(xml,'verified','bong',moment=NOW+timedelta(days=40))
    assert _initial_json('var ytInitialPlayerResponse = {"captions": {}};','ytInitialPlayerResponse')=={'captions':{}}


def test_pending_market_index_does_not_break_latest_quote_collection():
    from tests.test_talk import TALK_HTML, TODAY
    changed=TALK_HTML.replace('<span class="r">+3.6%</span>', '<span class="r"><small class="wait">11.07 이후</small></span>')
    events=parse_talk_page(changed,TODAY)
    event=next(e for e in events if e.event_key=='e1105')
    assert event.index_pct is None
    assert len(event.quotes)>0


def test_research_snapshots_persist_and_api_returns_empty_state(monkeypatch,tmp_path):
    monkeypatch.setenv('DATABASE_URL', 'sqlite:///'+str(tmp_path/'research.db'))
    save_snapshot('rising:report',{'players':[],'generated_at':NOW.isoformat(),'video_count':0,'channel_count':0,'lookback_days':14})
    assert read_snapshot('rising:report')['players']==[]
    from app.main import app
    response=TestClient(app).get('/datacenter/api/player-research')
    assert response.status_code==200
    assert len(response.json()['channels'])==11
    assert response.json()['report']['players']==[]


def test_ai_video_output_rejects_unknown_targets_and_does_not_invent_season():
    from app.player_research import validate_video_statements
    statements=validate_video_statements({'statements':[
        {'name':'박지성','target_kind':'player','season':None,'sentiment':'positive','summary':'패스가 좋다고 평가','time_sec':12},
        {'name':'프레데터','target_kind':'trait','season':None,'sentiment':'positive','summary':'가속도 개선','time_sec':30},
        {'name':'없는 선수','target_kind':'player','season':None,'sentiment':'positive','summary':'추천','time_sec':0},
        {'name':'자동 수비','target_kind':'trait','sentiment':'positive','summary':'좋다','time_sec':0},
        {'name':'박지성','target_kind':'player','sentiment':'positive','summary':'좋다','time_sec':-2},
    ]},{'박지성'})
    assert len(statements)==2
    assert statements[0]['season'] is None
    v=video(statements=statements,title='팀 리뷰')
    item=build_candidates([card(traits=[])],[],[],[v],moment=NOW)[0]
    assert item['score']==4
    assert item['evidence'][0]['kind']=='ai_video'
    assert item['evidence'][0]['scope']=='선수명 일치 · 시즌 미확인'
    assert item['evidence'][0]['url'].endswith('&t=12')


def test_pack_pulls_are_not_treated_as_creator_recommendations():
    from app.player_research import validate_video_statements
    result=validate_video_statements({'statements':[
        {'name':'박지성','target_kind':'player','season':'UC','sentiment':'positive','summary':'63억에 110억이 떠서 잘 떴다고 평가한다.','time_sec':42},
    ]},{'박지성'})
    assert result==[]
