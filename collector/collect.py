#!/usr/bin/env python3
"""Hourly collector for the launchpad scorecard.

Reads collector/platforms.json, fetches each launchpad's daily revenue and
its token's market cap, runs cross-checks against independent sources, and
writes:
  site/data/latest.json        everything the site renders
  site/data/mcap_history.json  daily market-cap closes (kept between runs)

Standard library only. A source that fails keeps its last good data and is
flagged stale, so the site never shows zeros or half-updated numbers.
"""
import datetime as dt
import json
import os
import statistics
import sys
import time
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = os.path.join(ROOT, 'collector', 'platforms.json')
OUT = os.path.join(ROOT, 'site', 'data', 'latest.json')
MCAP_FILE = os.path.join(ROOT, 'site', 'data', 'mcap_history.json')
UA = ('Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/131.0 Safari/537.36')
CG_KEY = os.environ.get('COINGECKO_API_KEY', '').strip()
WEEKS = 12          # weekly table depth
SLEEP = time.sleep  # patched in tests


# ---------------------------------------------------------------- http

def get(url, kind='json', tries=3, headers=None):
    last = None
    for i in range(tries):
        try:
            h = {'User-Agent': UA, 'Accept': '*/*'}
            h.update(headers or {})
            with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=45) as r:
                body = r.read().decode('utf-8')
            return json.loads(body) if kind == 'json' else body
        except Exception as e:  # noqa: BLE001
            last = e
            code = getattr(e, 'code', None)
            SLEEP(20 * (i + 1) if code == 429 else 3 * (i + 1))
    raise RuntimeError(f'{url.split("?")[0]}: {last}')


def cg(path):
    base = 'https://api.coingecko.com/api/v3'
    return get(base + path, headers={'x-cg-demo-api-key': CG_KEY} if CG_KEY else None)


def day_of_ts(ts):
    return dt.datetime.fromtimestamp(int(ts), dt.timezone.utc).strftime('%Y-%m-%d')


def dshift(day, n):
    return (dt.date.fromisoformat(day) + dt.timedelta(days=n)).isoformat()


# ---------------------------------------------------------------- sources
# Each returns {'YYYY-MM-DD': usd}. Results are cached per run.

_cache = {}


def cached(key, fn):
    if key not in _cache:
        try:
            _cache[key] = ('ok', fn())
        except Exception as e:  # noqa: BLE001
            _cache[key] = ('err', e)
    status, val = _cache[key]
    if status == 'err':
        raise val
    return val


def etchy_raw():
    return cached('etchy', lambda: get('https://api.etchy.fun/api/etchy-token/revenue'))


def src_etchy(_cfg):
    j = etchy_raw()
    out = {x['d']: float(x['revenueUsd']) for x in j['days']}
    if not out:
        raise RuntimeError('etchy: no days')
    return out


def llama(slug, data_type):
    def f():
        j = get(f'https://api.llama.fi/summary/fees/{urllib.parse.quote(slug)}?dataType={data_type}')
        return {day_of_ts(t): float(v) for t, v in j['totalDataChart']}
    return cached(f'llama:{slug}:{data_type}', f)


def llama_sum(slugs, data_type):
    out = {}
    series = [llama(s, data_type) for s in slugs]
    # Only days every slug has reported count (a lagging slug would undercount).
    last_common = min(max(s) for s in series)
    for s in series:
        for d, v in s.items():
            if d <= last_common:
                out[d] = out.get(d, 0.0) + v
    if not out:
        raise RuntimeError(f'defillama {slugs}: empty')
    return out


def src_defillama(cfg):
    return llama_sum(cfg['revenue']['slugs'], 'dailyRevenue')


def stonk_daily_raw():
    def f():
        rows, cursor = [], None
        for _ in range(30):
            url = 'https://stonkfun.xyz/api/v2/revenue/daily?limit=100&order=asc'
            if cursor:
                url += '&cursor=' + urllib.parse.quote(cursor)
            j = get(url)
            rows += j['days']
            cursor = (j.get('page') or {}).get('nextCursor')
            if not cursor:
                break
        return rows
    return cached('stonk_daily', f)


def pons_raw():
    def f():
        html = get('https://ponsfamily.com/analytics', kind='text').replace('\\"', '"')
        k = html.find('"series":[')
        if k < 0:
            raise RuntimeError('pons: series not found in page')
        i = k + len('"series":')
        depth = 0
        for j in range(i, len(html)):
            if html[j] == '[':
                depth += 1
            elif html[j] == ']':
                depth -= 1
                if depth == 0:
                    break
        return json.loads(html[i:j + 1])
    return cached('pons', f)


def src_pons(_cfg):
    out = {day_of_ts(x['timestamp']): float(x['revenueUsd']) for x in pons_raw()}
    if not out:
        raise RuntimeError('pons: empty series')
    return out


SOURCES = {'etchy': src_etchy, 'defillama': src_defillama, 'pons': src_pons}


# ---------------------------------------------------------------- burns
# Each returns the all-time number of the platform token burned, in tokens,
# as reported by the project itself.

def burn_etchy():
    return int(etchy_raw()['totals']['burnedUnits']) / 1e6          # ETCHY has 6 decimals


def burn_stonkfun():
    j = cached('stonk_summary', lambda: get('https://stonkfun.xyz/api/v2/revenue/summary'))
    return float(j['totals']['stonkBurnedTokens'])


def burn_pons():
    return float(get('https://ponsfamily.com/api/analytics/burn')['totals']['ponsBurned'])


def burn_montra():
    j = get('https://api.montramarkets.xyz/api/buyback/series?range=7d')
    return int(j['burnedTotal']) / 10 ** int(j['token']['decimals'])


BURN_SITE = {'etchy': 'etchy.fun', 'stonkfun': 'stonkfun.xyz', 'pons': 'ponsfamily.com', 'montra': 'montramarkets.xyz'}
BURNS = {'etchy': burn_etchy, 'stonkfun': burn_stonkfun, 'pons': burn_pons, 'montra': burn_montra}


# ---------------------------------------------------------------- series helpers

def last_reported(d):
    """Latest day the source has actually reported. A trailing 0 after a run of
    non-zero days is treated as 'not reported yet' (aggregators post 0 first)."""
    days = sorted(d)
    while days:
        last = days[-1]
        prev = [d[x] for x in days[-8:-1]]
        if d[last] == 0 and prev and statistics.mean(prev) > 50:
            days.pop()
            continue
        return last
    return None


def make_val(d):
    first = min(d)
    last = last_reported(d)

    def val(day):
        if day < first or last is None or day > last:
            return None
        return d.get(day, 0.0)
    return val


# ---------------------------------------------------------------- market caps

def fetch_prices(platforms):
    ids = ','.join(p['coingecko'] for p in platforms)
    j = cg(f'/simple/price?ids={ids}&vs_currencies=usd&include_market_cap=true&include_last_updated_at=true')
    out = {}
    for p in platforms:
        x = j.get(p['coingecko']) or {}
        mc = x.get('usd_market_cap')
        if not mc or mc <= 0:
            raise RuntimeError(f"coingecko: no market cap for {p['coingecko']}")
        out[p['id']] = {'mcap': float(mc), 'price': float(x.get('usd') or 0),
                        'at': int(x.get('last_updated_at') or time.time())}
    return out


def fetch_dex_prices(platforms):
    addrs = [p['contract']['address'] for p in platforms if p.get('contract')]
    if not addrs:
        return {}
    j = get('https://api.dexscreener.com/latest/dex/tokens/' + ','.join(addrs))
    out = {}
    for p in platforms:
        c = p.get('contract')
        if not c:
            continue
        pairs = [x for x in (j.get('pairs') or [])
                 if x['baseToken']['address'].lower() == c['address'].lower()
                 and (x.get('liquidity') or {}).get('usd', 0) >= 10000 and x.get('priceUsd')]
        liq = sum(x['liquidity']['usd'] for x in pairs)
        if liq:
            out[p['id']] = {'price': sum(float(x['priceUsd']) * x['liquidity']['usd'] for x in pairs) / liq,
                            'pairs': len(pairs), 'liquidity': liq}
    return out


def update_mcap_history(platforms, hist, prices, now, checks):
    today = now.date().isoformat()
    yesterday = dshift(today, -1)
    for p in platforms:
        h = hist.setdefault(p['id'], {'close': {}, 'snap': {}})
        if p['id'] in prices:
            h['snap'][today] = prices[p['id']]['mcap']
        # keep snapshots for 60 days
        for k in [k for k in h['snap'] if k < dshift(today, -60)]:
            del h['snap'][k]
        if yesterday in h['close'] and len(h['close']) >= 30:
            continue
        days = 365 if len(h['close']) < 30 else 14
        try:
            SLEEP(0 if CG_KEY else 8)
            j = cg(f"/coins/{p['coingecko']}/market_chart?vs_currency=usd&days={days}&interval=daily")
            for ms, v in j.get('market_caps', []):
                t = dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc)
                if v and t.hour == 0 and t.minute < 15:      # 00:00 UTC point = close of previous day
                    h['close'][dshift(t.date().isoformat(), -1)] = float(v)
        except Exception as e:  # noqa: BLE001
            checks.append({'pid': p['id'], 'check': 'Market cap history', 'status': 'warn',
                           'detail': f'CoinGecko history unavailable this run ({e}); using hourly snapshots.'})


def mcap_close(hist, pid, day):
    h = hist.get(pid) or {}
    return (h.get('close') or {}).get(day) or (h.get('snap') or {}).get(day)


# ---------------------------------------------------------------- main

def main():
    now = dt.datetime.now(dt.timezone.utc)
    cfg = json.load(open(CONFIG))
    platforms = cfg['platforms']
    prev = {}
    if os.path.exists(OUT):
        try:
            prev = json.load(open(OUT))
        except Exception:  # noqa: BLE001
            prev = {}
    prev_p = {p['id']: p for p in prev.get('platforms', [])}
    hist = {}
    if os.path.exists(MCAP_FILE):
        try:
            hist = json.load(open(MCAP_FILE))
        except Exception:  # noqa: BLE001
            hist = {}
    checks, errors = [], []

    # --- revenue
    daily, stale, fetched = {}, {}, {}
    for p in platforms:
        pid = p['id']
        try:
            daily[pid] = SOURCES[p['revenue']['type']](p)
            stale[pid], fetched[pid] = False, now.isoformat()
        except Exception as e:  # noqa: BLE001
            errors.append(f'{pid}: {e}')
            old = prev_p.get(pid)
            if not old:
                print('FATAL: no data and no previous data for', pid, e, file=sys.stderr)
                sys.exit(1)
            daily[pid] = {r['d']: r['usd'] for r in old['daily']}
            stale[pid], fetched[pid] = True, old.get('fetchedAt')
            checks.append({'pid': pid, 'check': 'Revenue source', 'status': 'fail',
                           'detail': f'Could not reach {p["revenue"]["site"]} this run; showing data from {old.get("fetchedAt", "an earlier run")}.'})

    # --- market caps
    try:
        prices = fetch_prices(platforms)
        mcap_stale = False
    except Exception as e:  # noqa: BLE001
        errors.append(f'coingecko: {e}')
        if not prev_p:
            print('FATAL: no market caps', e, file=sys.stderr)
            sys.exit(1)
        prices = {pid: {'mcap': o['mcap'], 'price': o.get('price', 0), 'at': o['mcapAt']} for pid, o in prev_p.items()}
        mcap_stale = True
        checks.append({'pid': None, 'check': 'Market caps', 'status': 'fail',
                       'detail': 'CoinGecko unreachable this run; market caps are from the previous run.'})
    missing = [p['id'] for p in platforms if p['id'] not in prices]
    if missing:
        print('FATAL: no market cap for', missing, file=sys.stderr)
        sys.exit(1)
    try:
        dex = fetch_dex_prices(platforms)
    except Exception as e:  # noqa: BLE001
        dex = {}
        checks.append({'pid': None, 'check': 'Price cross-check', 'status': 'warn',
                       'detail': f'DexScreener unreachable this run ({e}).'})
    update_mcap_history(platforms, hist, prices, now, checks)

    # --- window: latest complete UTC day every source has reported
    vals = {pid: make_val(d) for pid, d in daily.items()}
    end = (now - dt.timedelta(days=1)).date().isoformat()
    for _ in range(5):
        if all(vals[p['id']](end) is not None for p in platforms):
            break
        end = dshift(end, -1)
    else:
        print('FATAL: sources have no common recent day', file=sys.stderr)
        sys.exit(1)
    start = dshift(end, -6)
    win = [dshift(start, i) for i in range(7)]
    prevwin = [dshift(start, i - 7) for i in range(7)]
    context = dshift(start, -1)
    if (now.date() - dt.date.fromisoformat(end)).days > 1:
        waiting = [p['name'] for p in platforms if vals[p['id']](dshift(end, 1)) is None]
        checks.append({'pid': None, 'check': 'Window', 'status': 'info',
                       'detail': f'Window ends {end} because {", ".join(waiting)} has not reported {dshift(end, 1)} yet. Every pad uses the same days, so the window moves once all have.'})

    # --- burns (project-reported, snapshotted daily so 7-day burns can be derived)
    burns = {}
    today = now.date().isoformat()
    for p in platforms:
        b = p.get('burn')
        if not b:
            continue
        h = hist.setdefault(p['id'], {'close': {}, 'snap': {}}).setdefault('burn', {})
        try:
            burns[p['id']] = {'tokens': float(BURNS[b['type']]()), 'stale': False}
            h[today] = burns[p['id']]['tokens']
        except Exception as e:  # noqa: BLE001
            if h:
                last = max(h)
                burns[p['id']] = {'tokens': h[last], 'stale': True}
            checks.append({'pid': p['id'], 'check': 'Burned supply', 'status': 'warn',
                           'detail': f'Burn source unreachable this run ({e}).' + (' Showing the last value.' if h else '')})
        for k in [k for k in h if k < dshift(today, -400)]:
            del h[k]

    # --- per platform figures
    plats = []
    for p in platforms:
        pid = p['id']
        d, val = daily[pid], vals[pid]
        rev7 = sum(val(x) or 0 for x in win)
        pv = [val(x) for x in prevwin]
        prev7 = None if any(v is None for v in pv) else sum(pv)
        hist_days = sorted((k, v) for k, v in d.items() if k <= end)
        best = max(hist_days, key=lambda kv: kv[1])
        mc = prices[pid]
        plats.append({
            'id': pid, 'name': p['name'], 'ticker': p['ticker'], 'chain': p['chain'], 'color': p['color'],
            'revenueLabel': p['revenue']['label'], 'revenueSite': p['revenue']['site'],
            'logo': f'assets/logo_{pid}.png',
            'daily': [{'d': k, 'usd': round(v, 2)} for k, v in hist_days],
            'window': [round(val(x) or 0, 2) for x in [context] + win],
            'rev7': round(rev7, 2),
            'prev7': None if prev7 is None else round(prev7, 2),
            'wow': None if not prev7 else rev7 / prev7 - 1,
            'latest': round(val(end) or 0, 2),
            'best': {'d': best[0], 'usd': round(best[1], 2)},
            'latestIsRecord': bool(p.get('historyComplete')) and best[0] == end,
            'mcap': mc['mcap'], 'price': mc['price'], 'mcapAt': mc['at'],
            'multiple': mc['mcap'] / (rev7 * 52) if rev7 > 0 else None,
            'per1m': rev7 / (mc['mcap'] / 1e6),
            'fetchedAt': fetched[pid], 'stale': stale[pid],
            'burn': burn_info(p, burns.get(pid), mc, hist.get(pid, {}).get('burn', {}), today),
            'buy': p['buy'] if (p.get('buy') or {}).get('url', '').startswith('https://') else None,
        })
    R = sum(x['rev7'] for x in plats)
    M = sum(x['mcap'] for x in plats)
    for x in plats:
        x['revShare'] = x['rev7'] / R if R else 0
        x['mcapShare'] = x['mcap'] / M

    # --- time series on a common axis
    first = min(min(daily[p['id']]) for p in platforms)
    axis = []
    day = first
    while day <= end:
        axis.append(day)
        day = dshift(day, 1)
    for x in plats:
        val = vals[x['id']]
        rev = [val(dd) for dd in axis]
        roll = []
        for i in range(len(axis)):
            w = rev[max(0, i - 6):i + 1]
            roll.append(round(sum(w), 2) if i >= 6 and all(v is not None for v in w) else None)
        mcs = [mcap_close(hist, x['id'], dd) for dd in axis]
        x['series'] = {
            'rev': [None if v is None else round(v, 2) for v in rev],
            'roll7': roll,
            'mcap': [None if v is None else round(v) for v in mcs],
            'mult': [round(m / (r * 52), 4) if m and r else None for m, r in zip(mcs, roll)],
        }

    # --- weekly blocks (7-day blocks ending on the window end)
    weeks = []
    for k in range(WEEKS):
        e = dshift(end, -7 * k)
        s = dshift(e, -6)
        row = {'start': s, 'end': e, 'values': {}}
        for x in plats:
            vs = [vals[x['id']](dshift(s, i)) for i in range(7)]
            row['values'][x['id']] = None if any(v is None for v in vs) else round(sum(vs), 2)
        weeks.append(row)

    # --- cross-checks
    run_checks(platforms, plats, daily, win, prices, dex, now, checks)

    data = {
        'generatedAt': now.isoformat(),
        'window': {'context': context, 'start': start, 'end': end, 'days': [context] + win,
                   'prevStart': prevwin[0], 'prevEnd': prevwin[-1]},
        'totals': {'rev7': R, 'mcap': M},
        'mcapAt': max(x['mcapAt'] for x in plats), 'mcapStale': mcap_stale,
        'axis': axis, 'weeks': weeks,
        'errors': errors, 'checks': checks,
        'platforms': plats,
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    for path, obj in ((OUT, data), (MCAP_FILE, hist)):
        tmp = path + '.tmp'
        with open(tmp, 'w') as fh:
            json.dump(obj, fh, separators=(',', ':'))
        os.replace(tmp, path)
    worst = max((c['status'] for c in checks), key=['info', 'pass', 'warn', 'fail'].index, default='pass')
    print(f"window {start}..{end}  total ${R:,.0f}  checks: worst={worst}  errors: {errors or 'none'}")
    for x in plats:
        print(f"  {x['name']:9} rev7 ${x['rev7']:>10,.0f}  mcap ${x['mcap']/1e6:6.2f}M  "
              f"mult {x['multiple'] and round(x['multiple'], 2)}x  stale={x['stale']}")
    for c in checks:
        if c['status'] in ('warn', 'fail'):
            print(f"  CHECK {c['status'].upper()}: {c['pid']} {c['check']}: {c['detail']}")


def burn_info(p, b, mc, h, today):
    if not b:
        return None
    supply = mc['mcap'] / mc['price'] if mc.get('price') else None
    ago = h.get(dshift(today, -7))
    return {'tokens': b['tokens'],
            'share': b['tokens'] / (supply + b['tokens']) if supply else None,   # of all tokens ever issued
            'usd': b['tokens'] * mc['price'] if mc.get('price') else None,
            'd7': b['tokens'] - ago if ago is not None and b['tokens'] >= ago else None,
            'supply': supply, 'initialSupply': (p.get('burn') or {}).get('initialSupply'),
            'stale': b['stale']}


def pct(a, b):
    return abs(a - b) / b if b else float('inf')


def run_checks(platforms, plats, daily, win, prices, dex, now, checks):
    P = {x['id']: x for x in plats}
    for p in platforms:
        pid = p['id']
        x = P[pid]
        if x['stale']:
            continue
        cc = p.get('crosscheck') or {}
        try:
            if p['revenue']['type'] == 'etchy':
                j = etchy_raw()
                tot = float(j['totals']['revenueUsd'])
                s = sum(float(r['revenueUsd']) for r in j['days'])
                st = 'pass' if pct(s, tot) <= 0.01 else 'warn'
                checks.append({'pid': pid, 'check': 'Daily rows add up to reported total', 'status': st,
                               'detail': f'Sum of days ${s:,.0f} vs etchy.fun all-time ${tot:,.0f} ({pct(s, tot)*100:.2f}% apart). No independent third-party feed covers Etchy.'})
            if cc.get('type') == 'stonkfun_gross_vs_llama_fees':
                rows = stonk_daily_raw()
                site = {r['date']: float(r.get('feeIncomeUsd') or (float(r.get('revenueUsd') or 0) + float(r.get('stonkQuoteRevenueUsd') or 0))) for r in rows}
                lf = llama('stonkfun', 'dailyFees')
                a, b = sum(site.get(d, 0) for d in win), sum(lf.get(d, 0) for d in win)
                diff = pct(b, a)
                st = 'pass' if diff <= 0.08 else 'warn' if diff <= 0.2 else 'fail'
                checks.append({'pid': pid, 'check': 'Gross fees: DefiLlama vs stonkfun.xyz', 'status': st,
                               'detail': f'7-day gross fees ${b:,.0f} (DefiLlama) vs ${a:,.0f} (stonkfun.xyz "Total revenue"), {diff*100:.1f}% apart. Shown revenue is DefiLlama net of creator and reward payouts: ${x["rev7"]:,.0f}.'})
            if cc.get('type') == 'defillama_revenue':
                lr = llama_sum(cc['slugs'], 'dailyRevenue')
                a = x['rev7']
                b = sum(lr.get(d, 0) for d in win)
                diff = pct(b, a)
                tol = cc.get('tolerance', 0.1)
                st = 'pass' if diff <= tol else 'warn' if diff <= tol * 2.5 else 'fail'
                checks.append({'pid': pid, 'check': 'Revenue: first-party vs DefiLlama', 'status': st,
                               'detail': f'7-day ${a:,.0f} ({p["revenue"]["site"]}) vs ${b:,.0f} (DefiLlama {"+".join(cc["slugs"])}), {diff*100:.1f}% apart.'})
            if cc.get('type') == 'llama_revenue_le_fees':
                lf = llama(p['revenue']['slugs'][0], 'dailyFees')
                bad = [d for d in win if daily[pid].get(d, 0) > lf.get(d, float('inf')) * 1.001]
                checks.append({'pid': pid, 'check': 'Revenue never exceeds fees', 'status': 'warn' if bad else 'pass',
                               'detail': ('Revenue above fees on ' + ', '.join(bad)) if bad else f'7-day revenue ${x["rev7"]:,.0f} of ${sum(lf.get(d, 0) for d in win):,.0f} fees (DefiLlama). Montra\'s own API reports raw token amounts only, so no USD cross-check.'})
        except Exception as e:  # noqa: BLE001
            checks.append({'pid': pid, 'check': 'Revenue cross-check', 'status': 'warn', 'detail': f'Cross-check source unreachable: {e}'})

        # unusual day: a one-off spike, well above both the rest of the window
        # and the two weeks before it (steady growth is not flagged)
        wv = {d: daily[pid].get(d) or 0 for d in win}
        prior = [daily[pid].get(dshift(win[0], -i)) for i in range(1, 15)]
        prior = [h for h in prior if h is not None]
        if len(prior) >= 7:
            pm = statistics.median(prior)
            spikes = [d for d in win
                      if wv[d] > 3 * statistics.median([wv[o] for o in win if o != d]) and wv[d] > 3 * pm and wv[d] > 1000]
            if spikes:
                checks.append({'pid': pid, 'check': 'Unusual day', 'status': 'info',
                               'detail': f'{", ".join(spikes)} over 3x the rest of the week and the prior two weeks. Real spikes happen; worth a look before posting.'})

        # market cap
        pr = prices.get(pid, {})
        age_h = (now.timestamp() - pr.get('at', 0)) / 3600
        if age_h > 3:
            checks.append({'pid': pid, 'check': 'Market cap freshness', 'status': 'warn',
                           'detail': f'CoinGecko last updated {age_h:.1f} h ago.'})
        dx = dex.get(pid)
        if dx and pr.get('price'):
            diff = pct(dx['price'], pr['price'])
            st = 'pass' if diff <= 0.05 else 'warn' if diff <= 0.15 else 'fail'
            checks.append({'pid': pid, 'check': 'Price: CoinGecko vs DexScreener', 'status': st,
                           'detail': f'${pr["price"]:.6g} vs ${dx["price"]:.6g} across {dx["pairs"]} pools (${dx["liquidity"]/1e3:,.0f}K liquidity), {diff*100:.1f}% apart.'})
        elif p.get('contract'):
            checks.append({'pid': pid, 'check': 'Price: CoinGecko vs DexScreener', 'status': 'warn',
                           'detail': 'No DexScreener pools with $10K+ liquidity found this run.'})
        bi = x.get('burn')
        if bi and bi.get('initialSupply') and bi.get('supply') and not bi['stale']:
            tot = bi['supply'] + bi['tokens']
            diff = pct(tot, bi['initialSupply'])
            checks.append({'pid': pid, 'check': 'Burns: reported vs on-chain supply', 'status': 'pass' if diff <= 0.01 else 'warn',
                           'detail': f'{bi["supply"]/1e6:,.1f}M supply (CoinGecko) + {bi["tokens"]/1e6:,.1f}M burned ({BURN_SITE[p["burn"]["type"]]}) = {tot/1e6:,.1f}M vs {bi["initialSupply"]/1e6:,.0f}M initial supply ({diff*100:.2f}% apart).'})
        elif bi and p['burn']['type'] == 'etchy' and bi.get('supply') and not bi['stale']:
            checks.append({'pid': pid, 'check': 'Burns: reported vs on-chain supply', 'status': 'info',
                           'detail': f'etchy.fun reports {bi["tokens"]/1e6:,.1f}M ETCHY bought back and burned; Solana supply is {bi["supply"]/1e6:,.1f}M. Etchy coins also exist as Runes on Bitcoin, so the starting supply isn\'t assumed; burned share = burned ÷ (supply + burned).'})
        sc = p.get('supplyCheck') or {}
        if sc.get('type') == 'stonkfun_burn' and pr.get('price'):
            try:
                summ = cached('stonk_summary', lambda: get('https://stonkfun.xyz/api/v2/revenue/summary'))
                burned = float(summ['totals']['stonkBurnedTokens'])
                expect = sc['initialSupply'] - burned
                circ = pr['mcap'] / pr['price']
                diff = pct(circ, expect)
                checks.append({'pid': pid, 'check': 'Supply: CoinGecko vs burns', 'status': 'pass' if diff <= 0.02 else 'warn',
                               'detail': f'CoinGecko supply {circ/1e6:,.1f}M vs 1,000M minus {burned/1e6:,.1f}M burned per stonkfun.xyz = {expect/1e6:,.1f}M ({diff*100:.1f}% apart).'})
            except Exception as e:  # noqa: BLE001
                checks.append({'pid': pid, 'check': 'Supply: CoinGecko vs burns', 'status': 'warn', 'detail': f'Unavailable: {e}'})


if __name__ == '__main__':
    main()
