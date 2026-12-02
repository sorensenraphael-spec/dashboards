"""Dec(Y) MATIF minus Dec(Y) CBOT, January(Y-1) through expiry.

2026-12-02: add two-year calendar-aligned seasonality. Completed references
require >=430 matched days, all 24 months, a start by Jan 15 and end in December.
Only derived spreads are published; raw Norgate settlements stay on the host.
"""
import argparse
import csv
import datetime as dt
import io
import json
import math
from collections import defaultdict
from pathlib import Path
from statistics import mean

from build_data import FX, BU_PER_TONNE

WHEAT = Path(__file__).resolve().parents[1]


def seasonal_day(day, year):
    # A 366-day template for EACH year keeps dates aligned across leap years.
    return (day.year - (year - 1)) * 366 + (dt.date(2000, day.month, day.day) - dt.date(2000, 1, 1)).days


def load_matif(root, today):
    archive = json.loads((root / 'data/source/matif_december_history.json').read_text(encoding='utf-8'))
    rows = {}
    for s in archive['series']:
        y = s['year']
        assert s['contract'] == f'MLZ{y % 100:02d}'
        for date, price in s['points']:
            key = (y, date)
            assert key not in rows, ('Duplicate archived MATIF settlement', key)
            rows[key] = price
    path = root / 'data/source/matif_all_contracts.csv'
    seen = set()
    for r in csv.DictReader(io.StringIO(path.read_text(encoding='utf-8-sig'))):
        if r['month'] != 'Dec':
            continue
        y = int(r['delivery_year'])
        assert r['contract'] == f'MLZ{y % 100:02d}'
        key = (y, r['date'])
        assert key not in seen, ('Duplicate current MATIF settlement', key)
        seen.add(key)
        rows[key] = float(r['matif_eur_t'])  # official revisions override archive
    result = {}
    for (y, text), price in rows.items():
        day = dt.date.fromisoformat(text)
        assert math.isfinite(price) and price > 0
        if dt.date(y-1, 1, 1) <= day <= min(today, dt.date(y, 12, 31)):
            result[y, day] = price
    return result, archive


def load_cbot(years, today, cached=None):
    rows = {}
    if cached:
        series = json.loads(cached.read_text(encoding='utf-8'))['series']
    else:
        import norgatedata as nd
        series = []
        for y in years:
            symbol = f'ZW-{y}Z'
            frame = nd.price_timeseries(symbol, start_date=f'{y-1}-01-01',
                end_date=min(today, dt.date(y, 12, 31)).isoformat(), timeseriesformat='pandas-dataframe')
            if frame is None or frame.empty:
                continue
            series.append({'year': y, 'contract': symbol,
                'points': [[t.date().isoformat(), float(p)] for t, p in zip(frame.index, frame['Close'])]})
    for s in series:
        y = s['year']
        assert s['contract'] == f'ZW-{y}Z'
        for text, price in s['points']:
            day = dt.date.fromisoformat(text)
            key = (y, day)
            assert key not in rows and math.isfinite(price) and price > 0
            if dt.date(y-1, 1, 1) <= day <= min(today, dt.date(y, 12, 31)):
                rows[key] = price
    return rows


def build(matif, cbot, fx, today):
    groups = defaultdict(list)
    for (year, day), m in sorted(matif.items()):
        if (year, day) not in cbot:
            continue
        rate, _, _ = fx.at(day)
        if rate is None:
            continue
        rate = float(rate)
        usdt = cbot[year, day] / 100 * float(BU_PER_TONNE)
        groups[year].append({'date': day.isoformat(), 'x': seasonal_day(day, year),
            'eur': round(m - usdt / rate, 4), 'usd': round(m * rate - usdt, 4)})
    series = []
    for year, points in sorted(groups.items()):
        weeks = defaultdict(list)
        for p in points:
            weeks[p['x'] // 7].append(p)
        months = {p['date'][:7] for p in points}
        complete = (year < today.year and len(points) >= 430 and len(months) == 24
            and points[0]['date'] <= f'{year-1}-01-15' and points[-1]['date'] >= f'{year}-12-01')
        series.append({'year': year, 'complete': complete, 'points': points,
            'weeks': [{'w': w, 'x': w * 7 + 3, 'first': ps[0]['date'], 'last': ps[-1]['date'],
                'eur': round(mean(p['eur'] for p in ps), 4),
                'usd': round(mean(p['usd'] for p in ps), 4)} for w, ps in sorted(weeks.items())]})
    if not series:
        raise ValueError('No same-date December MATIF/CBOT settlements with eligible FX')
    return {'schemaVersion': 1, 'currentYear': today.year + 1, 'asOf': max(s['points'][-1]['date'] for s in series),
        'series': series,
        'method': 'Fixed December(Y) minus December(Y), January(Y-1) through last same-date settlement. Calendar-aligned two-year axis; no futures forward filling. ECB FX age <=3 days. Derived spreads in EUR/t and USD/t.',
        'sources': {'matif': 'Edge workbook and official Euronext settlements', 'cbot': 'Norgate individual ZW December settlements',
            'fx': 'ECB USD per EUR', 'matifAsOf': max(d for y, d in matif).isoformat(),
            'cbotAsOf': max(d for y, d in cbot).isoformat(), 'fxAsOf': max(fx.days).isoformat()}}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', type=Path, default=WHEAT)
    p.add_argument('--cbot-json', type=Path, help='Private extracted settlements for offline rebuilding')
    p.add_argument('--as-of', type=dt.date.fromisoformat, default=dt.datetime.now(dt.timezone.utc).date())
    args = p.parse_args()
    matif, archive = load_matif(args.root, args.as_of)
    cbot = load_cbot(sorted({y for y, d in matif}), args.as_of, args.cbot_json)
    data = build(matif, cbot, FX(args.root / 'data/source/eurusd_ecb.csv', args.as_of), args.as_of)
    data['sources']['workbookSha256'] = archive['workbookSha256']
    target = args.root / 'december_spread.json'
    pending = target.with_suffix('.json.pending')
    pending.write_text(json.dumps(data, separators=(',', ':'), allow_nan=False) + '\n', encoding='utf-8')
    pending.replace(target)
    print(json.dumps({'asOf': data['asOf'], 'currentYear': data['currentYear'], 'coverage': [
        {'year': s['year'], 'days': len(s['points']), 'first': s['points'][0]['date'],
         'last': s['points'][-1]['date'], 'complete': s['complete']} for s in data['series']]}))


if __name__ == '__main__':
    main()
