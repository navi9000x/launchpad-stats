#!/usr/bin/env python3
"""One-off helper, run by hand: daily trading volume per launchpad for the last 30 finished UTC days, for charts.

Not part of the hourly run and not read by the site. Output: site/data/vol30.json.
Each pad says where its volume comes from and whether it is an estimate.
"""
import datetime as dt
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import collect

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, 'site', 'data')
OUT = os.path.join(DATA, 'vol30.json')
UTC = dt.timezone.utc


def devfile(name, key='volumeUsd'):
    j = json.load(open(os.path.join(DATA, name)))
    return {r['d']: float(r[key]) for r in j['daily'] if r.get(key) is not None}


def etchy(budget=480):
    seen, coins = set(), []
    # the list endpoint caps each call, so several sorts and pages are tried, plus every coin the hourly job has ever seen in a top list:
    # a coin that was busy three weeks ago and is quiet now would otherwise be missing from the older days
    try:
        hist = json.load(open(os.path.join(DATA, 'coin_history.json')))['etchy']
        for m in list(hist.get('coins') or {}) + list(hist.get('meta') or {}):
            if m not in seen:
                seen.add(m)
                coins.append(m)
    except Exception as e:  # noqa: BLE001
        print('etchy history', str(e)[:100])
    for q in ('sort=volume&limit=1000', 'sort=mcap&limit=1000', 'sort=volume&limit=200&offset=150', 'sort=volume&limit=200&offset=300', 'sort=volume&limit=200&page=2',
              'sort=trades&limit=1000', 'sort=graduated&limit=1000', 'sort=new&limit=200', 'sort=volume7d&limit=1000', 'sort=volumeAll&limit=1000', 'graduated=true&limit=1000'):
        try:
            got = collect.get('https://api.etchy.fun/api/coins?' + q, tries=1)['coins']
            new = [c['mint'] for c in got if c['mint'] not in seen]
            print('etchy list', q, len(got), 'returned,', len(new), 'new')
            for m in new:
                seen.add(m)
                coins.append(m)
        except Exception as e:  # noqa: BLE001
            print('etchy list', q, str(e)[:100])
    days, read, t0, now = {}, 0, time.time(), time.time()
    last24 = 0.0
    for m in coins:
        if time.time() - t0 > budget:
            break
        try:
            for h in collect.get(f'https://api.etchy.fun/api/coins/{m}/candles?interval=3600', tries=2).get('usd') or []:
                v = float(h['volume'])
                days[collect.day_of_ts(h['time'])] = days.get(collect.day_of_ts(h['time']), 0.0) + v
                if h['time'] >= now - 86400:
                    last24 += v
            read += 1
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.15)
    note = f'{read} of {len(coins)} listed coins read'
    try:
        rep = float(collect.get('https://api.etchy.fun/api/v1/stats')['trading']['volume24hUsd'])
        note += f"; last 24h these coins traded ${last24:,.0f} against ${rep:,.0f} reported by Etchy ({last24 / rep * 100:.0f}%)"
    except Exception:  # noqa: BLE001
        pass
    return days, note


def main():
    now = dt.datetime.now(UTC)
    want = [(now.date() - dt.timedelta(days=i)).isoformat() for i in range(31, 0, -1)]
    cfg = {p['id']: p for f in ('platforms.json', 'platforms_extra.json') for p in json.load(open(os.path.join(ROOT, 'collector', f)))['platforms']}
    pads = {}

    def add(pid, fn, source, est=False):
        try:
            r = fn()
            days, note = r if isinstance(r, tuple) else (r, '')
            pads[pid] = {'name': cfg[pid]['name'], 'ticker': cfg[pid]['ticker'], 'color': cfg[pid]['color'], 'source': source, 'estimate': est, 'note': note,
                         'days': {d: round(days[d], 2) for d in want if d in days}}
            print(pid, len(pads[pid]['days']), 'days', note)
        except Exception as e:  # noqa: BLE001
            pads[pid] = {'name': cfg[pid]['name'], 'error': str(e)[:200]}
            print(pid, 'FAILED', str(e)[:200])

    add('etchy', etchy, "every listed coin's hourly candles, summed per day (api.etchy.fun)")
    add('stonkfun', lambda: {r['date']: float(r.get('feeIncomeUsd') or 0) / 0.01 for r in collect.stonk_daily_raw()},
        'fee income / 1% platform fee (stonkfun.xyz); StonkFun publishes no volume figure', True)
    add('pons', lambda: {collect.day_of_ts(r['timestamp']): float(r.get('volumeUsd') or 0) for r in collect.pons_raw()}, 'ponsfamily.com/analytics')

    def montra():
        rows = collect.montra_get('/api/stats/daily')['days']
        print('montra daily row:', json.dumps(rows[-1])[:400])
        raise RuntimeError('no dollar volume field in the daily rows')
    add('montra', montra, "Montra's API")

    def dexs(slugs):
        out = {}
        for sl in slugs:
            j = collect.get(f'https://api.llama.fi/summary/dexs/{sl}?dataType=dailyVolume')
            for t, v in j['totalDataChart']:
                out[collect.day_of_ts(t)] = out.get(collect.day_of_ts(t), 0.0) + float(v)
        return out
    for pid, name, slugs in (('pump_curve', 'pump.fun (bonding curve)', ['pump.fun']), ('pump_swap', 'PumpSwap', ['pumpswap'])):
        cfg[pid] = {'name': name, 'ticker': 'PUMP', 'color': '#86EFAC'}
        add(pid, lambda slugs=slugs: dexs(slugs), 'DefiLlama DEX volume: ' + ', '.join(slugs))
    add('hookit', lambda: devfile('dev.json'), "every coin's hourly candles (hookit.fun indexer)")
    add('quadra', lambda: devfile('dev_quadra.json'), 'Quadra trades, summed per day')
    add('rings', lambda: devfile('dev_rings.json', 'coinVolumeUsd'), "every coin's daily candles (api.rings.run); $RINGS' own pools not included")
    with open(OUT + '.tmp', 'w') as f:
        json.dump({'generatedAt': now.isoformat(), 'days': want, 'pads': pads}, f, separators=(',', ':'))
    os.replace(OUT + '.tmp', OUT)
    return 0


if __name__ == '__main__':
    sys.exit(main())
