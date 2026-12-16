"""Offline test: feed the collector the Dec 2026 figures in each API's real
response format and check it reproduces the numbers we posted for Dec 8-14."""
import datetime as dt
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
import collect  # noqa: E402

days = [f'2026-12-{d:02d}' for d in range(1, 15)]
ts = lambda d: int(dt.datetime.fromisoformat(d).replace(tzinfo=dt.timezone.utc).timestamp())  # noqa: E731

def spread(total, known_tail):
    rest = total - sum(known_tail)
    n = 7 - len(known_tail)
    return [rest / n] * n + known_tail

ETCHY = [238, 402, 1931, 6136, 9484, 8052, 37354, 30388, 12931, 35206, 52096, 23065, 33604, 55925]
STONK = [139750, 152848, 230021, 78431, 43130, 34687, 39197, 57427, 29611, 47645, 38819, 43943, 43195, 41907]
PONS = spread(92446, [10336]) + [15743, 17574, 16352, 15653, 15633, 12435, 18944]
MONTRA = spread(478973, [35862]) + [28659, 22848, 12613, 9663, 6205, 4113, 6101]
# earlier history so "record" detection has something to compare against
EARLY = [f'2026-11-{d:02d}' for d in range(20, 31)]

def fake_get(url, kind='json', tries=3):
    if 'etchy.fun' in url:
        rows = [{'d': d, 'revenueUsd': 100.0} for d in EARLY] + [{'d': d, 'revenueUsd': v} for d, v in zip(days, ETCHY)]
        rows.append({'d': '2026-12-15', 'revenueUsd': 900.0})  # partial day must be ignored
        return {'readAt': 'x', 'totals': {}, 'days': rows}
    if 'stonkfun.xyz' in url:
        out = []
        for d, v in zip(days, STONK):
            q = round(v * 0.1, 2)
            out.append({'date': d, 'revenueUsd': v - q, 'stonkQuoteRevenueUsd': q, 'feeIncomeUsd': v})
        return {'days': list(reversed(out)), 'page': {'nextCursor': None}}
    if 'ponsfamily.com' in url:
        series = [{'timestamp': ts(d), 'volumeUsd': 1, 'launches': 1, 'feesUsd': v * 6, 'revenueUsd': v, 'rwaUsd': 0}
                  for d, v in zip(days, PONS)]
        blob = json.dumps({'initial': {'generatedAt': 1, 'latestDay': 1, 'series': series}}, separators=(',', ':')).replace('"', '\\"')
        return '<html><script>self.__next_f.push([1,"40:[\\"$\\",' + blob + ']"])</script></html>'
    if 'llama.fi' in url:
        return {'totalDataChart': [[ts(d), v] for d, v in zip(days, MONTRA)]}
    if 'coingecko' in url:
        t = ts('2026-12-15') + 30 * 60
        return {'etchy': {'usd': 1, 'usd_market_cap': 5615825, 'last_updated_at': t},
                'stonk-3': {'usd': 1, 'usd_market_cap': 41034874, 'last_updated_at': t},
                'pons': {'usd': 1, 'usd_market_cap': 89473471, 'last_updated_at': t},
                'montra': {'usd': 1, 'usd_market_cap': 8677638, 'last_updated_at': t}}
    raise AssertionError(url)

class FrozenDT(dt.datetime):
    @classmethod
    def now(cls, tz=None):
        return dt.datetime(2026, 12, 15, 1, 30, tzinfo=dt.timezone.utc)

def run(get_fn, out):
    collect.get = get_fn
    collect.OUT = out
    collect.dt.datetime = FrozenDT
    collect.main()
    return json.load(open(out))

tmp = tempfile.mkdtemp()
out = os.path.join(tmp, 'latest.json')
D = run(fake_get, out)
P = {p['id']: p for p in D['platforms']}
def eq(a, b, tol=1.0, what=''):
    assert abs(a - b) <= tol, f'{what}: {a} != {b}'

assert D['window'] == {'context': '2026-12-07', 'start': '2026-12-08', 'end': '2026-12-14',
                       'days': ['2026-12-07'] + days[7:], 'prevStart': '2026-12-01', 'prevEnd': '2026-12-07'}, D['window']
eq(P['etchy']['rev7'], 243215, what='etchy rev7')
eq(P['stonkfun']['rev7'], 302547, what='stonk rev7')
eq(P['pons']['rev7'], 112334, what='pons rev7')
eq(P['montra']['rev7'], 90202, what='montra rev7')
eq(D['totals']['rev7'], 748298, what='total')
eq(P['etchy']['prev7'], 63597, what='etchy prev')
eq(P['stonkfun']['prev7'], 718064, what='stonk prev')
eq(P['pons']['prev7'], 92446, what='pons prev')
eq(P['montra']['prev7'], 478973, what='montra prev')
assert round(P['etchy']['multiple'], 2) == 0.44 and round(P['stonkfun']['multiple'], 1) == 2.6
assert round(P['pons']['multiple'], 1) == 15.3 and round(P['montra']['multiple'], 2) == 1.85
assert round(P['etchy']['revShare'] * 100, 1) == 32.5 and round(P['etchy']['mcapShare'] * 100, 1) == 3.9
assert round(P['etchy']['per1m']) == 43309
assert P['etchy']['latest'] == 55925 and P['etchy']['latestIsRecord'] is True
assert P['etchy']['window'][0] == 37354 and len(P['etchy']['window']) == 8
assert all(not p['stale'] for p in D['platforms']) and D['errors'] == []
print('PASS: posted Dec 8-14 numbers reproduced')

# A source failing must keep its last data and flag it, not zero it.
def broken(url, kind='json', tries=3):
    if 'ponsfamily' in url:
        raise RuntimeError('simulated outage')
    return fake_get(url, kind)
D2 = run(broken, out)
P2 = {p['id']: p for p in D2['platforms']}
assert P2['pons']['stale'] is True and P2['pons']['rev7'] == P['pons']['rev7'], P2['pons']['rev7']
assert any('pons' in e for e in D2['errors'])
print('PASS: failed source keeps last good data and is flagged')

# A source that has not reported yesterday holds the window back a day.
def lagging(url, kind='json', tries=3):
    r = fake_get(url, kind)
    if 'llama.fi' in url:
        r['totalDataChart'] = r['totalDataChart'][:-1]
    return r
D3 = run(lagging, os.path.join(tmp, 'l.json'))
assert D3['window']['end'] == '2026-12-13', D3['window']
print('PASS: window waits for every source to report the day')
