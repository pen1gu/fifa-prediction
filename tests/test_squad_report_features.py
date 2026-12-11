from datetime import date, datetime, timezone
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from app.squad_purchase import _player, judge_purchase, recent_price_points
from app.squad_products import parse_shop_products, parse_efficiency_rates, recommend_products, _on_sale
from app.squad_agent import build_report, _recommendation


def points(values):
    return [{"value": value} for value in values]


@pytest.mark.parametrize('price,values,expected', [
    (90, [100, 98, 97, 96, 95], '지금 검토'),  # exactly -5%
    (97, [100, 98, 97, 96, 95], '지금 검토'),  # lower 40% including boundary
    (98, [100, 98, 97, 96, 95], '가격 확인'),
    (99, [100, 98, 97, 96, 95], '1~3일 관망'),  # upper 20% including boundary
    (102, [100, 101, 102, 103, 105], '1~3일 관망'),  # exactly +5%
    (9600, [10000, 9800, 9700, 9600, 9504], '가격 확인'),  # -4.96% must not round into buy
    (10200, [10000, 10100, 10200, 10300, 10496], '가격 확인'),
    (100, [100, 100, 100, 100, 100], '가격 확인'),
    (90, [110, 105, 100, 90], '판단 보류'),
    (0, [110, 105, 100, 95, 90], '판단 보류'),
])
def test_guidance_thresholds(price, values, expected):
    assert judge_purchase(price, points(values))[0] == expected


def test_only_last_seven_valid_values_count():
    # Very old outlier must not determine the slope or price range.
    assert judge_purchase(80, points([1, 110, 105, 100, 95, 90, 85, 80]))[0] == '지금 검토'
    assert judge_purchase(80, points([True, 0, -1, 110, 100, 90, 80]))[0] == '판단 보류'


def test_official_reverse_history_orders_dates_and_year_boundary():
    data = [
        {'label': '1.02', 'value': 90}, {'label': '12.31', 'value': 100},
        {'label': '1.01', 'value': 95}, {'label': '12.01', 'value': 120},
        {'label': 'invalid', 'value': 100}, {'label': '1.03', 'value': 0},
    ]
    assert recent_price_points(data, today=date(2027, 1, 3)) == [
        {'label': '2026-12-31', 'value': 100}, {'label': '2027-01-01', 'value': 95}, {'label': '2027-01-02', 'value': 90},
    ]


def test_feed_preserves_enhancement_and_report_history():
    card = _player({'state': 1, 'spid': 123, 'buildUp': 9, 'name': '선수', 'pay': 31, 'ovr': 134,
                    'eachPrice': [0, '100', None, 300], 'price': '300'})
    assert card['grade_prices'] == [{'strong': 1, 'price': 100}, {'strong': 3, 'price': 300}]
    assert (card['salary'], card['ovr'], card['strong']) == (31, 134, 9)
    obj = SimpleNamespace(**card, verdict='가격 확인', reason='확인', change_pct=0,
                          price_points=[{'label': '2026-12-11', 'value': 300}])
    report, _ = build_report({'name': '팀', 'formation': '4-3-3', 'cards': [obj], 'total_price': 300,
                              'priced_count': 1, 'buy_count': 0, 'wait_count': 0}, None, None, [], [], now=datetime.now(timezone.utc))
    assert report['cards'][0]['price_points'] == obj.price_points
    assert report['cards'][0]['grade_prices'] == card['grade_prices']


def shop_html(name='DR 9~10강 패키지', reward='DR Top Price 10 (9강) 1개', pid='123', price='1,000 FC'):
    return f'''<ul><li><div class="product-inner"><div class="thumb"><img src="https://fco.dn.nexoncdn.co.kr/product.png"></div><p class="text">{name}</p><p class="price">{price}</p><p class="state limit">구매제한 계정 3회</p><a href="/Shop/View?strPid={pid}">상세</a><div class="date">2026.12.10 ~ 12.30</div></div><div class="detail-new"><div class="component"><div class="system">BP 카드 10억 가능</div></div><div class="component"><div class="system">{reward}</div></div></div></li></ul>'''


def catalog(*products):
    return {'products': list(products), 'checked_at': '2026-12-11 21:00'}


def test_shop_parser_does_not_invent_bp_from_random_pack():
    pack = parse_shop_products(shop_html())[0]
    assert pack['guaranteed_bp'] is None
    assert pack['price_fc'] == 1000
    fixed = parse_shop_products(shop_html(name='BP 카드 500만'))[0]
    assert fixed['guaranteed_bp'] == 5_000_000
    assert not parse_shop_products(shop_html(price='1,000 MP'))
    assert parse_shop_products(shop_html().replace('https://fco.dn.nexoncdn.co.kr/product.png', 'https://evil.test/x.png'))[0]['image_url'] is None


def test_funding_respects_owned_cards_bp_fc_budget_and_limits():
    fixed = parse_shop_products(shop_html(name='BP 카드 500만'))[0]
    cards = [{'name': '보유 선수', 'season': 'DR', 'strong': 9, 'price': 100_000_000, 'held': True},
             {'name': '구매 선수', 'season': 'DR', 'strong': 9, 'price': 20_000_000, 'held': False}]
    result = recommend_products(cards, 5_000_000, 2000, catalog(fixed))
    assert result['shortage_bp'] == 15_000_000
    item = result['products'][0]
    assert (item['quantity'], item['total_fc'], item['remaining_bp']) == (2, 2000, 5_000_000)
    assert recommend_products(cards, 20_000_000, None, catalog(fixed))['products'] == []
    assert recommend_products(cards, 0, 0, catalog(fixed))['products'] == []
    assert recommend_products(cards, 0, None, catalog(fixed))['products'][0]['quantity'] == 3


def test_pack_match_and_unknown_prices_do_not_promise_purchase():
    pack = parse_shop_products(shop_html())[0]
    card = {'name': '선수', 'season': 'DR', 'strong': 9, 'price': None}
    result = recommend_products([card], 0, None, catalog(pack))
    assert result['shortage_bp'] is None
    assert result['products'][0]['grade_match']
    assert result['products'][0]['total_guaranteed_bp'] is None
    assert result['products'][0]['expected_bp'] == 80_000_000
    assert result['products'][0]['estimate_kind'] == 'assumption'
    assert result['products'][0]['matched_players'] == ['선수 9강']
    assert not recommend_products([dict(card, season='RTTF')], 0, None, catalog(pack))['products']


def test_product_endpoint_validation_and_shop_failure(monkeypatch):
    from app.main import app
    client = TestClient(app)
    assert client.post('/datacenter/api/squad-products', json={'cards': []}).status_code == 422
    monkeypatch.setattr('app.datacenter.routes.official_catalog', lambda: (_ for _ in ()).throw(httpx.ConnectError('offline')))
    response = client.post('/datacenter/api/squad-products', json={'cards': [{'name': '선수', 'season': 'DR', 'strong': 9, 'price': 100}]})
    assert response.status_code == 503
    assert '공식 상점' in response.json()['detail']


def test_opinion_rules_use_notice_and_owned_context():
    down = [{'type': '유튜버 의견', 'direction': 'down'}]
    assert _recommendation(False, '지금 검토', down)[0] == '구매 관망'
    assert _recommendation(True, '지금 검토', down)[0] == '보유 재검토'
    assert _recommendation(False, '지금 검토', [{'type': '공식 공지', 'direction': None}])[0] == '공지 확인'


def test_reference_multiplier_price_match_and_explicit_fallback():
    pack = parse_shop_products(shop_html())[0]
    data = catalog(pack)
    data['rates'] = {'123': {'price_fc': 1000, 'bp_per_fc': 98_813, 'source_url': 'https://fc-info.com/products/123'}}
    cards = [{'name': '선수', 'season': 'DR', 'strong': 9, 'price': 150_000_000}]
    result = recommend_products(cards, 0, None, data)
    assert result['products'][0]['expected_bp'] == 98_813_000
    assert result['products'][0]['quantity'] == 2
    assert result['products'][0]['estimate_kind'] == 'reference'
    assert result['combination']['total_fc'] == 2000
    assert result['combination']['expected_bp'] == 197_626_000
    data['rates']['123']['price_fc'] = 999
    fallback = recommend_products(cards, 0, None, data, 70_000)['products'][0]
    assert fallback['expected_bp'] == 70_000_000
    assert fallback['estimate_kind'] == 'assumption'


def test_mixed_combination_is_cheaper_than_repeating_one_product():
    a = parse_shop_products(shop_html(name='DR 선수팩 A', pid='1', price='1,000 FC'))[0]
    b = parse_shop_products(shop_html(name='DR 선수팩 B', pid='2', price='600 FC'))[0]
    data = catalog(a, b)
    data['rates'] = {'1': {'price_fc': 1000, 'bp_per_fc': 100_000, 'source_url': 'https://fc-info.com/products/1'},
                     '2': {'price_fc': 600, 'bp_per_fc': 100_000, 'source_url': 'https://fc-info.com/products/2'}}
    cards = [{'name': '선수', 'season': 'DR', 'strong': 9, 'price': 150_000_000}]
    combo = recommend_products(cards, 0, None, data)['combination']
    assert combo['total_fc'] == 1600
    assert combo['expected_bp'] == 160_000_000
    assert len(combo['items']) == 2
    limited = recommend_products(cards, 0, 1200, data)['combination']
    assert limited['total_fc'] <= 1200
    assert limited['expected_bp'] == 120_000_000
    assert limited['remaining_bp'] == 30_000_000
    for item in limited['items']:
        assert item['quantity'] <= 3


def test_efficiency_html_parser_and_sales_window():
    html = '<table><tr><td>1</td><td></td><td><a href="/products/44743">패키지</a></td><td>14,900</td><td>98,813</td><td>BP14.72억</td></tr></table>'
    assert parse_efficiency_rates(html)['44743']['bp_per_fc'] == 98_813
    assert parse_efficiency_rates('<table></table>') == {}
    now = datetime(2026, 12, 11, tzinfo=timezone.utc)
    assert _on_sale('2026.11.26(목) 08:00 ~ 12.30(수) 23:59', now)
    assert not _on_sale('2026.11.26(목) 08:00 ~ 12.01(수) 23:59', now)
    assert _on_sale('2026.11.26(목) 08:00 ~ 01.01(금) 00:00', now)
