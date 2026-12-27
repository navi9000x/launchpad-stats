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
import shutil
import os
import re
import statistics
import sys
import time
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))     # for solana_meta
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = os.path.join(ROOT, 'collector', 'platforms.json')
EXTRA = os.path.join(ROOT, 'collector', 'platforms_extra.json')   # set to None in the offline tests
OUT = os.path.join(ROOT, 'site', 'data', 'latest.json')
MCAP_FILE = os.path.join(ROOT, 'site', 'data', 'mcap_history.json')
COIN_FILE = os.path.join(ROOT, 'site', 'data', 'coin_history.json')
# PREVIEW=1: a second, separate run for the hidden preview page. It adds the pads in platforms_preview.json and writes its own
# files, so nothing the live site reads is touched.
try:
    SHARE_SEED = json.load(open(os.path.join(ROOT, 'collector', 'token_share_seed.json')))
except Exception:  # noqa: BLE001
    SHARE_SEED = {}
PREVIEW = os.environ.get('PREVIEW') == '1'
PREVIEW_CFG = os.path.join(ROOT, 'collector', 'platforms_preview.json')
LIVE_FILES = (OUT, MCAP_FILE, COIN_FILE)
if PREVIEW:
    OUT, MCAP_FILE, COIN_FILE = (os.path.join(ROOT, 'site', 'data', n) for n in ('preview.json', 'preview_mcap_history.json', 'preview_coin_history.json'))


def seed_preview():
    """Start the preview's history files from the live ones, keeping only what the preview added itself (its extra pads, their logos)."""
    def load(path):
        try:
            return json.load(open(path))
        except Exception:  # noqa: BLE001
            return {}
    for live, mine in zip(LIVE_FILES[1:], (MCAP_FILE, COIN_FILE)):
        base, old = load(live), load(mine)
        for k, v in old.items():
            if k not in base:
                base[k] = v
            elif k == 'logos' and isinstance(v, dict):
                base[k] = {**v, **base[k]}
        with open(mine + '.tmp', 'w') as fh:
            json.dump(base, fh, separators=(',', ':'))
        os.replace(mine + '.tmp', mine)
COIN_IMG_DIR = os.path.join(ROOT, 'site', 'coins')
IMG_TYPES = {'image/png': '.png', 'image/jpeg': '.jpg', 'image/jpg': '.jpg', 'image/webp': '.webp', 'image/gif': '.gif'}
IMG_MAX = 400_000
ETCHY_COIN_EVERY_H = 3     # Etchy needs one candle call per coin, so refresh its list every 3 hours
UA = ('Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/131.0 Safari/537.36')
CG_KEY = os.environ.get('COINGECKO_API_KEY', '').strip()
WEEKS = 12          # weekly table depth
SLEEP = time.sleep  # patched in tests


# ---------------------------------------------------------------- http

NO_RETRY = {400, 401, 403, 404, 410, 422}   # the server answered and a retry will not change it
QUICK = False                                # True during the single second round for a failed revenue source


def get(url, kind='json', tries=3, headers=None):
    last = None
    for i in range(1 if QUICK else tries):
        try:
            h = {'User-Agent': UA, 'Accept': '*/*'}
            h.update(headers or {})
            with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=45) as r:
                body = r.read().decode('utf-8')
            return json.loads(body) if kind == 'json' else body
        except Exception as e:  # noqa: BLE001
            last = e
            code = getattr(e, 'code', None)
            if code in NO_RETRY or QUICK:
                break
            if i < tries - 1:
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


def src_devfile(cfg):
    """Preview only: daily revenue a dev collector already wrote to site/data (HOOKIT, Quadra)."""
    path = os.path.join(ROOT, 'site', 'data', cfg['revenue']['file'])
    if not os.path.exists(path):
        raise RuntimeError('its data file has not been written yet')
    j = json.load(open(path))
    age = (dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(j['generatedAt'])).total_seconds()
    if age > 3 * 3600 or j.get('scanComplete') is False:
        raise RuntimeError(f"{cfg['revenue']['file']} is stale or incomplete")
    out = {r['d']: float(r['revenueUsd']) for r in j['daily']}
    if not out:
        raise RuntimeError('no days')
    t = j.get('today') or {}
    if t.get('d') and t.get('revenueUsd') is not None:
        out.setdefault(t['d'], float(t['revenueUsd']))      # a collector that keeps today apart from its finished days
    return out


SOURCES = {'etchy': src_etchy, 'defillama': src_defillama, 'pons': src_pons, 'devfile': src_devfile}


def fill_stonkfun(d, today):
    """Finished days stonkfun.xyz has posted but DefiLlama hasn't yet: estimate the
    net figure as stonkfun.xyz gross x DefiLlama's net/gross ratio over the 7 days
    before. Returns {day: usd}; DefiLlama's own figure replaces it once posted."""
    last = last_reported(d)
    rows = {r['date']: r for r in stonk_daily_raw()}
    lf, lr = llama('stonkfun', 'dailyFees'), llama('stonkfun', 'dailyRevenue')
    base = [dshift(last, -i) for i in range(7)]
    f7, r7 = sum(lf.get(x, 0) for x in base), sum(lr.get(x, 0) for x in base)
    if not f7:
        return {}, None
    ratio = r7 / f7
    out = {}
    for day, r in rows.items():
        if last < day < today:
            gross = float(r.get('feeIncomeUsd') or (float(r.get('revenueUsd') or 0) + float(r.get('stonkQuoteRevenueUsd') or 0)))
            out[day] = gross * ratio
    return out, ratio


MONTRA_HOSTS = ['https://api.montramarkets.xyz', 'https://api.montraxyz.com']     # the second is Montra's newer host for the same API
_DOWN = {}                                                                         # pad id -> error, when its own API failed on every host this run


def montra_get(path):
    """Montra's API from whichever of its hosts answers; the one that worked is tried first from then on."""
    first = None
    for h in list(MONTRA_HOSTS):
        try:
            j = get(h + path)
            if h != MONTRA_HOSTS[0]:
                MONTRA_HOSTS.remove(h)
                MONTRA_HOSTS.insert(0, h)
            _DOWN.pop('montra', None)
            return j
        except Exception as e:  # noqa: BLE001
            first = first or e
    _DOWN['montra'] = str(first)[:160]
    raise first


def montra_api_daily(montra_price):
    """Montra protocol fees per UTC day from its own API, priced at today's
    HYPE / KNTQ / MONTRA prices (the API reports raw token amounts only)."""
    def f():
        rows = montra_get('/api/stats/daily')['days']
        b = montra_get('/api/buyback')
        return rows, b
    rows, b = cached('montra_api', f)
    px = {'0x0000000000000000000000000000000000000000': float(b['hype']['usd']),
          b['kntq']['address'].lower(): float(b['kntq']['usd'])}
    if montra_price:
        px[b['token']['address'].lower()] = montra_price
    out = {}
    for r in rows:
        p = px.get(r['quote'].lower())
        if p is not None:
            out[r['day']] = out.get(r['day'], 0.0) + int(r['protocolFees']) / 1e18 * p
    return out


def adjust_stonkfun(d):
    """StonkFun's revenue per day = stonkfun.xyz's fee income x DefiLlama's net share for that day (revenue / fees).
    Where the two agree on fees this is DefiLlama's own net figure. Where DefiLlama has counted fewer fees than StonkFun reports
    (it only counts a fee when StonkFun claims it, and has missed busy days), the gap is put back at that day's net share.
    Days DefiLlama hasn't posted are left alone (fill_stonkfun estimates those). Returns ({day: usd}, [days moved by more than 8%])."""
    gross = lambda x: float(x.get('feeIncomeUsd') or (float(x.get('revenueUsd') or 0) + float(x.get('stonkQuoteRevenueUsd') or 0)))  # noqa: E731
    site = {r['date']: gross(r) for r in stonk_daily_raw()}
    lf, lr = llama('stonkfun', 'dailyFees'), llama('stonkfun', 'dailyRevenue')
    out, moved = {}, []
    for day, g in site.items():
        f, r = lf.get(day), lr.get(day)
        if day not in d or not f or r is None or g <= 0:
            continue
        share = r / f
        if not 0.5 <= share <= 1:          # an odd day on DefiLlama's side: leave its figure as it is
            continue
        out[day] = g * share
        if abs(g - f) / g > 0.08:
            moved.append(day)
    return out, sorted(moved)


def fill_montra(d, today, price):
    """Finished days montramarkets.xyz has posted but DefiLlama hasn't yet: estimate
    them as Montra's own fee figure x DefiLlama/Montra ratio over the 7 days before.
    Returns ({day: usd}, ratio); DefiLlama's own figure replaces it once posted."""
    last = last_reported(d)
    api = montra_api_daily(price)
    base = [x for x in (dshift(last, -i) for i in range(10)) if d.get(x) and api.get(x)][:7]   # days both sources reported
    a7, l7 = sum(api[x] for x in base), sum(d[x] for x in base)
    if not a7 or not l7:
        return {}, None
    ratio = l7 / a7
    out = {day: v * ratio for day, v in api.items() if last < day < today}
    # DefiLlama sometimes posts $0 for a day Montra itself shows fees for: treat that day as not reported yet
    for day, v in api.items():
        if dshift(last, -14) <= day <= last and not d.get(day) and v * ratio > 25:    # $0 or missing altogether
            out[day] = v * ratio
    return out, ratio


def today_so_far(p, day, daily_pid, prices, win):
    t = (p.get('today') or {}).get('type')
    if t == 'source':
        v = daily_pid.get(day)
        return None if v is None else {'usd': v, 'estimate': False, 'how': p['revenue']['site']}
    if t == 'stonkfun_scaled':
        rows = {r['date']: r for r in stonk_daily_raw()}
        r = rows.get(day)
        if not r:
            return None
        gross = lambda x: float(x.get('feeIncomeUsd') or (float(x.get('revenueUsd') or 0) + float(x.get('stonkQuoteRevenueUsd') or 0)))  # noqa: E731
        lf, lr = llama('stonkfun', 'dailyFees'), llama('stonkfun', 'dailyRevenue')
        f7, r7 = sum(lf.get(d, 0) for d in win), sum(lr.get(d, 0) for d in win)
        if not f7:
            return None
        return {'usd': gross(r) * r7 / f7, 'estimate': True,
                'how': f'stonkfun.xyz gross so far x {r7/f7:.0%} (DefiLlama net-to-gross, last 7 days)'}
    if t == 'montra_api':
        v = montra_api_daily(prices.get(p['id'], {}).get('price')).get(day)
        return None if v is None else {'usd': v, 'estimate': True, 'how': 'montramarkets.xyz fees at current token prices'}
    return None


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
    j = montra_get('/api/buyback/series?range=7d')
    return int(j['burnedTotal']) / 10 ** int(j['token']['decimals'])


def burn_hookit():
    return float(get('https://www.hookit.fun/api/protocol-stats')['burnedTokens'])


def burn_quadra():
    """$QUADRA sent to the dead address on Base (burned coins stay in total supply; this is the figure quadracomputer.xyz/revenue shows)."""
    import evm
    rpc = evm.Rpc(['https://mainnet.base.org', 'https://base-rpc.publicnode.com', 'https://base.gateway.tenderly.co', 'https://base.drpc.org'])
    raw = rpc.call('eth_call', [{'to': '0xB200000000000000000000bdb78b7B145fB15d7F', 'data': '0x70a08231' + '0' * 60 + 'dead'}, 'latest'])
    v = int(raw, 16) / 1e18
    if not 0 < v < 1e9:
        raise RuntimeError('quadra burn out of range')
    return v


def burn_rings():
    """Preview only: $RINGS bought back and burned, as Rings' own API reports it (already read by dev_rings.py)."""
    v = float(json.load(open(os.path.join(ROOT, 'site', 'data', 'dev_rings.json')))['burn']['burnedTokens'])
    if not 0 < v < 1e9:
        raise RuntimeError('rings burn out of range')
    return v


BURN_SITE = {'etchy': 'etchy.fun', 'stonkfun': 'stonkfun.xyz', 'pons': 'ponsfamily.com', 'montra': 'montramarkets.xyz',
             'hookit': 'hookit.fun/stats', 'quadra': 'the dead address on Base', 'rings': 'api.rings.run'}
BURNS = {'etchy': burn_etchy, 'stonkfun': burn_stonkfun, 'pons': burn_pons, 'montra': burn_montra, 'hookit': burn_hookit, 'quadra': burn_quadra,
         'rings': burn_rings}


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


# ---------------------------------------------------------------- top coins by volume
# Each fetcher returns (coins, pad24) where coins = [{id, symbol, name, v24, v7?, platform}]
# with v24 = rolling 24h USD volume as the pad reports it, and pad24 = the pad's own
# rolling 24h total in the same terms, or None when it doesn't publish one.

def num(x):
    try:
        v = float(x)
        return v if v > 0 else None
    except (TypeError, ValueError):
        return None


def mcap_of(o):
    """Market cap in USD from a launchpad's coin record, whichever key it uses (never FDV)."""
    for k in ('marketCapUsd', 'marketCapUSD', 'marketCap', 'mcapUsd', 'mcap', 'market_cap_usd', 'market_cap'):
        v = num(o.get(k))
        if v:
            return v
    for k in ('market', 'stats', 'metrics'):
        if isinstance(o.get(k), dict):
            v = mcap_of(o[k])
            if v:
                return v
    return None


_ETCHY_RATES = {}      # mint -> Etchy's cut of each trade in percent; fixed for a coin's life, so looked up once


def etchy_rate(c, detail=None):
    """Etchy's own cut of each trade on a coin, in percent, from its published fee table (etchy.fun/docs/fees).
    A coin launched at 3% or 5% states its split; a pump.fun Rune pays Etchy 0.25%; a Meteora coin pays 0.31%,
    or 1.00% if it was launched with creator fees 'To me' before 19 Nov 2026. None when the venue isn't one of these."""
    f = (detail or {}).get('fees') or c.get('fees') or {}
    if num(f.get('etchyPct')):
        return float(f['etchyPct'])
    v = (c.get('venue') or '').upper()
    if v == 'PUMP':
        return 0.25
    if v in ('', 'METEORA'):
        return 1.0 if (c.get('feeMode') == 'CREATOR' and (c.get('createdAt') or '9') < '2026-11-19') else 0.31
    return None


def etchy_rate_of(c):
    if c['mint'] not in _ETCHY_RATES:
        SLEEP(0.5)
        d = get(f"https://api.etchy.fun/api/coins/{c['mint']}").get('coin') or {}
        _ETCHY_RATES[c['mint']] = etchy_rate(c, d)
    return _ETCHY_RATES[c['mint']]


def etchy_own_revenue(p, win):
    """What $ETCHY's own pool paid Etchy over the window: its traded volume on each day times Etchy's cut there.
    Returns (usd volume, rate in percent, usd revenue), or None when a day isn't covered."""
    mint = p['contract']['address']
    c = get(f'https://api.etchy.fun/api/coins/{mint}').get('coin') or {}
    rate = etchy_rate(c, c)
    hours = get(f'https://api.etchy.fun/api/coins/{mint}/candles?interval=3600').get('usd') or []
    if rate is None or not hours or day_of_ts(min(h['time'] for h in hours)) >= win[0]:
        return None
    vol = sum(float(h['volume']) for h in hours if day_of_ts(h['time']) in set(win))
    return vol, rate, vol * rate / 100


def coins_etchy(p):
    lst = get('https://api.etchy.fun/api/coins?sort=volume&limit=30')['coins']
    lst += get('https://api.etchy.fun/api/coins?sort=mcap&limit=8')['coins']
    seen, out = set(), []
    now = dt.datetime.now(dt.timezone.utc).timestamp()
    for c in lst:
        if c['mint'] in seen:
            continue
        seen.add(c['mint'])
        SLEEP(1.0)       # gentle: one candle call per second
        j = get(f"https://api.etchy.fun/api/coins/{c['mint']}/candles?interval=3600")
        hours = j.get('usd') or []
        v24 = sum(float(h['volume']) for h in hours if h['time'] >= now - 86400)
        v7 = sum(float(h['volume']) for h in hours if h['time'] >= now - 7 * 86400)
        img = c.get('imageUrl') or ''
        try:
            rate = etchy_rate_of(c)
        except Exception:  # noqa: BLE001
            rate = None
        out.append({'id': c['mint'], 'symbol': c.get('ticker') or '', 'name': c.get('name') or '', 'v24': v24, 'v7': v7, 'feePct': rate,
                    'platform': bool(c.get('platform')), 'address': c['mint'], 'mcap': mcap_of(c),
                    'image': ('https://api.etchy.fun' + img) if img.startswith('/') else img})
    return out


def pad24_etchy():
    return float(get('https://api.etchy.fun/api/v1/stats')['trading']['volume24hUsd'])


def coins_stonkfun(p):
    pools = get('https://stonkfun.xyz/api/v2/platform-pools?sort=volume')['pools']
    agg = {}
    for x in pools:
        a = agg.setdefault(x['mint'], {'id': x['mint'], 'symbol': x.get('symbol') or '', 'name': x.get('name') or '', 'v24': 0.0, 'platform': False,
                                       'address': x['mint'], 'image': x.get('imageUrl') or '', 'mcap': None, '_best': -1.0})
        v = float(x.get('volume24hUsd') or 0)
        a['v24'] += v
        if v > a['_best'] and mcap_of(x):     # market cap from the coin's busiest pool
            a['_best'], a['mcap'] = v, mcap_of(x)
    for a in agg.values():
        a.pop('_best', None)
    return list(agg.values())


def coins_pons(p):
    items = get('https://ponsfamily.com/api/launches?sort=volume24h&limit=%d' % SNAP_N)['items']
    # With sort=volume24h, PONS puts the 24h figure in rankedVolumeUsd (volumeUsd is all-time there).
    def art(a):
        a = a or ''
        if a.startswith('ipfs://'):      # the gateway ponsfamily.com itself uses
            return 'https://dbk-vercel.vercel.app/api/ipfs/content/' + a[len('ipfs://'):] + '?variant=compact'
        return a
    return [{'id': x['address'].lower(), 'symbol': x.get('symbol') or '', 'name': x.get('name') or '', 'v24': float(x.get('rankedVolumeUsd') or 0),
             'platform': x['address'].lower() == p['contract']['address'].lower(), 'address': x['address'].lower(), 'image': art(x.get('artwork')),
             'mcap': mcap_of(x)}
            for x in items]


def coins_montra(p):
    toks = montra_get('/api/tokens?sort=volume&limit=%d' % SNAP_N)['tokens']
    return [{'id': x['address'].lower(), 'symbol': x.get('symbol') or '', 'name': x.get('name') or '', 'v24': float(x.get('volume24hUsd') or 0),
             'platform': x['address'].lower() == p['contract']['address'].lower(), 'address': x['address'].lower(), 'image': x.get('imageUrl') or '',
             'mcap': mcap_of(x)}
            for x in toks]


def pad24_montra():
    return float(montra_get('/api/stats')['volume24hUsd'])


def fill_mcaps(coins, chain):
    """One DexScreener call per list: fill market cap for coins the launchpad didn't give one for."""
    miss = [c for c in coins if not c.get('mcap') and c.get('address')][:30]
    if not miss or chain not in DEX_CHAIN:
        return
    try:
        pairs = get(f"https://api.dexscreener.com/tokens/v1/{DEX_CHAIN[chain]}/" + ','.join(c['address'] for c in miss))
    except Exception:  # noqa: BLE001
        return
    for c in miss:
        ps = [x for x in pairs or [] if x.get('baseToken', {}).get('address', '').lower() == c['address'].lower() and num(x.get('marketCap'))]
        if ps:   # the deepest pool's figure
            c['mcap'] = num(max(ps, key=lambda x: (x.get('liquidity') or {}).get('usd', 0))['marketCap'])
            c['mcapSrc'] = 'dexscreener'


_DEVPAD = {}
_DEVWEEK = {}
SNAP_N = 20        # coins per pad whose 24h volume is saved each hour (the week's ranking is built from these)
LIST_N = 12        # coins kept for the 24h table
WEEK_N = 10        # coins in the week's table


def coins_devfile(p):
    """Top coins a pad's own collector already wrote (HOOKIT, Quadra): 24h and 7 days per coin, plus the pad totals."""
    j = json.load(open(os.path.join(ROOT, 'site', 'data', p['revenue']['file'])))
    low = lambda a: a.lower() if a.startswith('0x') else a       # noqa: E731  (Solana addresses are case-sensitive)
    me = low(p['contract']['address'])
    _DEVPAD[p['id']] = (j.get('pad24'), j.get('pad7'))
    _DEVWEEK[p['id']] = [{'id': low(c['address']), 'symbol': c.get('symbol') or '', 'name': c.get('name') or '', 'v24': float(c.get('volume24hUsd') or 0),
                          'v7': c.get('volume7dUsd'), 'platform': low(c['address']) == me, 'address': low(c['address']),
                          'image': c.get('image') or '', 'mcap': c.get('mcap')} for c in j.get('weekCoins') or []]
    return [{'id': low(c['address']), 'symbol': c.get('symbol') or '', 'name': c.get('name') or '', 'v24': float(c['volume24hUsd']),
             'v7': c.get('volume7dUsd'), 'platform': low(c['address']) == me, 'address': low(c['address']),
             'image': c.get('image') or '', 'mcap': c.get('mcap')} for c in j.get('topCoins') or [] if c.get('volume24hUsd')]


COINS = {'devfile': coins_devfile, 'etchy': coins_etchy, 'stonkfun': coins_stonkfun, 'pons': coins_pons, 'montra': coins_montra}
PAD24 = {'etchy': pad24_etchy, 'montra': pad24_montra}
COIN_SRC = {'etchy': 'etchy.fun (hourly candles)', 'stonkfun': 'stonkfun.xyz pools', 'pons': 'ponsfamily.com launches', 'montra': 'montramarkets.xyz tokens'}


SOL_RPC = 'https://solana-rpc.publicnode.com'
DEX_CHAIN = {'solana': 'solana', 'robinhood': 'robinhood', 'elysium': 'elysium', 'ink': 'ink', 'base': 'base'}
CG_PLATFORM = {'solana': 'solana', 'robinhood': 'robinhood', 'elysium': 'elysium-kinetiq', 'ink': 'ink', 'base': 'base'}
LOGO_V = 3              # bump when a new logo source is added, so coins without a logo are looked up again
LOGO_RETRY_H = 24       # a coin with no logo found is retried at most once a day
LOGO_KEEP_DAYS = 60     # logo files unused this long are removed


def ipfs_http(u):
    u = (u or '').strip()
    if u.startswith('ipfs://'):
        u = 'https://ipfs.io/ipfs/' + u[7:].removeprefix('ipfs/')
    return u if u.startswith('https://') else ''


def fetch_bytes(url, limit, accept='*/*'):
    req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': accept})
    with urllib.request.urlopen(req, timeout=20) as r:
        ctype = (r.headers.get('Content-Type') or '').split(';')[0].strip().lower()
        return ctype, r.read(limit + 1)


def onchain_solana_image(mint):
    """Image URL from the token's own metadata: Token-2022 metadata extension on
    the mint, else the Metaplex metadata account; then the image in its JSON."""
    import solana_meta as sm

    def rpc(method, params):
        body = json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params}).encode()
        req = urllib.request.Request(SOL_RPC, data=body, headers={'Content-Type': 'application/json', 'User-Agent': UA})
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read())['result']['value']
    uri = ''
    v = rpc('getAccountInfo', [mint, {'encoding': 'jsonParsed'}])
    info = (((v or {}).get('data') or {}).get('parsed') or {}).get('info') or {} if isinstance((v or {}).get('data'), dict) else {}
    for e in info.get('extensions') or []:
        if e.get('extension') == 'tokenMetadata':
            uri = (e.get('state') or {}).get('uri') or ''
    if not uri:
        m = rpc('getAccountInfo', [sm.metadata_pda(mint), {'encoding': 'base64'}])
        if m and m.get('owner') == sm.METADATA_PROGRAM:
            uri = sm.parse_metadata(m['data'][0])['uri']
    uri = ipfs_http(uri)
    if not uri:
        return ''
    ctype, body = fetch_bytes(uri, 200_000, 'application/json,*/*')
    if ctype in IMG_TYPES:          # some tokens point the uri straight at the image
        return uri
    return ipfs_http(json.loads(body.decode('utf-8', 'replace')).get('image') or '')


EVM_RPCS = {'base': ['https://mainnet.base.org', 'https://base-rpc.publicnode.com', 'https://base.gateway.tenderly.co'],
            'ink': ['https://rpc-gel.inkonchain.com', 'https://rpc-qnd.inkonchain.com']}


def meta_image(uri):
    """The image named in a token's metadata. `uri` is a data: URI holding JSON, or a link (https or ipfs) to JSON."""
    import base64
    uri = (uri or '').strip()
    if uri.startswith('data:'):
        head, _, body = uri.partition(',')
        raw = base64.b64decode(body + '=' * (-len(body) % 4)) if ';base64' in head else urllib.parse.unquote(body).encode()
    else:
        link = ipfs_http(uri)
        if not link:
            return ''
        _, raw = fetch_bytes(link, 200_000, 'application/json')
    j = json.loads(raw.decode('utf-8', 'replace'))
    img = j.get('image') or j.get('image_url') or j.get('logo') or ''
    return img if isinstance(img, str) else ''


def onchain_evm_image(chain, address):
    """Logo from the coin's own contract: contractURI() (ERC-7572), then tokenURI-style uri()."""
    import evm
    rpc = evm.Rpc(EVM_RPCS[chain], pause=0.25, timeout=15)
    for sel in ('0xe8a3d485',):                       # contractURI()
        try:
            raw = rpc.call('eth_call', [{'to': address, 'data': sel}, 'latest'], tries=1)
            if not raw or len(raw) < 130:
                continue
            n = evm.u256(raw, 1)
            uri = bytes.fromhex(raw[2 + 128:2 + 128 + 2 * n]).decode('utf-8', 'replace')
            img = meta_image(uri)
            if img:
                return img
        except Exception:  # noqa: BLE001
            continue
    return ''


def dexscreener_image(address):
    j = get('https://api.dexscreener.com/latest/dex/tokens/' + address, tries=1)
    for x in j.get('pairs') or []:
        if x['baseToken']['address'].lower() == address.lower() and (x.get('info') or {}).get('imageUrl'):
            return x['info']['imageUrl']
    return ''


def coingecko_image(chain, address):
    plat = CG_PLATFORM.get(chain)
    if not plat:
        return ''
    j = cg(f'/coins/{plat}/contract/{address}')
    return ((j.get('image') or {}).get('large') or '')


def coin_image(cid, url, chain=None, address=None, logos=None, today=None):
    """Logo for a coin, looked up once per contract address and kept in site/coins/.
    Order: the token's on-chain metadata (Solana), the launchpad's image,
    DexScreener, CoinGecko. Only PNG/JPG/WebP/GIF under 400 KB are kept."""
    import hashlib
    logos = {} if logos is None else logos
    today = today or dt.date.today().isoformat()
    base = hashlib.sha1(cid.encode()).hexdigest()[:16]
    os.makedirs(COIN_IMG_DIR, exist_ok=True)
    ent = logos.setdefault(cid, {})
    for ext in set(IMG_TYPES.values()):
        if os.path.exists(os.path.join(COIN_IMG_DIR, base + ext)):
            ent['used'] = today
            return f'coins/{base}{ext}'
    if ent.get('tried') and chain in EVM_RPCS and ent.get('v') != LOGO_V:
        ent.pop('tried')                 # looked up before this chain's sources were added: try again now
    if chain in EVM_RPCS:
        ent['v'] = LOGO_V
    if ent.get('tried'):
        last = dt.datetime.fromisoformat(ent['tried'])
        if (dt.datetime.now(dt.timezone.utc) - last).total_seconds() < LOGO_RETRY_H * 3600:
            return None
    ent['tried'] = dt.datetime.now(dt.timezone.utc).isoformat()
    sources = []
    if chain == 'solana' and address:
        sources.append(('onchain', lambda: onchain_solana_image(address)))
    sources.append(('launchpad', lambda: url or ''))
    if address and chain in EVM_RPCS:
        sources.append(('onchain', lambda: onchain_evm_image(chain, address)))
    if address and chain in DEX_CHAIN:
        sources.append(('dexscreener', lambda: dexscreener_image(address)))
        sources.append(('coingecko', lambda: coingecko_image(chain, address)))
    for name, fn in sources:
        try:
            src = ipfs_http(fn())
            if not src:
                continue
            ctype, body = fetch_bytes(src, IMG_MAX, 'image/*')
        except Exception:  # noqa: BLE001
            continue
        ext = IMG_TYPES.get(ctype)
        if ext and 100 <= len(body) <= IMG_MAX:
            with open(os.path.join(COIN_IMG_DIR, base + ext), 'wb') as fh:
                fh.write(body)
            ent.update({'src': name, 'used': today})
            return f'coins/{base}{ext}'
    return None


def tile7(series, now):
    """Rolling 7-day total from rolling-24h snapshots taken 24h apart: the seven
    24h windows ending now, now-24h, ... now-144h tile the week exactly.
    Each snapshot must be within 90 minutes of its target time."""
    if not series:
        return None
    pts = sorted((dt.datetime.fromisoformat(k), v) for k, v in series.items())
    total = 0.0
    for k in range(7):
        target = now - dt.timedelta(days=k)
        best = min(pts, key=lambda kv: abs((kv[0] - target).total_seconds()))
        if abs((best[0] - target).total_seconds()) > 90 * 60:
            return None
        total += best[1]
    return total


def tile_part(series, now):
    """Like tile7, but returns (sum of the daily readings that exist, how many of the 7 exist)."""
    pts = sorted((dt.datetime.fromisoformat(k), v) for k, v in (series or {}).items())
    total, n = 0.0, 0
    for k in range(7):
        target = now - dt.timedelta(days=k)
        best = min(pts, key=lambda kv: abs((kv[0] - target).total_seconds()), default=None)
        if best and abs((best[0] - target).total_seconds()) <= 90 * 60:
            total += best[1]
            n += 1
    return total, n


def update_top_coins(platforms, now, prev_top, checks):
    hist = {}
    if os.path.exists(COIN_FILE):
        try:
            hist = json.load(open(COIN_FILE))
        except Exception:  # noqa: BLE001
            hist = {}
    stamp = now.replace(minute=0, second=0, microsecond=0).isoformat()
    cutoff = (now - dt.timedelta(days=8)).isoformat()
    out = {}
    _ETCHY_RATES.clear()
    _ETCHY_RATES.update(hist.get('etchyRates') or {})
    for p in platforms:
        t = (p.get('topcoins') or {}).get('type')
        if not t:
            continue
        pid = p['id']
        h = hist.setdefault(pid, {'coins': {}, 'pad': {}, 'last': None, 'list': []})
        due = True
        if t == 'etchy' and h.get('last'):
            due = (now - dt.datetime.fromisoformat(h['last'])).total_seconds() >= ETCHY_COIN_EVERY_H * 3600 - 600
            due = due or not any('feePct' in c for c in h.get('all') or [])      # a list saved before fee rates were added
        try:
            if due:
                allc = sorted(COINS[t](p), key=lambda c: -c['v24'])
                snap = allc[:SNAP_N]
                fill_mcaps(snap, (p.get('contract') or {}).get('chain'))
                h['list'], h['last'] = snap[:LIST_N], now.isoformat()
                h['all'] = allc[:40] if t == 'etchy' else []          # Etchy gives 7 days per coin, so its wider list is the week's pool
                meta = h.setdefault('meta', {})
                for c in snap:
                    h['coins'].setdefault(c['id'], {})[stamp] = round(c['v24'])
                    meta[c['id']] = {k: c.get(k) for k in ('symbol', 'name', 'platform', 'address', 'image', 'mcap', 'mcapSrc')}
            coins = h['list']
            pad24 = None
            if t in PAD24:
                pad24 = PAD24[t]()
                h['pad'][stamp] = pad24
        except Exception as e:  # noqa: BLE001
            checks.append({'pid': pid, 'check': 'Top coins', 'status': 'warn', 'detail': f'Coin list unavailable this run ({e}); showing the last one.'})
            coins = h.get('list') or []
            pad24 = None
        for key in ('coins',):
            for cid in list(h[key]):
                h[key][cid] = {k: v for k, v in h[key][cid].items() if k >= cutoff}
                if not h[key][cid]:
                    del h[key][cid]
        h['pad'] = {k: v for k, v in h['pad'].items() if k >= cutoff}
        h['meta'] = {cid: m for cid, m in (h.get('meta') or {}).items() if cid in h['coins']}
        pad7 = tile7(h['pad'], now) if t in PAD24 else None
        if t == 'devfile' and pid in _DEVPAD:
            pad24, pad7 = _DEVPAD[pid]
        if pad24 is not None and h.get('last') and h['pad']:
            # compare coins with the pad total from the same hour the coin list was taken
            at = dt.datetime.fromisoformat(h['last'])
            k = min(h['pad'], key=lambda s_: abs((dt.datetime.fromisoformat(s_) - at).total_seconds()))
            if abs((dt.datetime.fromisoformat(k) - at).total_seconds()) <= 90 * 60:
                pad24 = h['pad'][k]
        direct = t in ('etchy', 'devfile')             # the source gives a real 7-day figure
        def row(c):
            v7 = c.get('v7') if direct else tile7(h['coins'].get(c['id'], {}), now)
            part = (None, 0) if direct or v7 is not None else tile_part(h['coins'].get(c['id'], {}), now)
            addr = c.get('address') or ''
            return ({'symbol': c['symbol'], 'name': c['name'], 'platform': c['platform'], 'v24': round(c['v24'], 2),
                         'img': coin_image(c['id'], c.get('image'), (p.get('contract') or {}).get('chain'), c.get('address'),
                                           hist.setdefault('logos', {}), now.date().isoformat()),
                         'url': 'https://pump.fun/coin/' + addr if re.fullmatch(r'[A-Za-z0-9]{32,44}|0x[0-9a-fA-F]{40}', addr) else None,
                         'short': c['id'][:4] + '…' + c['id'][-4:],
                         'v7': None if v7 is None else round(v7, 2),
                         # not yet a full week of readings: the days recorded so far, as a floor
                         'v7p': round(part[0], 2) if part[1] else None, 'v7d': part[1] or None,
                         'mcap': None if not c.get('mcap') else round(c['mcap']), 'mcapSrc': c.get('mcapSrc'),
                         # what the pad itself kept from this coin's trades, where its cut per coin is published
                         'feePct': c.get('feePct'), 'rev7': round(v7 * c['feePct'] / 100, 2) if (v7 is not None and c.get('feePct')) else None,
                         'share24': c['v24'] / pad24 if (pad24 and c.get('v24') is not None and c.get('now', True)) else None,
                         'share7': v7 / pad7 if (v7 is not None and pad7) else None})
        rows = [row(c) for c in coins]
        # the week's top coins, ranked by 7-day volume rather than by today's
        if t == 'devfile':
            pool = _DEVWEEK.get(pid) or []
        elif t == 'etchy':
            pool = h.get('all') or coins
        else:                                          # every coin saved this week, not only today's list
            cur = {c['id']: c for c in coins}
            pool = [cur.get(cid) or dict(h['meta'][cid], id=cid, v24=0.0, now=False) for cid in h['coins'] if cid in cur or cid in (h.get('meta') or {})]
        def weekval(c):                               # a full 7 days where there is one, else the days saved so far
            if direct:
                return c.get('v7') or 0
            v = tile7(h['coins'].get(c['id'], {}), now)
            return v if v is not None else tile_part(h['coins'].get(c['id'], {}), now)[0]
        pool = sorted((c for c in pool if weekval(c) > 0), key=lambda c: -weekval(c))[:WEEK_N]
        if any(not c.get('mcap') for c in pool):
            fill_mcaps(pool, (p.get('contract') or {}).get('chain'))
        wk = [row(c) for c in pool]
        for r, c in zip(wk, pool):
            if c.get('now') is False:
                r['v24'] = None                       # not in today's list: its 24h figure isn't known
        out[pid] = {'asOf': h.get('last'), 'source': (p.get('topcoins') or {}).get('source') or COIN_SRC.get(t, ''), 'pad24': pad24, 'pad7': pad7, 'coins': rows, 'week': wk}
    # Keep each address's logo; only remove files no list has used for LOGO_KEEP_DAYS.
    import hashlib
    logos = hist.setdefault('logos', {})
    old = (now.date() - dt.timedelta(days=LOGO_KEEP_DAYS)).isoformat()
    for cid in [k for k, v in logos.items() if (v.get('used') or v.get('tried', '')[:10]) < old]:
        base = hashlib.sha1(cid.encode()).hexdigest()[:16]
        for ext in set(IMG_TYPES.values()):
            f = os.path.join(COIN_IMG_DIR, base + ext)
            if os.path.exists(f):
                os.remove(f)
        del logos[cid]
    known = {hashlib.sha1(cid.encode()).hexdigest()[:16] for cid in logos}
    if os.path.isdir(COIN_IMG_DIR):
        for f in os.listdir(COIN_IMG_DIR):
            if not f.startswith('.') and f.split('.')[0] not in known:
                os.remove(os.path.join(COIN_IMG_DIR, f))     # files from before the address cache
    live = set()
    for v in hist.values():
        if isinstance(v, dict):
            live |= {c.get('id') for c in (v.get('all') or []) + (v.get('list') or [])}
    hist['etchyRates'] = {k: v for k, v in _ETCHY_RATES.items() if k in live}
    os.makedirs(os.path.dirname(COIN_FILE), exist_ok=True)
    tmp = COIN_FILE + '.tmp'
    with open(tmp, 'w') as fh:
        json.dump(hist, fh, separators=(',', ':'))
    os.replace(tmp, COIN_FILE)
    return out


# ---------------------------------------------------------------- market caps

def fetch_prices(platforms):
    ids = ','.join(p['coingecko'] for p in platforms if p.get('coingecko'))
    rows = cg(f'/coins/markets?vs_currency=usd&ids={ids}&price_change_percentage=24h,7d,30d')
    byid = {r['id']: r for r in rows}
    out = {}
    for p in platforms:
        if not p.get('coingecko'):
            # preview pads not listed on CoinGecko: the market cap their own collector read (DexScreener)
            try:
                j = json.load(open(os.path.join(ROOT, 'site', 'data', p['revenue']['file'])))
                m = j.get('mcap') or {}
                if m.get('usd') and m.get('price'):
                    at = int(dt.datetime.fromisoformat(j['generatedAt']).timestamp())
                    out[p['id']] = {'mcap': float(m['usd']), 'price': float(m['price']), 'at': at, 'chg24h': None, 'chg7d': None, 'chg30d': None, 'mcapChg24h': None}
            except Exception:  # noqa: BLE001
                pass
            continue
        x = byid.get(p['coingecko']) or {}
        mc = x.get('market_cap')
        if (not mc or mc <= 0) and p.get('optional'):
            continue                      # a newer pad without a cap is left out; it never spoils the others
        if not mc or mc <= 0:
            raise RuntimeError(f"coingecko: no market cap for {p['coingecko']}")
        at = x.get('last_updated')
        at = int(dt.datetime.fromisoformat(at.replace('Z', '+00:00')).timestamp()) if at else int(time.time())
        chg = lambda k: None if x.get(k) is None else float(x[k]) / 100  # noqa: E731
        out[p['id']] = {'mcap': float(mc), 'price': float(x.get('current_price') or 0), 'at': at,
                        'chg24h': chg('price_change_percentage_24h_in_currency'),
                        'chg7d': chg('price_change_percentage_7d_in_currency'),
                        'chg30d': chg('price_change_percentage_30d_in_currency'),
                        'mcapChg24h': chg('market_cap_change_percentage_24h')}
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
        if not p.get('coingecko'):
            continue                      # no CoinGecko history: this pad's past market caps are its own hourly snapshots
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


def token_share(p, x, top, win, checks=None):
    """Share of a pad's activity that is trading of its own platform token, over the 7-day window.
    Returns {'pct', 'basis', 'exact', 'how'} or None when it cannot be measured.
    basis 'revenue': the pad publishes revenue per coin, so the share of revenue is exact.
    basis 'fees':    the pad publishes the fee income from its own token's pair.
    basis 'volume':  only volumes are published; revenue is assumed to follow volume (an estimate)."""
    t = (p.get('tokenShare') or {}).get('type')
    tick = '$' + p['ticker']
    def ok(pct, basis, exact, how):
        return {'pct': pct, 'basis': basis, 'exact': exact, 'how': how} if pct is not None and 0 <= pct < 0.995 else None
    if t == 'ecosystem':
        # preview pads whose token trades on its own pools rather than as a coin on the pad: the token is counted as part of the
        # pad's ecosystem, so its share is its volume over (the pad's coins + the token). Only a 24h figure exists.
        j = json.load(open(os.path.join(ROOT, 'site', 'data', p['revenue']['file'])))
        days = {r['d']: r for r in j['daily']}
        if all(d in days and days[d].get('ownTokenVolUsd') is not None and days[d].get('volumeUsd') for d in win):      # a full week of saved daily figures
            o7, v7 = sum(days[d]['ownTokenVolUsd'] for d in win), sum(days[d]['volumeUsd'] for d in win)
            return ok(o7 / v7, 'volume', False, f"{tick} traded ${o7:,.0f} of ${v7:,.0f} in the window: the pad's coins ({p['revenue']['site']}, daily candles) plus {tick} on its own pools (DexScreener, saved daily). "
                      f"{tick} is counted as part of the pad, and revenue is assumed to follow volume.")
        own, pad = (j.get('mcap') or {}).get('volume24hUsd'), j.get('pad24')
        if not own or not pad:
            return None
        return ok(own / (own + pad), 'volume', False, f"{tick} traded ${own:,.0f} in the last 24h on its own pools (DexScreener) against ${pad:,.0f} for the pad's coins ({p['revenue']['site']}). "
                  f"{tick} is counted as part of the pad. Last 24 hours only, and revenue is assumed to follow volume.")
    def over(pairs, what):
        """The pad's own token cannot be more than the whole pad on any day. When it is, the pad total is missing trades:
        warn and give no figure. pairs: [(day, own, pad)]."""
        bad = [(d, o, t) for d, o, t in pairs if o > t * 1.02 + 1]
        if bad and checks is not None:
            d, o, t = max(bad, key=lambda b: b[1] - b[2])
            checks.append({'platform': p.get('id'), 'check': 'Token share', 'status': 'warn',
                           'detail': f"{tick} {what} was above the whole pad's on {len(bad)} day(s), e.g. {d}: ${o:,.0f} against ${t:,.0f}. "
                                     "The pad total is missing trades, so no token share is shown."})
        return bool(bad)
    if t == 'topcoins':
        row = next((c for c in top.get('coins') or [] if c.get('platform')), None)
        if not row or row.get('share7') is None:
            return None
        return ok(row['share7'], 'volume', False, f"{tick} was {row['share7']:.1%} of the pad's trading volume over the last 7 days, counting its launchpad pool ({top.get('source')}). Trading of {tick} on other exchanges pays the pad nothing and is left out. Revenue is assumed to follow volume.")
    if t == 'etchy':
        # Etchy's cut differs by coin (0.25% to 1.00% of each trade), so volume alone misstates what $ETCHY's pool pays it.
        r = etchy_own_revenue(p, win)
        if not r or not x['rev7']:
            return None
        vol, rate, own = r
        return ok(own / x['rev7'], 'revenue', False, f"{tick}'s own pool traded ${vol:,.0f} in the window. Etchy keeps {rate:.2f}% of each trade there (etchy.fun/docs/fees), about ${own:,.0f} of the window's ${x['rev7']:,.0f} revenue. Most other coins pay Etchy 0.25% to 0.31%, so {tick}'s share of revenue is larger than its share of volume. Trading of {tick} on other exchanges pays the pad nothing and is left out.")
    if t == 'pons':
        # $PONS in its own launchpad pool against the pad's volume. Trading of $PONS on other exchanges on the
        # chain (Aerodrome, Ramses, ...) pays PONS nothing, so ponsfamily.com's all-venue leaderboard is not used.
        row = next((c for c in top.get('coins') or [] if c.get('platform')), None)
        vol = {day_of_ts(r['timestamp']): float(r.get('volumeUsd') or 0) for r in pons_raw()}
        if not row or row.get('v7') is None or any(not vol.get(d) for d in win):
            return None
        pad7 = sum(vol[d] for d in win)
        return ok(row['v7'] / pad7, 'volume', False, f"{tick} traded ${row['v7']:,.0f} in its launchpad pool over the last 7 days against ${pad7:,.0f} of pad volume in the window (ponsfamily.com). Trading of {tick} on other exchanges pays the pad nothing and is left out. Revenue is assumed to follow volume.")
    if t == 'stonkfun':
        rows = {r['date']: r for r in stonk_daily_raw()}
        if any(d not in rows or rows[d].get('platformPairExcludedUsd') is None or not rows[d].get('feeIncomeUsd') for d in win):
            return None
        if over([(d, float(rows[d]['platformPairExcludedUsd']), float(rows[d]['feeIncomeUsd'])) for d in win], 'fee income'):
            return None
        own, inc = sum(float(rows[d]['platformPairExcludedUsd']) for d in win), sum(float(rows[d]['feeIncomeUsd']) for d in win)
        return ok(own / inc, 'fees', False, f"{tick}'s own pair made ${own:,.0f} of ${inc:,.0f} fee income in the window (stonkfun.xyz daily figures). The revenue shown here comes from DefiLlama, so the multiple without it is an estimate.")
    if t == 'devfile':
        j = json.load(open(os.path.join(ROOT, 'site', 'data', p['revenue']['file'])))
        days = {r['d']: r for r in j['daily']}
        if all(d in days and days[d].get('ownTokenVolUsd') is not None and days[d].get('volumeUsd') for d in win):
            if over([(d, days[d]['ownTokenVolUsd'], days[d]['volumeUsd']) for d in win], 'volume'):
                return None
            own, pad7 = sum(days[d]['ownTokenVolUsd'] for d in win), sum(days[d]['volumeUsd'] for d in win)
            src = j.get('volumeSource') or (p['revenue']['site'] + ' indexer')
            rate = (p.get('tokenShare') or {}).get('ownFeePct')
            if rate and x['rev7']:
                # the pad's take on its own token's pool is known, so the share is of revenue, not volume
                rev = own * rate / 100
                if over([(d, days[d]['ownTokenVolUsd'] * rate / 100, days[d].get('revenueUsd') or 0) for d in win if days[d].get('revenueUsd')], 'revenue'):
                    return None
                return ok(rev / x['rev7'], 'revenue', False, f"{tick} traded ${own:,.0f} in the window ({src}). {(p['tokenShare'].get('ownFeeNote') or '').strip()} "
                          f"That is ${rev:,.0f} of the window's ${x['rev7']:,.0f} revenue. By volume alone {tick} was {own / pad7 * 100:.1f}% of the pad.")
            return ok(own / pad7, 'volume', False, f"{tick} traded ${own:,.0f} of the pad's ${pad7:,.0f} volume in the window ({src}). Revenue is assumed to follow volume.")
        if any(d not in days or days[d].get('ownTokenUsd') is None for d in win) or not x['rev7']:
            return None
        own = sum(days[d]['ownTokenUsd'] for d in win)
        if over([(d, days[d]['ownTokenUsd'], days[d].get('revenueUsd', days[d]['ownTokenUsd'])) for d in win], 'revenue'):
            return None
        return ok(own / x['rev7'], 'revenue', True, f"${own:,.0f} of the window's ${x['rev7']:,.0f} revenue was the fee on trades of {tick} itself ({p['revenue']['site']}, per coin).")
    return None


def token_pool_check(p, top, checks):
    """Independent check on a platform token's pad volume: DexScreener must list a pool of that token whose
    24h volume matches the pad's own figure. Also records how much the token trades on every venue, for context."""
    row = next((c for c in top.get('coins') or [] if c.get('platform')), None)
    c = p.get('contract') or {}
    if not row or not row.get('v24') or not c.get('address'):
        return
    try:
        pairs = get(f"https://api.dexscreener.com/token-pairs/v1/{c['chain']}/{c['address']}") or []
        own = [(float((x.get('volume') or {}).get('h24') or 0), x) for x in pairs if (x.get('baseToken') or {}).get('address', '').lower() == c['address'].lower()]
        if not own:
            raise RuntimeError('no pools listed')
        v, best = min(own, key=lambda t: abs(t[0] - row['v24']))
        gap = abs(v - row['v24']) / row['v24']
        total = sum(t[0] for t in own)
        checks.append({'pid': p['id'], 'check': 'Platform token pool volume', 'status': 'pass' if gap <= 0.25 else 'warn',
                       'detail': f"Pad reports ${row['v24']:,.0f} of ${p['ticker']} trading in 24h; DexScreener shows ${v:,.0f} in the {best.get('dexId')} {(best.get('quoteToken') or {}).get('symbol')} pool ({gap:.0%} apart). "
                                 f"Across every exchange ${p['ticker']} traded ${total:,.0f}; the rest is on venues that pay the pad nothing."})
        return (round(row['v24'], 2), round(max(total, row['v24']), 2)) if gap <= 0.25 else None
    except Exception as e:  # noqa: BLE001
        checks.append({'pid': p['id'], 'check': 'Platform token pool volume', 'status': 'info', 'detail': f'DexScreener cross-check unavailable this run ({str(e)[:80]}).'})


def source_twice(p):
    """A revenue source that fails gets one more quick attempt after a pause (etchy.fun often times out once)."""
    global QUICK
    fn = SOURCES[p['revenue']['type']]
    try:
        return fn(p)
    except Exception:  # noqa: BLE001
        for k in [k for k, v in _cache.items() if v[0] == 'err']:
            del _cache[k]
        SLEEP(20)
        QUICK = True
        try:
            return fn(p)
        finally:
            QUICK = False


# ---------------------------------------------------------------- main

def main():
    now = dt.datetime.now(dt.timezone.utc)
    cfg = json.load(open(CONFIG))
    platforms = cfg['platforms']
    if EXTRA and os.path.exists(EXTRA):      # newer pads: shown when their data is there, never allowed to stop the run
        platforms = platforms + [dict(x, optional=True) for x in json.load(open(EXTRA))['platforms']]
    if PREVIEW:
        more = json.load(open(PREVIEW_CFG))['platforms']
        if not more:
            print('No pads waiting in the preview list; nothing to do.')
            return 0
        platforms = platforms + [dict(x, optional=True) for x in more]
        seed_preview()
        if not os.path.exists(OUT) and os.path.exists(LIVE_FILES[0]):
            shutil.copyfile(LIVE_FILES[0], OUT)
    skipped = []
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
    daily, stale, fetched, est_days = {}, {}, {}, {}
    llama_only, adj_days = {}, {}          # StonkFun: DefiLlama's own figures before the fee adjustment, and the days it moved
    for p in platforms:
        pid = p['id']
        try:
            daily[pid] = source_twice(p)
            stale[pid], fetched[pid] = False, now.isoformat()
            if p['revenue'].get('adjust') == 'stonkfun_fees':
                try:
                    llama_only[pid] = dict(daily[pid])
                    adj, moved = adjust_stonkfun(daily[pid])
                    daily[pid].update(adj)
                    adj_days[pid] = moved
                except Exception as e:  # noqa: BLE001
                    checks.append({'pid': pid, 'check': 'Revenue basis', 'status': 'warn', 'detail': f'Could not read stonkfun.xyz fees this run ({e}); showing DefiLlama\'s figure unadjusted.'})
            if p['revenue'].get('fillFrom') == 'stonkfun_gross':
                try:
                    filled, ratio = fill_stonkfun(daily[pid], now.date().isoformat())
                    if filled:
                        daily[pid].update(filled)
                        est_days[pid] = sorted(filled)
                        checks.append({'pid': pid, 'check': 'Estimated days', 'status': 'info',
                                       'detail': f'{", ".join(est_days[pid])} estimated from stonkfun.xyz gross fees x {ratio:.1%} (DefiLlama net-to-gross, prior 7 days) until DefiLlama posts its figure.'})
                except Exception as e:  # noqa: BLE001
                    checks.append({'pid': pid, 'check': 'Estimated days', 'status': 'warn', 'detail': f'Could not fill recent days from stonkfun.xyz ({e}).'})
        except Exception as e:  # noqa: BLE001
            errors.append(f'{pid}: {e}')
            old = prev_p.get(pid)
            if not old and p.get('optional'):
                skipped.append(pid)
                errors.pop()
                checks.append({'pid': None, 'check': 'Pad left out', 'status': 'warn', 'detail': f'{p["name"]} has no data yet this run ({str(e)[:120]}); it is left out until its source answers.'})
                continue
            if not old:
                print('FATAL: no data and no previous data for', pid, e, file=sys.stderr)
                sys.exit(1)
            daily[pid] = {r['d']: r['usd'] for r in old['daily'] + old.get('dailyDone', [])}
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

    # --- Montra: fill finished days DefiLlama hasn't posted yet from montramarkets.xyz (needs prices)
    for p in platforms:
        pid = p['id']
        if p['revenue'].get('fillFrom') == 'montra_api' and not stale.get(pid):
            try:
                filled, ratio = fill_montra(daily[pid], now.date().isoformat(), prices.get(pid, {}).get('price'))
                if filled:
                    daily[pid].update(filled)
                    est_days[pid] = sorted(filled)
                    checks.append({'pid': pid, 'check': 'Estimated days', 'status': 'info',
                                   'detail': f'{", ".join(est_days[pid])} estimated from montramarkets.xyz fees x {ratio:.0%} (DefiLlama vs montramarkets.xyz, prior 7 days) until DefiLlama posts its figure.'})
            except Exception as e:  # noqa: BLE001
                checks.append({'pid': pid, 'check': 'Estimated days', 'status': 'warn', 'detail': f'Could not fill recent days from montramarkets.xyz ({e}).'})
    for p in platforms:
        if p.get('optional') and p['id'] not in skipped and p['id'] not in prices:
            skipped.append(p['id'])
            checks.append({'pid': None, 'check': 'Pad left out', 'status': 'warn', 'detail': f'{p["name"]} has no market cap this run; it is left out until CoinGecko answers.'})
    if skipped:
        platforms = [p for p in platforms if p['id'] not in skipped]
        for pid in skipped:
            for m in (daily, stale, fetched, est_days, prices):
                m.pop(pid, None)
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
            # finished days after the window (another source is lagging): kept so an outage
            # next run doesn't lose them. Estimates and today's partial day are left out.
            'dailyDone': [{'d': k, 'usd': round(v, 2)} for k, v in sorted(d.items())
                          if end < k < now.date().isoformat() and k not in est_days.get(pid, [])],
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
            'estDays': est_days.get(pid, []),
            'today': safe(lambda: today_so_far(p, now.date().isoformat(), daily[pid], prices, win)),
            'priceChg': {'24h': mc.get('chg24h'), '7d': mc.get('chg7d'), '30d': mc.get('chg30d')},
            'mcapChg24h': mc.get('mcapChg24h'),
            'rev30': sum30(val, end, 0), 'prev30': sum30(val, end, 30),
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

    # --- top coins per launchpad, by volume
    top = update_top_coins(platforms, now, prev.get('topCoins') or {}, checks)

    # --- how much of each pad's activity is trading of its own token, and the multiple without it
    for x, p in zip(plats, platforms):
        ts = safe(lambda: token_share(p, x, top.get(x['id']) or {}, win, checks))
        old = prev_p.get(x['id']) or {}
        if ts is None and p.get('tokenShare'):
            # the source for the share is unreachable this run: keep the last reading rather than drop the pad from the ranking
            last = old.get('tokenShare') or SHARE_SEED.get(x['id'])
            if last and last.get('pct') is not None:
                ts = dict(last, stale=True, asOf=last.get('asOf') or prev.get('generatedAt'))
                if not last.get('stale'):
                    ts['how'] = f"Last successful reading ({str(ts['asOf'])[:10]}); the source could not be reached since. " + (last.get('how') or '')
                checks.append({'pid': x['id'], 'check': 'Own-token share', 'status': 'warn',
                               'detail': f"Could not be measured this run. Showing the last reading ({ts['pct'] * 100:.1f}%, from {str(ts['asOf'])[:16].replace('T', ' ')} UTC)."})
        if ts and (p.get('tokenShare') or {}).get('type') in ('topcoins', 'pons'):
            v = token_pool_check(p, top.get(x['id']) or {}, checks)
            if v:                      # how much of the token's trading is on venues that pay the pad nothing
                ts['pool24'], ts['all24'] = v
        x['tokenShare'] = ts
        x['rev7Ex'] = round(x['rev7'] * (1 - ts['pct']), 2) if ts else None
        x['multipleEx'] = x['multiple'] / (1 - ts['pct']) if ts and x['multiple'] is not None else None

    # --- daily table: newest first, every day marked complete / in progress / waiting
    today = now.date().isoformat()
    recent = []
    for k in range(45):
        day = dshift(today, -k)
        cells = {}
        for x in plats:
            pid = x['id']
            if day == today:
                t = x.get('today')
                cells[pid] = {'usd': round(t['usd'], 2), 'status': 'partial', 'estimate': t['estimate']} if t else {'usd': None, 'status': 'partial', 'estimate': False}
            else:
                v = vals[pid](day)
                if v is not None:
                    cells[pid] = {'usd': round(v, 2), 'status': 'complete', 'estimate': day in est_days.get(pid, [])}
                elif day >= min(daily[pid]):
                    cells[pid] = {'usd': None, 'status': 'pending', 'estimate': False}
                else:
                    cells[pid] = {'usd': None, 'status': 'none', 'estimate': False}
        if all(c['status'] == 'none' for c in cells.values()):
            break
        recent.append({'d': day, 'inWindow': start <= day <= end, 'cells': cells})

    # --- what changed since the window ending a day earlier
    data_changes = changes(plats, axis, end, now)

    # --- cross-checks
    run_checks(platforms, plats, daily, win, prices, dex, now, checks, est_days, llama_only, adj_days)

    # --- a pad whose own API is down while its revenue source still works: a red line in the data checks, not a banner
    if 'montra' in _DOWN and any(x['id'] == 'montra' for x in plats):
        checks.insert(0, {'pid': 'montra', 'check': "Montra's own API", 'status': 'fail',
                          'detail': "Not answering (tried " + ' and '.join(h.split('//')[1] for h in MONTRA_HOSTS) + "). Montra's revenue comes from DefiLlama and is current. "
                                    "Its top coins, burn, today-so-far figure and $MONTRA share are from the last successful read."})

    data = {
        'generatedAt': now.isoformat(),
        'window': {'context': context, 'start': start, 'end': end, 'days': [context] + win,
                   'prevStart': prevwin[0], 'prevEnd': prevwin[-1]},
        'totals': {'rev7': R, 'mcap': M},
        'mcapAt': max(x['mcapAt'] for x in plats), 'mcapStale': mcap_stale,
        'axis': axis, 'weeks': weeks, 'changes': data_changes, 'recent': recent, 'topCoins': top,
        'today': {'date': now.date().isoformat(), 'hours': round(now.hour + now.minute / 60, 1)},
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


def changes(plats, axis, end, now):
    """Neutral, factual notes on what moved. Compares the 7-day window ending
    `end` with the one ending a day earlier."""
    out = []
    if len(axis) < 9:
        return out
    i = len(axis) - 1
    cur = {x['id']: x['series']['roll7'][i] for x in plats}
    old = {x['id']: x['series']['roll7'][i - 1] for x in plats}
    name = {x['id']: x['name'] for x in plats}
    if all(v is not None for v in list(cur.values()) + list(old.values())):
        rc = {k: r + 1 for r, k in enumerate(sorted(cur, key=lambda k: -cur[k]))}
        ro = {k: r + 1 for r, k in enumerate(sorted(old, key=lambda k: -old[k]))}
        for k in rc:
            if rc[k] < ro[k]:
                out.append({'pid': k, 'kind': 'rank', 'text': f'{name[k]} moved up to #{rc[k]} in 7-day revenue (from #{ro[k]}).'})
        moves = {k: cur[k] / old[k] - 1 for k in cur if old[k]}
        if moves:
            up = max(moves, key=moves.get)
            dn = min(moves, key=moves.get)
            if moves[up] > 0.005:
                out.append({'pid': up, 'kind': 'up', 'text': f'{name[up]} 7-day revenue {moves[up]:+.0%} vs the window a day earlier, the biggest rise.'})
            if moves[dn] < -0.005 and dn != up:
                out.append({'pid': dn, 'kind': 'down', 'text': f'{name[dn]} 7-day revenue {moves[dn]:+.0%} vs the window a day earlier, the biggest drop.'})
    for x in plats:
        if x['latestIsRecord']:
            out.append({'pid': x['id'], 'kind': 'record', 'text': f'{x["name"]} had its highest revenue day on record: ${x["latest"]:,.0f} on {dt.date.fromisoformat(end).strftime("%b %-d")}.'})
    mc = {x['id']: x.get('mcapChg24h') for x in plats if x.get('mcapChg24h') is not None}
    if mc:
        k = max(mc, key=lambda k: abs(mc[k]))
        if abs(mc[k]) >= 0.03:
            out.append({'pid': k, 'kind': 'up' if mc[k] > 0 else 'down', 'text': f'{name[k]} market cap {mc[k]:+.1%} in the last 24 hours, the biggest move.'})
    for x in plats:
        b = x.get('burn') or {}
        if b.get('d7'):
            out.append({'pid': x['id'], 'kind': 'burn', 'text': f'{x["name"]} burned {b["d7"]/1e6:,.2f}M ${x["ticker"]} in the last 7 days.'})
    return out


def safe(fn):
    try:
        return fn()
    except Exception:  # noqa: BLE001
        return None


def sum30(val, end, offset):
    vs = [val(dshift(end, -offset - i)) for i in range(30)]
    return None if any(v is None for v in vs) else round(sum(vs), 2)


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
            'site': BURN_SITE.get((p.get('burn') or {}).get('type')),
            'stale': b['stale']}


def pct(a, b):
    return abs(a - b) / b if b else float('inf')


def run_checks(platforms, plats, daily, win, prices, dex, now, checks, est_days=None, llama_only=None, adj_days=None):
    est_days, llama_only, adj_days = est_days or {}, llama_only or {}, adj_days or {}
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
                rep = [d for d in win if d in lf and d not in est_days.get(pid, [])]
                a, b = sum(site.get(d, 0) for d in rep), sum(lf.get(d, 0) for d in rep)
                diff = pct(b, a)
                if pid in llama_only:
                    # the shown revenue already uses stonkfun.xyz's fees, so a gap here is reported, not a failure
                    raw = sum(llama_only[pid].get(d, 0) for d in rep)
                    n = len([d for d in adj_days.get(pid, []) if d in win])
                    checks.append({'pid': pid, 'check': 'Gross fees: DefiLlama vs stonkfun.xyz', 'status': 'pass' if diff <= 0.08 else 'warn',
                                   'detail': f'7-day gross fees ${b:,.0f} (DefiLlama) vs ${a:,.0f} (stonkfun.xyz), {diff*100:.1f}% apart. DefiLlama counts a fee only when StonkFun claims it and has run short on busy days. '
                                             f'Shown revenue is stonkfun.xyz fees x DefiLlama\'s net share each day: ${x["rev7"]:,.0f}, against ${raw:,.0f} on DefiLlama alone. {n} of the 7 days moved by more than 8%.'})
                else:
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
            if cc.get('type') == 'montra_api_vs_llama':
                own = montra_api_daily(prices.get(pid, {}).get('price'))
                a, b = x['rev7'], sum(own.get(d, 0) for d in win)
                diff = pct(b, a)
                tol = cc.get('tolerance', 0.1)
                st = 'pass' if diff <= tol else 'warn' if diff <= tol * 2.5 else 'fail'
                checks.append({'pid': pid, 'check': 'Revenue: DefiLlama vs montramarkets.xyz', 'status': st,
                               'detail': f'7-day ${a:,.0f} (DefiLlama) vs ${b:,.0f} (montramarkets.xyz protocol fees at current token prices), {diff*100:.1f}% apart.'})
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
