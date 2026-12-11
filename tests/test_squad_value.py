from datetime import date
from types import SimpleNamespace

from app.squad_value import clean_history, official_squad_history, merge_squad_history, weekly_squad_index

TODAY = date(2026, 12, 11)


def test_official_totals_and_todays_current_price_are_sorted_and_deduplicated():
    info={'SquadPrice':[{'date':'2026-12-10','totalPrice':'1,100'}, {'date':'2026-12-09','totalPrice':1000}, {'date':'2026-12-11','totalPrice':1150}]}
    assert official_squad_history(info,1200,today=TODAY)==[
        {'date':'2026-12-09','value':1000},{'date':'2026-12-10','value':1100},{'date':'2026-12-11','value':1200}]
    assert clean_history([{'date':'2026-12-12','value':1300},{'date':'bad','value':100},{'date':'2026-12-10','value':0},{'date':'2026-12-10','value':True}],today=TODAY)==[]


def test_seven_calendar_days_are_indexed_to_1000_without_filling_missing_days():
    result=weekly_squad_index({'name':'내 팀','value_history':[
        {'date':'2026-12-04','value':50}, {'date':'2026-12-05','value':100},
        {'date':'2026-12-07','value':90}, {'date':'2026-12-11','value':120}]},today=TODAY)
    assert result['observations']==3
    assert result['index']==1200
    assert result['index_delta']==200
    assert result['change']==20
    assert result['delta_bp']==20
    assert result['period_complete']
    assert result['window_start']=='2026-12-05'
    assert result['window_end']=='2026-12-11'
    assert [p['date'] for p in result['points']]==['2026-12-05','2026-12-07','2026-12-11']


def test_down_flat_missing_and_stale_history_are_honest():
    for last,trend,change in [(80,'down',-20),(100,'flat',0)]:
        chart=weekly_squad_index({'value_history':[{'date':'2026-12-06','value':100},{'date':'2026-12-10','value':last}]},today=TODAY)
        assert (chart['trend'],chart['change'])==(trend,change)
        assert chart['stale']
        assert not chart['period_complete']
    assert weekly_squad_index(None,today=TODAY) is None
    assert not weekly_squad_index({'value_history':[]},today=TODAY)['ready']
    assert not weekly_squad_index({'value_history':[{'date':'2026-12-11','value':100}]},today=TODAY)['ready']


def test_refresh_keeps_daily_records_only_for_same_squad_composition():
    old={'cards':[{'spid':1,'strong':5}], 'value_history':[{'date':'2026-12-09','value':100}]}
    result={'cards':[SimpleNamespace(spid=1,strong=5)],'value_history':[{'date':'2026-12-11','value':110}]}
    assert len(merge_squad_history(result,old,today=TODAY))==2
    result['cards'][0].strong=6
    assert merge_squad_history(result,old,today=TODAY)==[{'date':'2026-12-11','value':110}]
