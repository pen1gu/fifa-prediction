"""Observed squad totals and a rebased seven-calendar-day team index."""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

KST = ZoneInfo('Asia/Seoul')


def clean_history(rows, *, today: date, days: int = 60) -> list[dict]:
    values = {}
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        try:
            observed = date.fromisoformat(str(row.get('date', '')))
        except ValueError:
            continue
        amount = row.get('value')
        if type(amount) is not int or amount <= 0 or not today - timedelta(days=days-1) <= observed <= today:
            continue
        values[observed.isoformat()] = amount
    return [{'date': day, 'value': values[day]} for day in sorted(values)]


def official_squad_history(info: dict, current_total: int | None, *, today: date | None = None) -> list[dict]:
    today = today or datetime.now(KST).date()
    rows = []
    for item in info.get('SquadPrice', []) if isinstance(info.get('SquadPrice'), list) else []:
        if not isinstance(item, dict):
            continue
        try:
            raw = item.get('totalPrice')
            amount = int(raw.replace(',', '')) if isinstance(raw, str) else raw
        except ValueError:
            continue
        rows.append({'date': item.get('date'), 'value': amount})
    if type(current_total) is int and current_total > 0:
        rows.append({'date': today.isoformat(), 'value': current_total})
    return clean_history(rows, today=today)


def merge_squad_history(result: dict, previous: dict | None, *, today: date) -> list[dict]:
    signature = sorted((c.spid, c.strong) for c in result['cards'])
    previous_signature = sorted((c.get('spid'), c.get('strong')) for c in (previous or {}).get('cards', []))
    old = (previous or {}).get('value_history', []) if signature == previous_signature else []
    fresh = result.get('value_history', [])
    return clean_history((old if isinstance(old, list) else []) + (fresh if isinstance(fresh, list) else []), today=today)


def weekly_squad_index(report: dict | None, *, today: date | None = None) -> dict | None:
    if not report:
        return None
    today = today or datetime.now(KST).date()
    points = clean_history(report.get('value_history'), today=today, days=7)
    if not points:
        return {'points': [], 'observations': 0, 'ready': False, 'name': report.get('name') or '내 팀'}
    first, last = points[0], points[-1]
    baseline = first['value']
    for point in points:
        point['index'] = round(point['value'] / baseline * 1000, 2)
    delta = last['value'] - baseline
    change = delta / baseline * 100
    start = today - timedelta(days=6)
    return {'points': points, 'observations': len(points), 'ready': len(points) >= 2,
            'name': report.get('name') or '내 팀', 'latest_value': last['value'],
            'index': points[-1]['index'], 'index_delta': round(points[-1]['index'] - 1000, 2),
            'change': round(change, 2), 'delta_bp': delta, 'delta_abs': abs(delta),
            'trend': 'up' if delta > 0 else 'down' if delta < 0 else 'flat',
            'first_date': first['date'], 'last_date': last['date'],
            'window_start': start.isoformat(), 'window_end': today.isoformat(),
            'period_complete': first['date'] == start.isoformat() and last['date'] == today.isoformat(),
            'stale': last['date'] != today.isoformat()}
