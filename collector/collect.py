#!/usr/bin/env python3
"""Hourly collector for the launchpad revenue tracker.

Fetches each launchpad's daily fee revenue and the tokens' market caps,
computes the 7-day window figures, and writes site/data/latest.json.

Standard library only. A source that fails keeps its last good data and
is flagged stale, so the site never shows zeros or half-updated numbers.
"""
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'site', 'data', 'latest.json')
UA = ('Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/131.0 Safari/537.36')
KEEP_DAYS = 120  # daily history kept per platform

PLATFORMS = [
    {'id': 'etchy', 'name': 'Etchy', 'ticker': 'ETCHY', 'chain': 'Solana + BTC Runes', 'color': '#F97316',
     'gecko': 'etchy', 'site': 'etchy.fun',
     'note': "Etchy's fee share (etchy.fun)"},
    {'id': 'stonkfun', 'name': 'StonkFun', 'ticker': 'STONK', 'chain': 'Solana', 'color': '#3B82F6',
     'gecko': 'stonk-3', 'site': 'stonkfun.xyz',
     'note': 'total revenue incl. fees paid in $STONK (stonkfun.xyz)'},
    {'id': 'pons', 'name': 'PONS', 'ticker': 'PONS', 'chain': 'Robinhood Chain', 'color': '#22C55E',
     'gecko': 'pons', 'site': 'ponsfamily.com',
     'note': 'protocol revenue (ponsfamily.com)'},
    {'id': 'montra', 'name': 'Montra', 'ticker': 'MONTRA', 'chain': 'Elysium', 'color': '#A78BFA',
     'gecko': 'montra', 'site': 'montramarkets.xyz',
     'note': 'protocol revenue (DefiLlama, matches montramarkets.xyz)'},
]


def get(url, kind='json', tries=3):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': '*/*'})
            with urllib.request.urlopen(req, timeout=40) as r:
                body = r.read().decode('utf-8')
            return json.loads(body) if kind == 'json' else body
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(3 * (i + 1))
    raise RuntimeError(f'{url}: {last}')


def day_of_ts(ts):
    return dt.datetime.fromtimestamp(int(ts), dt.timezone.utc).strftime('%Y-%m-%d')


# ---------- sources: each returns {'YYYY-MM-DD': usd} ----------

def fetch_etchy():
    j = get('https://api.etchy.fun/api/etchy-token/revenue')
    out = {x['d']: float(x['revenueUsd']) for x in j['days']}
    if not out:
        raise RuntimeError('etchy: no days')
    return out


def fetch_stonkfun():
    rows, cursor = [], None
    for _ in range(30):  # full history, 100 days a page
        url = 'https://stonkfun.xyz/api/v2/revenue/daily?limit=100&order=asc'
        if cursor:
            url += '&cursor=' + urllib.parse.quote(cursor)
        j = get(url)
        rows += j['days']
        cursor = (j.get('page') or {}).get('nextCursor')
        if not cursor:
            break
    out = {}
    for x in rows:
        # Site's "Total revenue" = revenue + fees paid in $STONK
        out[x['date']] = float(x.get('revenueUsd') or 0) + float(x.get('stonkQuoteRevenueUsd') or 0)
    if not out:
        raise RuntimeError('stonkfun: no days')
    return out


def fetch_pons():
    html = get('https://ponsfamily.com/analytics', kind='text').replace('\\"', '"')
    k = html.find('"series":[')
    if k < 0:
        raise RuntimeError('pons: series not found in page')
    i = k + len('"series":')
    depth = 0
    for j in range(i, len(html)):
        c = html[j]
        if c == '[':
            depth += 1
        elif c == ']':
            depth -= 1
            if depth == 0:
                break
    series = json.loads(html[i:j + 1])
    out = {day_of_ts(x['timestamp']): float(x['revenueUsd']) for x in series}
    if not out:
        raise RuntimeError('pons: empty series')
    return out


def fetch_montra():
    j = get('https://api.llama.fi/summary/fees/montra?dataType=dailyRevenue')
    out = {day_of_ts(t): float(v) for t, v in j['totalDataChart']}
    if not out:
        raise RuntimeError('montra: empty chart')
    return out


FETCH = {'etchy': fetch_etchy, 'stonkfun': fetch_stonkfun, 'pons': fetch_pons, 'montra': fetch_montra}


def fetch_mcaps():
    ids = ','.join(p['gecko'] for p in PLATFORMS)
    j = get(f'https://api.coingecko.com/api/v3/simple/price?ids={ids}&vs_currencies=usd'
            '&include_market_cap=true&include_last_updated_at=true')
    out = {}
    for p in PLATFORMS:
        x = j.get(p['gecko']) or {}
        mc = x.get('usd_market_cap')
        if not mc or mc <= 0:
            raise RuntimeError(f"coingecko: no market cap for {p['gecko']}")
        out[p['id']] = {'mcap': float(mc), 'price': float(x.get('usd') or 0),
                        'at': int(x.get('last_updated_at') or time.time())}
    return out


# ---------- main ----------

def main():
    now = dt.datetime.now(dt.timezone.utc)
    prev = {}
    if os.path.exists(OUT):
        try:
            prev = json.load(open(OUT))
        except Exception:  # noqa: BLE001
            prev = {}
    prev_p = {p['id']: p for p in prev.get('platforms', [])}
    errors = []

    daily, fetched_at, stale = {}, {}, {}
    for p in PLATFORMS:
        pid = p['id']
        try:
            daily[pid] = FETCH[pid]()
            fetched_at[pid] = now.isoformat()
            stale[pid] = False
        except Exception as e:  # noqa: BLE001
            errors.append(f'{pid}: {e}')
            old = prev_p.get(pid)
            if not old:
                print('FATAL: no data and no previous data for', pid, e, file=sys.stderr)
                sys.exit(1)
            daily[pid] = {r['d']: r['usd'] for r in old['daily']}
            fetched_at[pid] = old.get('fetchedAt')
            stale[pid] = True

    try:
        mcaps = fetch_mcaps()
        mcap_stale = False
    except Exception as e:  # noqa: BLE001
        errors.append(f'coingecko: {e}')
        if not prev_p:
            print('FATAL: no market caps', e, file=sys.stderr)
            sys.exit(1)
        mcaps = {pid: {'mcap': o['mcap'], 'price': o.get('price', 0), 'at': o['mcapAt']} for pid, o in prev_p.items()}
        mcap_stale = True

    # Window end = latest complete UTC day that every source has reported.
    yesterday = (now - dt.timedelta(days=1)).date()
    end = yesterday
    for _ in range(4):
        if all(end.isoformat() in daily[p['id']] for p in PLATFORMS):
            break
        end -= dt.timedelta(days=1)
    else:
        print('FATAL: sources have no common recent day', file=sys.stderr)
        sys.exit(1)

    def rng(a, n):
        return [(a + dt.timedelta(days=i)).isoformat() for i in range(n)]

    start = end - dt.timedelta(days=6)
    win = rng(start, 7)
    prevwin = rng(start - dt.timedelta(days=7), 7)
    context = (start - dt.timedelta(days=1)).isoformat()

    plats = []
    for p in PLATFORMS:
        pid = p['id']
        d = daily[pid]
        first = min(d)
        # A day inside the source's history with no row means no revenue that day.
        val = lambda day: d.get(day, 0.0) if day >= first else None  # noqa: E731
        rev7 = sum(val(x) or 0 for x in win)
        prev7_vals = [val(x) for x in prevwin]
        prev7 = None if any(v is None for v in prev7_vals) else sum(prev7_vals)
        hist = sorted((k, v) for k, v in d.items() if k <= end.isoformat())
        best = max(hist, key=lambda kv: kv[1])
        mc = mcaps[pid]
        plats.append({
            **{k: p[k] for k in ('id', 'name', 'ticker', 'chain', 'color', 'site', 'note')},
            'logo': f'assets/logo_{pid}.png',
            'daily': [{'d': k, 'usd': round(v, 2)} for k, v in hist[-KEEP_DAYS:]],
            'window': [round(val(x) or 0, 2) for x in [context] + win],
            'rev7': round(rev7, 2),
            'prev7': None if prev7 is None else round(prev7, 2),
            'wow': None if not prev7 else rev7 / prev7 - 1,
            'latest': round(val(end.isoformat()) or 0, 2),
            'best': {'d': best[0], 'usd': round(best[1], 2)},
            'latestIsRecord': best[0] == end.isoformat(),
            'mcap': mc['mcap'], 'price': mc['price'], 'mcapAt': mc['at'],
            'multiple': mc['mcap'] / (rev7 * 52) if rev7 > 0 else None,
            'per1m': rev7 / (mc['mcap'] / 1e6),
            'fetchedAt': fetched_at[pid], 'stale': stale[pid],
        })

    R = sum(x['rev7'] for x in plats)
    M = sum(x['mcap'] for x in plats)
    for x in plats:
        x['revShare'] = x['rev7'] / R if R else 0
        x['mcapShare'] = x['mcap'] / M

    data = {
        'generatedAt': now.isoformat(),
        'window': {'context': context, 'start': start.isoformat(), 'end': end.isoformat(),
                   'days': [context] + win, 'prevStart': prevwin[0], 'prevEnd': prevwin[-1]},
        'totals': {'rev7': R, 'mcap': M},
        'mcapAt': max(x['mcapAt'] for x in plats), 'mcapStale': mcap_stale,
        'errors': errors,
        'platforms': plats,
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    tmp = OUT + '.tmp'
    with open(tmp, 'w') as fh:
        json.dump(data, fh, indent=1)
    os.replace(tmp, OUT)
    print(f"window {start}..{end}  total ${R:,.0f}  errors: {errors or 'none'}")
    for x in plats:
        print(f"  {x['name']:9} rev7 ${x['rev7']:>10,.0f}  mcap ${x['mcap']/1e6:6.2f}M  "
              f"mult {x['multiple'] and round(x['multiple'], 2)}x  stale={x['stale']}")


if __name__ == '__main__':
    main()
