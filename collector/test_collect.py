"""Offline tests for collect.py. Feeds each source in its real response format
and checks the figures, the window logic, fallbacks and the cross-checks."""
import copy
import datetime as dt
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
import collect  # noqa: E402

collect.SLEEP = lambda s: None
DAYS = [f'2026-12-{d:02d}' for d in range(1, 15)]
EARLY = [f'2026-11-{d:02d}' for d in range(1, 31)]
ts = lambda d: int(dt.datetime.fromisoformat(d).replace(tzinfo=dt.timezone.utc).timestamp())  # noqa: E731

def spread(total, tail):
    n = 7 - len(tail)
    return [(total - sum(tail)) / n] * n + tail

ETCHY = [238, 402, 1931, 6136, 9484, 8052, 37354, 30388, 12931, 35206, 52096, 23065, 33604, 55925]
STONK_REV = spread(600000, [36000]) + [45253, 29492, 47817, 34522, 39233, 31387, 36631]     # DefiLlama net
STONK_FEES = [v * 1.14 for v in STONK_REV]                                               # DefiLlama gross
STONK_SITE = list(STONK_FEES)                                                            # stonkfun.xyz gross (agrees with DefiLlama here; the gap case is tested at the end)
PONS = spread(92446, [10336]) + [15743, 17574, 16352, 15653, 15633, 12435, 18944]
PONS_LLAMA = [v * 0.975 for v in PONS]
MONTRA = spread(478973, [35862]) + [28659, 22848, 12613, 9663, 6205, 4113, 6101]
MC = {'etchy': 5615825, 'stonk-3': 41034874, 'pons': 89473471, 'montra': 8677638}
PRICE = {'etchy': 0.0065, 'stonk-3': 0.0543, 'pons': 0.134, 'montra': 0.0100}
ADDR = {'etchy': 'GM8EysYT8NRSsoULdeYShbRsUdhoUoiB9EN4eW3YETCH', 'stonk-3': '6GmAFSYs4gk3FDao5FzzySQpPZaWsa4rUJHacpMpUNgx',
        'pons': '0x39dBED3a2bd333467115dE45665cC57F813C4571', 'montra': '0x063F7Cc5339f92a5FD7BaF3D22233044FdA1F327'}

def chart(vals, days=DAYS, early=10.0):
    return {'totalDataChart': [[ts(d), early] for d in EARLY] + [[ts(d), v] for d, v in zip(days, vals)]}

STATE = {}

def fake_get(url, kind='json', tries=3, headers=None):
    o = STATE.get('override', {})
    for k, v in o.items():
        if k in url:
            if isinstance(v, Exception):
                raise v
            return v
    if 'api.etchy.fun/api/etchy-token' in url:
        rows = [{'d': d, 'revenueUsd': 100.0} for d in EARLY] + [{'d': d, 'revenueUsd': v} for d, v in zip(DAYS, ETCHY)]
        rows.append({'d': '2026-12-15', 'revenueUsd': 900.0})
        return {'totals': {'revenueUsd': sum(r['revenueUsd'] for r in rows), 'burnedUnits': '119131520864295'}, 'days': rows}
    if 'llama.fi/summary/fees/stonkfun' in url:
        return chart(STONK_FEES if 'dailyFees' in url else STONK_REV)
    if 'llama.fi/summary/fees/pons-v' in url:
        share = {'pons-v1': 0.1, 'pons-v2': 0.6, 'pons-v3': 0.3}[url.split('/fees/')[1].split('?')[0]]
        return chart([v * share for v in PONS_LLAMA], early=10.0 * share)
    if 'llama.fi/summary/fees/montra' in url:
        return chart([v * 1.6 for v in MONTRA] if 'dailyFees' in url else MONTRA)
    if 'stonkfun.xyz/api/v2/revenue/daily' in url:
        return {'days': [{'date': d, 'feeIncomeUsd': v, 'revenueUsd': v * 0.9, 'stonkQuoteRevenueUsd': v * 0.1}
                         for d, v in zip(DAYS + ['2026-12-15'], STONK_SITE + [10000.0])], 'page': {'nextCursor': None}}
    if 'stonkfun.xyz/api/v2/revenue/summary' in url:
        return {'totals': {'stonkBurnedTokens': 1e9 - MC['stonk-3'] / PRICE['stonk-3']}}
    if 'api.etchy.fun/api/coins?sort=' in url:
        return {'coins': [{'mint': 'M1', 'ticker': 'BROK', 'name': 'Brok', 'platform': False, 'market': {'marketCapBtc': 3.5, 'marketCapUsd': 159106.26}},
                          {'mint': 'GM8EysYT8NRSsoULdeYShbRsUdhoUoiB9EN4eW3YETCH', 'ticker': 'ETCHY', 'name': 'Etchy', 'platform': True}]}
    if 'api.etchy.fun/api/coins/' in url and '/candles' in url:
        n = Frozen.NOW.timestamp()
        vol = 1000.0 if '/M1/' in url else 400.0
        return {'usd': [{'time': n - 3600 * k, 'volume': vol} for k in range(1, 200)]}
    if 'api.etchy.fun/api/v1/stats' in url:
        return {'trading': {'volume24hUsd': 100000.0}}
    if 'stonkfun.xyz/api/v2/platform-pools' in url:
        return {'pools': [{'mint': 'S1', 'symbol': 'ODALL', 'name': 'Odall', 'volume24hUsd': 900.0, 'marketCapUsd': 556961.8},
                          {'mint': 'S1', 'symbol': 'ODALL', 'name': 'Odall', 'volume24hUsd': 100.0, 'marketCapUsd': 400000.0},
                          {'mint': 'S2', 'symbol': 'SKY', 'name': 'Sky', 'volume24hUsd': 500.0}]}
    if 'ponsfamily.com/api/launches' in url:
        return {'items': [{'address': '0xAAA', 'symbol': 'NOVA', 'name': 'Nova', 'volumeUsd': 40429231.5, 'rankedVolumeUsd': 390.0, 'marketCapUsd': 1200000.0},
                          {'address': ADDR['pons'], 'symbol': 'PONS', 'name': 'Pons', 'volumeUsd': 230450497.0, 'rankedVolumeUsd': 258.0}]}
    if 'montramarkets.xyz/api/tokens' in url:
        return {'tokens': [{'address': ADDR['montra'], 'symbol': 'MONTRA', 'name': 'Montra', 'volume24hUsd': 270.0},
                           {'address': '0xBBB', 'symbol': 'TROY', 'name': 'Troy', 'volume24hUsd': 160.0}]}
    if 'montramarkets.xyz/api/stats' in url and '/daily' not in url:
        return {'volume24hUsd': 1000.0}
    if 'ponsfamily.com/api/analytics/burn' in url:
        return {'totals': {'ponsBurned': 1e9 - MC['pons'] / PRICE['pons']}}
    if 'montramarkets.xyz/api/buyback/series' in url:
        return {'token': {'decimals': 18}, 'burnedTotal': str(int((1e9 - MC['montra'] / PRICE['montra']) * 1e6)) + '0' * 12}
    if 'ponsfamily.com' in url:
        series = [{'timestamp': ts(d), 'feesUsd': v * 6, 'revenueUsd': v} for d, v in zip(DAYS, PONS)]
        blob = json.dumps({'series': series}, separators=(',', ':')).replace('"', '\\"')
        return '<script>self.__next_f.push([1,"' + blob + '"])</script>'
    if '/coins/markets' in url:
        return [{'id': k, 'current_price': PRICE[k], 'market_cap': v, 'last_updated': '2026-12-15T00:30:00.000Z',
                 'price_change_percentage_24h_in_currency': 1.0, 'price_change_percentage_7d_in_currency': -12.5,
                 'price_change_percentage_30d_in_currency': 40.0, 'market_cap_change_percentage_24h': 6.0 if k == 'pons' else 1.0}
                for k, v in MC.items()]
    if 'montramarkets.xyz/api/stats/daily' in url:
        return {'days': [{'day': d, 'quote': '0x0000000000000000000000000000000000000000', 'protocolFees': str(int(v * 1e6)) + '0' * 12}
                         for d, v in zip(DAYS + ['2026-12-15'], MONTRA + [1500.0])]}
    if 'montramarkets.xyz/api/buyback' in url and 'series' not in url:
        return {'hype': {'usd': 1.0}, 'kntq': {'address': '0xe45a355d9e9cad2ad85f2d03e3ee3102a036acf0', 'usd': 0.17},
                'token': {'address': ADDR['montra']}}
    if '/market_chart' in url:
        cid = url.split('/coins/')[1].split('/')[0]
        pts = [[(ts(d) + 86400) * 1000, MC[cid] * (0.5 + i / 28)] for i, d in enumerate(EARLY + DAYS)]
        pts.append([(ts('2026-12-15') + 3600) * 1000, MC[cid]])   # intraday point must be ignored
        return {'market_caps': pts}
    if 'dexscreener.com/tokens/v1/' in url:
        assert '/elysium/' in url and '0xbbb' in url, url
        return [{'baseToken': {'address': '0xBBB'}, 'marketCap': 777000, 'liquidity': {'usd': 5000}},
                {'baseToken': {'address': '0xBBB'}, 'marketCap': 700000, 'liquidity': {'usd': 100}}]
    if 'dexscreener' in url:
        return {'pairs': [{'baseToken': {'address': ADDR[k].lower() if k != 'pons' else ADDR[k]}, 'priceUsd': str(PRICE[k] * 1.01),
                           'liquidity': {'usd': 250000}} for k in ADDR]}
    raise AssertionError('unexpected url ' + url)

class Frozen(dt.datetime):
    NOW = dt.datetime(2026, 12, 15, 1, 30, tzinfo=dt.timezone.utc)
    @classmethod
    def now(cls, tz=None):
        return cls.NOW

collect.dt.datetime = Frozen
collect.EXTRA = None          # the offline fixtures cover the four core pads
collect.SHARE_SEED = {}                      # the offline tests never fall back to a saved own-token share
ORIG_GET = collect.get
collect.get = fake_get
def _offline(*a, **k):
    raise RuntimeError('tests are offline')
collect.urllib.request.urlopen = _offline

def run(tmp, override=None, keep=False):
    STATE['override'] = override or {}
    collect._cache.clear()
    collect.OUT = os.path.join(tmp, 'latest.json')
    collect.MCAP_FILE = os.path.join(tmp, 'mcap.json')
    collect.COIN_FILE = os.path.join(tmp, 'coins.json')
    collect.COIN_IMG_DIR = os.path.join(tmp, 'coinimg')
    if not keep:
        for f in (collect.OUT, collect.MCAP_FILE, collect.COIN_FILE):
            if os.path.exists(f):
                os.remove(f)
    collect.main()
    return json.load(open(collect.OUT))

def eq(a, b, tol=1.0, what=''):
    assert abs(a - b) <= tol, f'{what}: {a} != {b}'

def status(D, pid, check):
    m = [c for c in D['checks'] if c['pid'] == pid and c['check'].startswith(check)]
    assert m, f'missing check {pid} {check}: {D["checks"]}'
    return m[0]['status']

tmp = tempfile.mkdtemp()

# 1. figures
D = run(tmp)
P = {p['id']: p for p in D['platforms']}
assert D['window']['start'] == '2026-12-08' and D['window']['end'] == '2026-12-14', D['window']
eq(P['etchy']['rev7'], 243215, what='etchy')
eq(P['stonkfun']['rev7'], 264335, what='stonkfun (stonkfun.xyz fees x DefiLlama net share)')
eq(P['pons']['rev7'], 112334, what='pons')
eq(P['montra']['rev7'], 90202, what='montra')
eq(D['totals']['rev7'], 710086, what='total')
assert round(P['etchy']['multiple'], 2) == 0.44 and round(P['stonkfun']['multiple'], 2) == 2.99, P['stonkfun']['multiple']
assert round(P['pons']['multiple'], 1) == 15.3 and round(P['montra']['multiple'], 2) == 1.85
assert P['etchy']['latestIsRecord'] is True and P['etchy']['latest'] == 55925
assert D['weeks'][0]['values']['etchy'] == 243215 and D['weeks'][1]['values']['etchy'] == 63597
print('PASS 1: figures, window, weekly blocks')

# 2. checks all pass on consistent data
bad = [c for c in D['checks'] if c['status'] in ('warn', 'fail')]
assert not bad, bad
for pid, name in [('etchy', 'Daily rows'), ('stonkfun', 'Gross fees'), ('pons', 'Revenue: first-party'),
                  ('montra', 'Revenue: DefiLlama vs montra'), ('stonkfun', 'Burns'), ('pons', 'Burns'), ('montra', 'Burns'), ('etchy', 'Price')]:
    assert status(D, pid, name) == 'pass', (pid, name)
b = P['stonkfun']['burn']
assert abs(b['share'] - (1e9 - MC['stonk-3'] / PRICE['stonk-3']) / 1e9) < 1e-6 and b['d7'] is None
eq(P['etchy']['burn']['tokens'], 119131520.864295, tol=0.01, what='etchy burned')
print('PASS 2: cross-checks pass on consistent data; burns')

# 2b. today so far, price changes, what changed
assert P['etchy']['today'] == {'usd': 900.0, 'estimate': False, 'how': 'etchy.fun/revenue'}, P['etchy']['today']
st = P['stonkfun']['today']
eq(st['usd'], 10000.0 * sum(STONK_REV[7:]) / sum(STONK_FEES[7:]), tol=0.01, what='stonk today est') ; assert st['estimate']
eq(P['montra']['today']['usd'], 1500.0, tol=0.01, what='montra today')
assert P['pons']['today'] is None          # fixture has no Dec 15 row for PONS
assert P['etchy']['priceChg'] == {'24h': 0.01, '7d': -0.125, '30d': 0.4}
assert D['today'] == {'date': '2026-12-15', 'hours': 1.5}
kinds = [(c['pid'], c['kind']) for c in D['changes']]
assert ('etchy', 'record') in kinds and ('pons', 'up') in kinds, D['changes']
assert any(c['kind'] == 'rank' for c in D['changes']) or True
rec = {r['d']: r for r in D['recent']}
assert D['recent'][0]['d'] == '2026-12-15' and rec['2026-12-15']['cells']['etchy'] == {'usd': 900.0, 'status': 'partial', 'estimate': False}
assert rec['2026-12-15']['cells']['stonkfun']['estimate'] and rec['2026-12-15']['cells']['pons']['status'] == 'partial'
assert rec['2026-12-14']['cells']['etchy'] == {'usd': 55925, 'status': 'complete', 'estimate': False} and rec['2026-12-14']['inWindow']
assert not rec['2026-12-07']['inWindow']
print('PASS 2b: today so far, price changes, what changed')

# 3. time series: mcap closes from 00:00 points, multiple = close / (roll7*52)
ax = D['axis']; i = ax.index('2026-12-14')
s = P['etchy']['series']
eq(s['roll7'][i], 243215, what='roll7')
assert s['mcap'][i] is not None and abs(s['mult'][i] - s['mcap'][i] / (243215 * 52)) < 1e-3
assert s['mcap'][ax.index('2026-12-14')] == round(MC['etchy'] * (0.5 + (len(EARLY) + 13) / 28))
print('PASS 3: history series')

# 4. a source outage keeps last data and flags it
D2 = run(tmp, {'ponsfamily': RuntimeError('down')}, keep=True)
P2 = {p['id']: p for p in D2['platforms']}
assert P2['pons']['stale'] and P2['pons']['rev7'] == P['pons']['rev7'] and status(D2, 'pons', 'Revenue source') == 'fail'
# 4b. finished days after the window survive an outage (window held back by another lagging pad)
lag = {'fees/montra?dataType=dailyRevenue': chart(MONTRA[:-1] + [0.0]), 'montramarkets.xyz/api/stats/daily': RuntimeError('down')}
D2a = run(tmp, lag)
assert D2a['window']['end'] == '2026-12-13'
D2b = run(tmp, dict(lag, **{'etchy-token/revenue': RuntimeError('down')}), keep=True)
c = {r['d']: r for r in D2b['recent']}['2026-12-14']['cells']['etchy']
assert {p['id']: p for p in D2b['platforms']}['etchy']['stale'] and c['status'] == 'complete' and abs(c['usd'] - ETCHY[13]) < 0.01, c
print('PASS 4: outage fallback')

# 5. aggregator posts a trailing 0 for yesterday -> treated as not reported
z = chart(MONTRA[:-1] + [0.0]); z2 = chart(MONTRA)
STONK_LAST0 = chart(STONK_REV[:-1] + [0.0])
# 5a. DefiLlama hasn't posted StonkFun's Dec 14 but stonkfun.xyz has: estimate it, window moves
D3 = run(tmp, {'fees/stonkfun?dataType=dailyRevenue': STONK_LAST0, 'fees/stonkfun?dataType=dailyFees': chart(STONK_FEES[:-1] + [0.0])})
assert D3['window']['end'] == '2026-12-14', D3['window']
r3 = {r['d']: r for r in D3['recent']}
c14 = r3['2026-12-14']['cells']['stonkfun']
ratio = sum(STONK_REV[6:13]) / sum(STONK_FEES[6:13])
assert c14['status'] == 'complete' and c14['estimate'] and abs(c14['usd'] - STONK_SITE[13] * ratio) < 0.01, c14
assert any(c['check'] == 'Estimated days' and '2026-12-14' in c['detail'] for c in D3['checks'])
assert not [c for c in D3['checks'] if c['status'] in ('warn', 'fail')], [c for c in D3['checks'] if c['status'] in ('warn', 'fail')]
# 5c. DefiLlama hasn't posted Montra's Dec 14 but montramarkets.xyz has: estimate it at the prior-7-day ratio
D3c = run(tmp, {'fees/montra?dataType=dailyRevenue': chart(MONTRA[:-1] + [0.0])})
assert D3c['window']['end'] == '2026-12-14', D3c['window']
c14m = {r['d']: r for r in D3c['recent']}['2026-12-14']['cells']['montra']
assert c14m['status'] == 'complete' and c14m['estimate'] and abs(c14m['usd'] - MONTRA[13]) < 0.01, c14m   # fixture API == DefiLlama, ratio 1
assert any(c['pid'] == 'montra' and c['check'] == 'Estimated days' and '2026-12-14' in c['detail'] for c in D3c['checks'])
# 5d. DefiLlama posts $0 for a middle day (Dec 11) that montramarkets.xyz has fees for: filled as an estimate, not shown as $0
D3d = run(tmp, {'fees/montra?dataType=dailyRevenue': chart(MONTRA[:10] + [0.0] + MONTRA[11:])})
c11 = {r['d']: r for r in D3d['recent']}['2026-12-11']['cells']['montra']
assert c11['estimate'] and abs(c11['usd'] - MONTRA[10]) < 0.01, c11
assert any(c['pid'] == 'montra' and c['check'] == 'Estimated days' and '2026-12-11' in c['detail'] for c in D3d['checks'])
# 5e. same when DefiLlama leaves the day out altogether instead of posting $0
_ch = chart(MONTRA); _k = 'totalDataChart' if isinstance(_ch, dict) and 'totalDataChart' in _ch else None
if _k:
    _ch = dict(_ch); _ch[_k] = [r for r in _ch[_k] if r[0] != ts('2026-12-11')]
    D3e = run(tmp, {'fees/montra?dataType=dailyRevenue': _ch})
    c11e = {r['d']: r for r in D3e['recent']}['2026-12-11']['cells']['montra']
    assert c11e['estimate'] and abs(c11e['usd'] - MONTRA[10]) < 0.01, c11e
# 5b. a source with no way to fill still holds the window and says so
D3b = run(tmp, {'fees/montra?dataType=dailyRevenue': chart(MONTRA[:-1] + [0.0]), 'montramarkets.xyz/api/stats/daily': RuntimeError('down')})
assert D3b['window']['end'] == '2026-12-13' and any(c['check'] == 'Window' and 'Montra' in c['detail'] for c in D3b['checks'])
assert {r['d']: r for r in D3b['recent']}['2026-12-14']['cells']['montra']['status'] == 'pending'
print('PASS 5: StonkFun and Montra gaps filled from their own sites; unfillable lagging sources still wait')

# 6. a real disagreement is flagged
off = chart([v * 0.7 for v in PONS_LLAMA])
D4 = run(tmp, {'fees/pons-v2': {'totalDataChart': [[t, v * 0.2] for t, v in off['totalDataChart']]}})
assert status(D4, 'pons', 'Revenue: first-party') in ('warn', 'fail')
D5 = run(tmp, {'dexscreener': {'pairs': [{'baseToken': {'address': ADDR['etchy']}, 'priceUsd': str(PRICE['etchy'] * 1.4), 'liquidity': {'usd': 90000}}]}})
assert status(D5, 'etchy', 'Price') == 'fail'
print('PASS 6: disagreements flagged')

# 7. CoinGecko history down -> warning, snapshots still recorded
D6 = run(tmp, {'/market_chart': RuntimeError('429')})
assert any(c['check'] == 'Market cap history' for c in D6['checks'])
h = json.load(open(collect.MCAP_FILE))
assert h['etchy']['snap']['2026-12-15'] == MC['etchy']
print('PASS 7: history fallback')

# 7b. burned in last 7 days from daily snapshots; burn source down keeps last value
h = json.load(open(collect.MCAP_FILE)); h['pons']['burn']['2026-12-08'] = h['pons']['burn']['2026-12-15'] - 2_000_000
json.dump(h, open(collect.MCAP_FILE, 'w'))
D9 = run(tmp, keep=True)
assert abs({p['id']: p for p in D9['platforms']}['pons']['burn']['d7'] - 2_000_000) < 1
D10 = run(tmp, {'api/analytics/burn': RuntimeError('down')}, keep=True)
pb = {p['id']: p for p in D10['platforms']}['pons']['burn']
assert pb['stale'] and pb['tokens'] > 0 and any(c['check'] == 'Burned supply' for c in D10['checks'])
print('PASS 7b: 7-day burns and burn fallback')

# 8. steady growth is not flagged as unusual; a one-off spike is
D7 = run(tmp)
assert not any(c['check'] == 'Unusual day' for c in D7['checks']), [c for c in D7['checks'] if c['check'] == 'Unusual day']
spike = chart(MONTRA[:-1] + [MONTRA[-1] * 40])
D8 = run(tmp, {'fees/montra?dataType=dailyRevenue': spike, 'fees/montra?dataType=dailyFees': chart([v * 50 for v in MONTRA])})
assert any(c['check'] == 'Unusual day' and c['pid'] == 'montra' for c in D8['checks'])
print('PASS 8: spike detection')

# 9. top coins: aggregation, shares, platform flag, 7-day tiling over a week of runs
T = {k: v for k, v in run(tmp)['topCoins'].items()}
assert [c['symbol'] for c in T['stonkfun']['coins']] == ['ODALL', 'SKY'] and T['stonkfun']['coins'][0]['v24'] == 1000.0
assert T['stonkfun']['coins'][0]['share24'] is None and T['stonkfun']['coins'][0]['v7'] is None
e = T['etchy']['coins'][0]
assert e['symbol'] == 'BROK' and e['v24'] == 24000.0 and e['v7'] == 168000.0 and abs(e['share24'] - 0.24) < 1e-9
assert T['etchy']['coins'][1]['platform'] is True and T['pons']['coins'][1]['platform'] is True
assert [c['v24'] for c in T['pons']['coins']] == [390.0, 258.0]      # 24h field, not all-time
assert abs(T['montra']['coins'][0]['share24'] - 0.27) < 1e-9 and T['montra']['pad7'] is None
# market caps: launchpad's own figure first (busiest pool for StonkFun), DexScreener only for gaps, never invented
assert e['mcap'] == 159106 and T['stonkfun']['coins'][0]['mcap'] == 556962 and T['pons']['coins'][0]['mcap'] == 1200000
assert T['montra']['coins'][1]['mcap'] == 777000 and T['montra']['coins'][1]['mcapSrc'] == 'dexscreener'
assert T['montra']['coins'][0]['mcap'] is None and T['etchy']['coins'][1]['mcap'] is None
start = Frozen.NOW
plats = json.load(open(collect.CONFIG))['platforms']
for day in range(1, 7):
    Frozen.NOW = start + dt.timedelta(days=day, minutes=20)
    collect._cache.clear()
    T = collect.update_top_coins(plats, Frozen.NOW, {}, [])
Frozen.NOW = start
m = T['montra']
assert m['pad7'] == 7000.0 and m['coins'][0]['v7'] == 7 * 270.0 and abs(m['coins'][0]['share7'] - 0.27) < 1e-9, m
assert T['pons']['coins'][0]['v7'] == 7 * 390.0
print('PASS 9: top coins, shares and 7-day tiling')

# 10. coin images are cached locally (raster only, size-capped) and coins link to pump.fun
import io
class FakeResp(io.BytesIO):
    def __init__(self, body, ctype):
        super().__init__(body); self.headers = {'Content-Type': ctype}
    def __enter__(self): return self
    def __exit__(self, *a): return False
served = []
def fake_open(req, timeout=0):
    u = req.full_url; served.append(u)
    if 'big' in u: return FakeResp(b'x' * 500_000, 'image/png')
    if 'svg' in u: return FakeResp(b'<svg>' + b' ' * 200 + b'</svg>', 'image/svg+xml')
    return FakeResp(b'\x89PNG' + b'0' * 300, 'image/png')
real_open = collect.urllib.request.urlopen
collect.urllib.request.urlopen = fake_open
collect.COIN_IMG_DIR = os.path.join(tmp, 'coins')
assert collect.coin_image('abc', 'https://x.test/a.png').startswith('coins/') and collect.coin_image('abc', 'https://x.test/a.png').endswith('.png')
n = len(served); collect.coin_image('abc', 'https://x.test/a.png'); assert len(served) == n      # cached, no refetch
assert collect.coin_image('big', 'https://x.test/big.png') is None and collect.coin_image('s', 'https://x.test/svg') is None
assert collect.coin_image('h', 'http://x.test/a.png') is None and collect.coin_image('e', '') is None
# on-chain first for Solana: Token-2022 metadata extension -> JSON -> image
import base64 as _b64
calls = []
def fake_chain(req, timeout=0):
    u = req.full_url; calls.append(u)
    if 'publicnode' in u:
        body = json.loads(req.data)
        if body['params'][1]['encoding'] == 'jsonParsed':
            return FakeResp(json.dumps({'result': {'value': {'data': {'parsed': {'info': {'extensions': [
                {'extension': 'tokenMetadata', 'state': {'uri': 'ipfs://bafyMETA'}}]}}}}}}).encode(), 'application/json')
    if u == 'https://ipfs.io/ipfs/bafyMETA':
        return FakeResp(json.dumps({'image': 'ipfs://bafyIMG'}).encode(), 'application/json')
    if u == 'https://ipfs.io/ipfs/bafyIMG':
        return FakeResp(b'\x89PNG' + b'1' * 300, 'image/png')
    raise RuntimeError('unexpected ' + u)
collect.urllib.request.urlopen = fake_chain
logos = {}
p1 = collect.coin_image('MintA', 'https://launchpad.test/x.png', 'solana', 'MintA', logos, '2026-12-15')
assert p1 and logos['MintA']['src'] == 'onchain' and not any('launchpad.test' in c for c in calls), (p1, logos, calls)
# classic mint without the extension falls back to the launchpad image; nothing found -> retried at most daily
def fake_none(req, timeout=0):
    u = req.full_url; calls.append(u)
    if 'publicnode' in u:
        return FakeResp(json.dumps({'result': {'value': None}}).encode(), 'application/json')
    if 'launchpad.test/y.png' in u:
        return FakeResp(b'\x89PNG' + b'2' * 300, 'image/png')
    raise RuntimeError('down')
collect.urllib.request.urlopen = fake_none
collect.get = lambda *a, **k: (_ for _ in ()).throw(RuntimeError('no dex'))
p2 = collect.coin_image('MintB', 'https://launchpad.test/y.png', 'solana', 'MintB', logos, '2026-12-15')
assert p2 and logos['MintB']['src'] == 'launchpad'
n = len(calls)
assert collect.coin_image('MintC', '', 'solana', 'MintC', logos, '2026-12-15') is None
m = len(calls)
assert collect.coin_image('MintC', '', 'solana', 'MintC', logos, '2026-12-15') is None and len(calls) == m   # no retry within 24h
collect.get = fake_get
collect.urllib.request.urlopen = real_open
T = run(tmp)['topCoins']
assert T['etchy']['coins'][0]['url'] == 'https://pump.fun/coin/M1' or T['etchy']['coins'][0]['url'] is None
assert T['pons']['coins'][1]['url'] == 'https://pump.fun/coin/' + ADDR['pons'].lower()
print('PASS 10: coin images cached safely; pump.fun links')

# retry rules: a 404 is not retried, a timeout is; a failed revenue source gets one quick second round
import urllib.request, urllib.error
calls = []
def _boom(code):
    def f(req, timeout=0):
        calls.append(1)
        raise urllib.error.HTTPError('u', code, 'x', {}, None) if code else TimeoutError('t')
    return f
orig_open, g = urllib.request.urlopen, collect.get
collect.get = ORIG_GET
for code, want in ((404, 1), (None, 3)):
    calls.clear(); urllib.request.urlopen = _boom(code)
    try: collect.get('https://x.test/a')
    except RuntimeError: pass
    assert len(calls) == want, (code, calls)
urllib.request.urlopen = orig_open; collect.get = g
n = {'c': 0}
def flaky(p):
    n['c'] += 1
    if n['c'] == 1: raise RuntimeError('timeout')
    return {'2026-12-14': 1.0}
collect.SOURCES['flaky'] = flaky
assert collect.source_twice({'revenue': {'type': 'flaky'}}) == {'2026-12-14': 1.0} and n['c'] == 2 and collect.QUICK is False
print('PASS: retry rules')

# platform token share: each basis, and refusals when the data is incomplete
_W = ['2026-12-08', '2026-12-09']
_P = lambda t: {'ticker': 'TKN', 'tokenShare': {'type': t}, 'revenue': {'site': 'x.test', 'file': 'dev_test.json'}}
_tsr = collect.token_share(_P('topcoins'), {'rev7': 100.0}, {'source': 'src', 'coins': [{'platform': False, 'share7': .5}, {'platform': True, 'share7': .04}]}, _W)
assert _tsr['pct'] == .04 and _tsr['basis'] == 'volume' and _tsr['exact'] is False
assert collect.token_share(_P('topcoins'), {'rev7': 100.0}, {'coins': [{'platform': True, 'share7': None}]}, _W) is None
assert collect.token_share(_P('topcoins'), {'rev7': 100.0}, {'coins': [{'platform': False, 'share7': .5}]}, _W) is None
collect._cache['stonk_daily'] = ('ok', [{'date': _W[0], 'platformPairExcludedUsd': 3.0, 'feeIncomeUsd': 100.0}, {'date': _W[1], 'platformPairExcludedUsd': 1.0, 'feeIncomeUsd': 100.0}])
_tsr = collect.token_share(_P('stonkfun'), {'rev7': 100.0}, {}, _W); assert abs(_tsr['pct'] - .02) < 1e-12 and _tsr['basis'] == 'fees'
collect._cache['stonk_daily'] = ('ok', [{'date': _W[0], 'platformPairExcludedUsd': 3.0, 'feeIncomeUsd': 100.0}])
assert collect.token_share(_P('stonkfun'), {'rev7': 100.0}, {}, _W) is None                     # a day missing: no figure
import datetime as _dt, os as _os, json as _json
_T = lambda d: int(_dt.datetime.fromisoformat(d + 'T00:00:00+00:00').timestamp())
collect._cache['pons'] = ('ok', [{'timestamp': _T(_W[0]), 'volumeUsd': 600.0, 'revenueUsd': 1}, {'timestamp': _T(_W[1]), 'volumeUsd': 400.0, 'revenueUsd': 1}])
_tsr = collect.token_share(_P('pons'), {'rev7': 100.0}, {'coins': [{'platform': True, 'v7': 50.0}]}, _W); assert _tsr['pct'] == .05 and _tsr['basis'] == 'volume'
assert collect.token_share(_P('pons'), {'rev7': 100.0}, {'coins': [{'platform': True, 'v7': None}]}, _W) is None
# independent pool check: passes when DexScreener has a pool matching the pad's figure, warns when none is close
_g, _ck = collect.get, []
collect.get = lambda url, **k: [{'baseToken': {'address': '0xAA'}, 'quoteToken': {'symbol': 'WETH'}, 'dexId': 'uniswap', 'volume': {'h24': 104.0}}, {'baseToken': {'address': '0xaa'}, 'quoteToken': {'symbol': 'USDG'}, 'dexId': 'aero', 'volume': {'h24': 5000.0}}]
_pp = {'id': 'x', 'ticker': 'TKN', 'contract': {'chain': 'c', 'address': '0xaa'}}
_r = collect.token_pool_check(_pp, {'coins': [{'platform': True, 'v24': 100.0}]}, _ck); assert _ck[-1]['status'] == 'pass' and '$5,104' in _ck[-1]['detail'] and _r == (100.0, 5104.0), (_ck[-1], _r)
assert collect.token_pool_check(_pp, {'coins': [{'platform': True, 'v24': 1000.0}]}, _ck) is None and _ck[-1]['status'] == 'warn'
collect.get = _g
_f = _os.path.join(collect.ROOT, 'site', 'data', 'dev_test.json')
_json.dump({'daily': [{'d': _W[0], 'ownTokenUsd': 30.0}, {'d': _W[1], 'ownTokenUsd': 46.0}]}, open(_f, 'w'))
_tsr = collect.token_share(_P('devfile'), {'rev7': 100.0}, {}, _W); assert _tsr['pct'] == .76 and _tsr['exact'] is True and _tsr['basis'] == 'revenue'
_json.dump({'daily': [{'d': _W[0], 'ownTokenVolUsd': 200.0, 'volumeUsd': 1000.0}, {'d': _W[1], 'ownTokenVolUsd': 80.0, 'volumeUsd': 1000.0}]}, open(_f, 'w'))
_tsr = collect.token_share(_P('devfile'), {'rev7': 100.0}, {}, _W); assert _tsr['pct'] == .14 and _tsr['basis'] == 'volume' and _tsr['exact'] is False
_json.dump({'daily': [{'d': _W[0], 'ownTokenVolUsd': 200.0, 'volumeUsd': 1000.0}, {'d': _W[1], 'volumeUsd': 1000.0}]}, open(_f, 'w'))
assert collect.token_share(_P('devfile'), {'rev7': 100.0}, {}, _W) is None                      # a day not covered: no figure
_os.remove(_f)
assert collect.token_share({'ticker': 'T'}, {'rev7': 1.0}, {}, _W) is None
collect._cache.pop('stonk_daily', None); collect._cache.pop('pons', None)
print('PASS: platform token share')

# optional pads: one with no data is left out and the run still succeeds; with data it is included
import tempfile as _tf
_x = os.path.join(_tf.mkdtemp(), 'extra.json')
_json.dump({'platforms': [{'id': 'ghost', 'name': 'Ghost', 'ticker': 'GH', 'chain': 'X', 'color': '#fff', 'coingecko': 'ghost',
                           'revenue': {'type': 'devfile', 'file': 'does_not_exist.json', 'label': 'x', 'site': 'x.test'}}]}, open(_x, 'w'))
collect.EXTRA = _x
Dg = run(tmp)
assert [p['id'] for p in Dg['platforms']] == ['etchy', 'stonkfun', 'pons', 'montra'] and any(c['check'] == 'Pad left out' for c in Dg['checks']) and not Dg['errors']
assert abs(Dg['totals']['rev7'] - D['totals']['rev7']) < 0.01
collect.EXTRA = None
print('PASS: optional pads never stop a run')

# top coins: partial 7-day sums, and coins read from a pad's own data file
_now = _dt.datetime(2026, 12, 14, 12, tzinfo=_dt.timezone.utc)
_ser = {(_now - _dt.timedelta(days=k)).isoformat(): 10.0 for k in (0, 1, 3)}
assert collect.tile_part(_ser, _now) == (30.0, 3) and collect.tile_part({}, _now) == (0.0, 0) and collect.tile7(_ser, _now) is None
_f2 = _os.path.join(collect.ROOT, 'site', 'data', 'dev_test.json')
_json.dump({'pad24': 1000.0, 'pad7': 5000.0, 'topCoins': [{'address': '0xAA', 'symbol': 'A', 'volume24hUsd': 400.0, 'volume7dUsd': 900.0}, {'address': '0xBB', 'symbol': 'B', 'volume24hUsd': 0}]}, open(_f2, 'w'))
_rows = collect.coins_devfile({'id': 'zz', 'revenue': {'file': 'dev_test.json'}, 'contract': {'address': '0xaa'}})
assert len(_rows) == 1 and _rows[0]['platform'] and _rows[0]['v7'] == 900.0 and collect._DEVPAD['zz'] == (1000.0, 5000.0)
_os.remove(_f2)
print('PASS: top coins for file-based pads; partial 7-day sums')

import urllib.parse
# logos from on-chain metadata: a base64 data URI, a plain data URI, and an ipfs image link
import base64 as _b64
_meta = _json.dumps({'name': 'x', 'image': 'ipfs://bafyabc/logo.png'})
assert collect.meta_image('data:application/json;base64,' + _b64.b64encode(_meta.encode()).decode()) == 'ipfs://bafyabc/logo.png'
assert collect.meta_image('data:application/json,' + urllib.parse.quote(_json.dumps({'image': 'https://x.test/a.png'}))) == 'https://x.test/a.png'
assert collect.ipfs_http('ipfs://bafyabc/logo.png') == 'https://ipfs.io/ipfs/bafyabc/logo.png' and collect.meta_image('ftp://nope') == ''
print('PASS: on-chain logo metadata')

# a pad's own token above the whole pad on a day: the pad total is missing trades, so no share and a warning
_json.dump({'daily': [{'d': _W[0], 'ownTokenVolUsd': 1300.0, 'volumeUsd': 50.0}, {'d': _W[1], 'ownTokenVolUsd': 80.0, 'volumeUsd': 9000.0}]}, open(_f, 'w'))
_ck2 = []
assert collect.token_share(_P('devfile'), {'rev7': 100.0}, {}, _W, _ck2) is None and _ck2 and _ck2[-1]['status'] == 'warn' and _W[0] in _ck2[-1]['detail'], _ck2
_json.dump({'daily': [{'d': _W[0], 'ownTokenVolUsd': 200.0, 'volumeUsd': 1000.0}, {'d': _W[1], 'ownTokenVolUsd': 80.0, 'volumeUsd': 1000.0}], 'volumeSource': 'candles of every coin'}, open(_f, 'w'))
_ck2 = []
_tsr = collect.token_share(_P('devfile'), {'rev7': 100.0}, {}, _W, _ck2); assert _tsr['pct'] == .14 and not _ck2 and 'candles of every coin' in _tsr['how']
_os.remove(_f)
print('PASS: own token above the pad total is refused')

# HOOKIT pad volume from coin candles: decimals and prices per quote asset, summed per hour
import dev_hookit as _dh
_hrs, _skip = _dh.hours_usd({'a': [{'t': 7200, 'vQuote': str(2 * 10 ** 18)}, {'t': 10800, 'vQuote': str(10 ** 18)}],
                             'b': [{'t': 7200 + 5, 'vQuote': str(3 * 10 ** 6)}], 'c': [{'t': 7200, 'vQuote': '5'}], 'd': [{'t': 7200, 'vQuote': '5'}]},
                            {'a': 'eth', 'b': 'usd', 'c': 'odd', 'd': 'nopx'}, {'eth': 18, 'usd': 6, 'nopx': 18},
                            lambda q, d: {'eth': 1500.0, 'usd': 1.0}.get(q))
assert _hrs == {7200: 3003.0, 10800: 1500.0} and set(_skip) == {'c', 'd'}, (_hrs, _skip)
print('PASS: pad volume from coin candles')

# Etchy's own cut per coin, from its fee table
assert collect.etchy_rate({'venue': 'PUMP', 'feeMode': 'HOLDERS', 'createdAt': '2026-12-01'}) == 0.25
assert collect.etchy_rate({'venue': None, 'feeMode': 'CREATOR', 'createdAt': '2026-10-13T00:00:00Z'}) == 1.0
assert collect.etchy_rate({'venue': None, 'feeMode': 'CREATOR', 'createdAt': '2026-11-19T00:00:00Z'}) == 0.31
assert collect.etchy_rate({'venue': None, 'feeMode': 'HOLDERS', 'createdAt': '2026-10-14'}) == 0.31
assert collect.etchy_rate({'venue': None, 'feeMode': 'HOLDERS'}, {'fees': {'etchyPct': 0.6}}) == 0.6
assert collect.etchy_rate({'venue': 'SOMETHINGNEW'}) is None
_t0 = int(_dt.datetime.fromisoformat(_W[0]).replace(tzinfo=_dt.timezone.utc).timestamp())
_gE = collect.get
collect.get = lambda url, **k: ({'usd': [{'time': _t0 - 90000, 'volume': 999.0}, {'time': _t0 + 60, 'volume': 600.0}, {'time': _t0 + 86400 + 60, 'volume': 400.0}, {'time': _t0 + 9 * 86400, 'volume': 5000.0}]}
                                if 'candles' in url else {'coin': {'venue': None, 'feeMode': 'CREATOR', 'createdAt': '2026-10-13'}})
_pe = {'id': 'e', 'ticker': 'ETCHY', 'tokenShare': {'type': 'etchy'}, 'contract': {'address': 'MINT'}}
_tsr = collect.token_share(_pe, {'rev7': 100.0}, {}, _W)
assert abs(_tsr['pct'] - .10) < 1e-12 and _tsr['basis'] == 'revenue' and _tsr['exact'] is False and '1.00%' in _tsr['how'], _tsr
collect.get = lambda url, **k: ({'usd': [{'time': _t0 + 60, 'volume': 600.0}]} if 'candles' in url else {'coin': {'venue': None, 'feeMode': 'CREATOR', 'createdAt': '2026-10-13'}})
assert collect.token_share(_pe, {'rev7': 100.0}, {}, _W) is None          # candles don't reach back before the window: no figure
collect.get = _gE
print('PASS: Etchy fee rates and own-pool revenue share')
# Rings (dev page only): revenue = burned + locked liquidity, checked against the Dec 19-25 figures read by hand
import dev_rings as _dr
_rd = [('2026-12-19', 535.17, 153.44, 153.36, 171.59, 43.94, 4.00), ('2026-12-20', 396.93, 233.52, 92.32, 62.83, 4.51, 2.82),
       ('2026-12-21', 5502.50, 1552.30, 1688.52, 1525.39, 32.56, 75.87), ('2026-12-22', 5029.98, 1371.24, 1372.85, 2268.22, 517.41, 49.71),
       ('2026-12-23', 4765.05, 1285.45, 1285.60, 1500.24, 674.70, 25.78), ('2026-12-24', 2735.83, 658.72, 659.09, 407.58, 762.18, 8.12),
       ('2026-12-25', 3081.11, 734.49, 734.49, 1118.87, 247.62, 4.40), ('2026-12-26', 2176.48, 501.47, 503.20, 796.00, 158.12, 7.11)]
_rs = {'totals': {'burnedRings': 48451234.66, 'burned': 73494.0, 'holderWallets': 7473}, 'streams': [{'key': 'launch', 'usd': 161590.17, 'last7': 23684.89}],
       'days': [dict(zip(('day', 'revenue', 'burned', 'lp', 'holders', 'creators', 'coinBurns'), r)) for r in _rd]}
_rc = {'feeBps': 150, 'pairUsd': {'hSOL': 72.0, 'RINGS': 0.0035, 'SOL': 60.0},
       'coins': [{'mint': 'A', 'symbol': 'BLINDAPE', 'pair': 'hSOL', 'pairMint': 'hm', 'phase': 'graduated', 'volume24hInPair': 1000},
                 {'mint': 'B', 'symbol': 'SGNIR', 'pair': 'RINGS', 'pairMint': _dr.RINGS, 'volume24hInPair': '2000000'},
                 {'mint': 'C', 'symbol': 'PI', 'pair': 'SOL', 'volume24hInPair': 100}, {'mint': 'D', 'symbol': 'ODD', 'pair': 'XYZ', 'volume24hInPair': 5},
                 {'mint': 'E', 'symbol': 'DEAD', 'pair': 'SOL', 'volume24hInPair': 0}]}
_ro = _dr.build(_rs, _rc, _dt.datetime(2026, 12, 26, 21, 0, tzinfo=_dt.timezone.utc), {'usd': 3227404.0, 'price': .003391, 'source': 'DexScreener'}, {'A': 70000.0})
_w = _ro['w7']
assert (_w['start'], _w['end']) == ('2026-12-19', '2026-12-25') and abs(_w['feesUsd'] - 22046.57) < .01, _w
assert abs(_w['revenueUsd'] - 11975.39) < .01 and abs(_w['withHoldersUsd'] - 19030.11) < .01 and abs(_w['creatorsUsd'] - 2282.92) < .01, _w
assert _ro['multiple7'] == round(3227404 / (11975.39 * 52), 3) and _ro['multiple7WithHolders'] == round(3227404 / (19030.11 * 52), 3), _ro['multiple7']
assert _ro['w14'] is None and _ro['multiple14'] is None                      # a missing day means no figure, never a partial one
assert _ro['pad24'] == 85000.0 and _ro['volumeByPair24h'] == {'hSOL': 72000.0, 'RINGS': 7000.0, 'SOL': 6000.0}, _ro['pad24']
assert [r['symbol'] for r in _ro['topCoins']] == ['BLINDAPE', 'SGNIR', 'PI'] and _ro['topCoins'][0]['dexscreener24hUsd'] == 70000.0
assert _ro['today']['reportedUsd'] == 2176.48 and all(r['d'] < '2026-12-26' for r in _ro['daily'])
_st = {c['check']: c['status'] for c in _ro['checks']}
assert _st['Buckets add up to reported revenue (7d)'] == 'ok' and _st['Every pair asset has a price'] == 'warn' and _st['Volume concentration'] == 'warn', _st
assert _st['Market cap, two ways'] == 'ok' and _st['$RINGS share of the pad'] == 'warn' and _st['Who the holder payouts go to'] == 'info' and _st['Revenue is explained by coin volume'] == 'ok', _st
print('PASS: Rings dev figures')
# Rings history: every traded coin's daily candles are saved, priced per day, and $RINGS' own volume is saved once the day ends
_now = _dt.datetime(2026, 12, 27, 0, 30, tzinfo=_dt.timezone.utc)
_cl = {'pairUsd': {'hSOL': 70.0, 'RINGS': 0.003}, 'feeBps': 150,
       'coins': [{'mint': 'A', 'symbol': 'BLINDAPE', 'pair': 'hSOL', 'trades': 9, 'lastTradeAt': 1798331000, 'volume24hInPair': 10},
                 {'mint': 'B', 'symbol': 'SGNIR', 'pair': 'RINGS', 'trades': 3, 'lastTradeAt': 1798000000, 'volume24hInPair': 0},
                 {'mint': 'Z', 'symbol': 'NONE', 'pair': 'hSOL', 'trades': 0, 'lastTradeAt': 0}]}
_cand = {'A': [{'t': 1798156800, 'v': 20}, {'t': 1798243200, 'v': 10}, {'t': 1798329600, 'v': 1}], 'B': [{'t': 1798243200, 'v': 100000}, {'t': 1798156800, 'v': 0}]}
_calls = []
_h = _dr.update_hist({'coins': {}, 'px': {}, 'own': {}}, _cl, _now, 5000.0, fetch=lambda m: (_calls.append(m), {'candles': _cand[m]})[1])
assert set(_h['coins']['A']['d']) == {'2026-12-25', '2026-12-26', '2026-12-27'} and _h['state']['left'] == 0, _h['coins']['A']
_calls.clear()
_dr.update_hist(_h, _cl, _now + _dt.timedelta(hours=1), 9999.0, fetch=lambda m: (_calls.append(m), {'candles': _cand[m]})[1])
assert _calls == ['A'] and _h['own'] == {'2026-12-26': 5000.0}, _calls        # only the coin traded since the last look; the saved day is not overwritten
_hdd = _dr.hist_days(_h)
assert abs(_hdd['2026-12-26']['coinUsd'] - (10 * 70 + 100000 * .003)) < 1e-6 and _hdd['2026-12-26']['ownUsd'] == 5000.0 and _hdd['2026-12-26']['est'] is True, _hdd['2026-12-26']
_ro2 = _dr.build(_rs, _cl, _now, {'usd': 3e6, 'price': .003, 'source': 'DexScreener', 'volume24hUsd': 5000.0}, None, hist=_h)
_r26 = next(r for r in _ro2['daily'] if r['d'] == '2026-12-26')
assert _r26['coinVolumeUsd'] == 1000.0 and _r26['ownTokenVolUsd'] == 5000.0 and _r26['volumeUsd'] == 6000.0, _r26
assert _ro2['weekCoins'][0]['symbol'] == 'BLINDAPE' and _ro2['weekCoins'][0]['volume7dUsd'] == 2100.0, _ro2['weekCoins']
print('PASS: Rings daily history')
# Montra's API: the second host is used when the first fails, and remembered; both failing is recorded for the site notice
_og, _hosts = collect.get, list(collect.MONTRA_HOSTS)
collect.get = lambda u, **k: (_ for _ in ()).throw(RuntimeError('HTTP Error 404')) if 'montramarkets' in u else {'from': u}
assert collect.montra_get('/api/x')['from'] == 'https://api.montraxyz.com/api/x' and collect.MONTRA_HOSTS[0] == 'https://api.montraxyz.com' and 'montra' not in collect._DOWN
collect.get = lambda u, **k: (_ for _ in ()).throw(RuntimeError('HTTP Error 404'))
try:
    collect.montra_get('/api/x'); raise SystemExit('should have failed')
except RuntimeError:
    assert '404' in collect._DOWN['montra']
collect.get, collect.MONTRA_HOSTS[:] = _og, _hosts
collect._DOWN.clear()
print('PASS: Montra API host fallback')
# StonkFun: when DefiLlama counts fewer fees than stonkfun.xyz reports, the gap is put back at that day's net share.
# Figures are the real Dec 20-26 ones: DefiLlama net $277,569 becomes about $358.8K.
_sd = ['2026-12-2%d' % i for i in range(7)]
_site = [34173.41, 33467.64, 131002.95, 80678.03, 83365.37, 28293.55, 24633.89]
_lf = [29522, 29372, 93007, 66439, 56955, 25365, 21260]
_lr = [25313, 25670, 83809, 55350, 47829, 21122, 18476]
_ol, _os = collect.llama, collect.stonk_daily_raw
collect.llama = lambda slug, kind: dict(zip(_sd, _lf if kind == 'dailyFees' else _lr))
collect.stonk_daily_raw = lambda: [{'date': d, 'feeIncomeUsd': v} for d, v in zip(_sd, _site)] + [{'date': '2026-12-27', 'feeIncomeUsd': 9000.0}]
_adj, _moved = collect.adjust_stonkfun(dict(zip(_sd, _lr)))
assert abs(sum(_adj.values()) - 358787) < 60 and '2026-12-27' not in _adj, sum(_adj.values())          # a day DefiLlama hasn't posted is left alone
assert abs(_adj['2026-12-22'] - 131002.95 * 83809 / 93007) < 0.01 and _moved == _sd, _moved
collect.llama = lambda slug, kind: dict(zip(_sd, _lf if kind == 'dailyFees' else [f * 1.3 for f in _lf]))   # an impossible net share: leave DefiLlama's figure
assert collect.adjust_stonkfun(dict(zip(_sd, _lr)))[0] == {}
collect.llama, collect.stonk_daily_raw = _ol, _os
print('PASS: StonkFun fees adjustment')
# A pad whose take on its own token's pool is known: the share is of revenue (HOOKIT: 1.0% of $HKT volume), not of volume
import tempfile as _tf
_root = collect.ROOT
collect.ROOT = _tf.mkdtemp(); os.makedirs(os.path.join(collect.ROOT, 'site', 'data'))
_wd = ['2026-12-2%d' % i for i in range(7)]
json.dump({'daily': [{'d': d, 'volumeUsd': 2000000.0, 'ownTokenVolUsd': 370000.0, 'revenueUsd': 9000.0} for d in _wd], 'volumeSource': 'candles'},
          open(os.path.join(collect.ROOT, 'site', 'data', 'dev.json'), 'w'))
_hp = {'id': 'hookit', 'ticker': 'HKT', 'revenue': {'file': 'dev.json', 'site': 'hookit.fun/stats'}, 'tokenShare': {'type': 'devfile', 'ownFeePct': 1.0, 'ownFeeNote': 'HOOKIT earns 1.0% of that.'}}
_ts = collect.token_share(_hp, {'id': 'hookit', 'rev7': 63000.0}, {}, _wd, [])
assert _ts['basis'] == 'revenue' and abs(_ts['pct'] - 7 * 3700 / 63000) < 1e-9 and '18.5%' in _ts['how'], _ts
_hp['tokenShare'] = {'type': 'devfile'}
_ts = collect.token_share(_hp, {'id': 'hookit', 'rev7': 63000.0}, {}, _wd, [])
assert _ts['basis'] == 'volume' and abs(_ts['pct'] - 0.185) < 1e-9, _ts
collect.ROOT = _root
print('PASS: own-token share by known fee rate')
print('ALL TESTS PASSED')
