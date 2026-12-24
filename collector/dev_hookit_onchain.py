#!/usr/bin/env python3
"""Dev-only: check HOOKIT's revenue model against what its contracts actually booked on-chain (Ink).

HOOKIT's hooks report every fee they route to the protocol by calling ProtocolRevenueDistributor, which emits
  Notified(currency, amount)          the protocol's share of trading fees
  BuybackNotified(currency, amount)   extra amounts routed to the $HKT buyback
This script sums those events for the last 7 complete UTC days, prices them with the daily prices
dev_hookit.py already saved, and compares the result with the model (protocol = 0.30% of volume).

Sources, in order: Ink's public RPC nodes, then the Blockscout explorer API. No key is needed.
Result goes to site/data/dev.json under "onchain".
"""
import json, os, time, datetime as dt
import collect
import evm

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEV = os.path.join(ROOT, 'site', 'data', 'dev.json')
PRICES = os.path.join(ROOT, 'site', 'data', 'dev_prices.json')
STATE = os.path.join(ROOT, 'site', 'data', 'dev_hookit_onchain.json')
RPCS = ['https://rpc-gel.inkonchain.com', 'https://rpc-qnd.inkonchain.com', 'https://ink.drpc.org']
SCOUT = 'https://explorer.inkonchain.com/api'
DIST = '0xaf9AA3268aa4fCc2a71cE82a24cf717b9E8746E0'
ZERO = '0x0000000000000000000000000000000000000000'
WETH = '0x4200000000000000000000000000000000000006'
T_NOTIFIED = evm.topic('Notified(address,uint256)')
T_BUYBACK = evm.topic('BuybackNotified(address,uint256)')
BLOCK_TIME = 1
MODEL_PROTOCOL_PCT = 0.30
UTC = dt.timezone.utc


def collect_load(p):
    try:
        o = json.load(open(p))
        return o if o.get('v') == 1 else {'v': 1}
    except Exception:  # noqa: BLE001
        return {'v': 1}


def px(closes, d):
    t = dt.date.fromisoformat(d)
    for i in range(8):
        k = (t - dt.timedelta(days=i)).isoformat()
        if k in closes:
            return closes[k]
    return None


def day_logs(rpc, d, head, head_ts, deadline):
    """All fee events of one UTC day: Blockscout first (1,000 events a call), Ink RPC second."""
    t0 = int(dt.datetime.combine(d, dt.time(), UTC).timestamp())
    a = evm.block_at(t0, head, head_ts, BLOCK_TIME) - 120
    b = min(head, evm.block_at(t0 + 86400, head, head_ts, BLOCK_TIME) + 120)
    errs = []
    try:
        logs = []
        for t in (T_NOTIFIED, T_BUYBACK):
            logs += evm.blockscout_logs(SCOUT, DIST, t, a, b)
        return [(int(l['timeStamp'], 16), l) for l in logs], 'Blockscout explorer.inkonchain.com', errs
    except Exception as e:  # noqa: BLE001
        errs.append(f'blockscout {d}: {str(e)[:140]}')
    logs, done = rpc.logs({'address': DIST, 'topics': [[T_NOTIFIED, T_BUYBACK]]}, a, b, chunk=20000, deadline=deadline)
    if done < b:
        raise RuntimeError(f'{d}: ran out of time at block {done} of {b}')
    ts = lambda l: int(l['blockTimestamp'], 16) if l.get('blockTimestamp') else evm.ts_of(int(l['blockNumber'], 16), head, head_ts, BLOCK_TIME)
    return [(ts(l), l) for l in logs], 'Ink RPC ' + rpc.urls[0].split('/')[2], errs


def measure(rpc, dev, prices, now, cache, budget=400):
    """Finished days never change, so each is read once and kept in the cache; a run only reads days it has not seen."""
    today = now.date()
    start, end = today - dt.timedelta(days=7), today - dt.timedelta(days=1)
    res = {'window': {'start': start.isoformat(), 'end': end.isoformat()}, 'errors': [], 'modelProtocolPct': MODEL_PROTOCOL_PCT}
    deadline = time.time() + budget
    days, dec = cache.setdefault('days', {}), cache.setdefault('decimals', {ZERO: 18})
    want = [start + dt.timedelta(days=i) for i in range(7)]
    hist = [today - dt.timedelta(days=i) for i in range(1, 31)]               # newest first: the most useful day lands first
    missing = [d for d in hist if d.isoformat() not in days]
    if missing:
        try:
            head, head_ts = rpc.head()
            probe = head - 500000
            drift = abs(rpc.block_ts(probe) - evm.ts_of(probe, head, head_ts, BLOCK_TIME))
            if drift > 300:
                raise RuntimeError(f'Ink block time drifted {drift}s; not trusting block ranges')
        except Exception as e:  # noqa: BLE001
            res['errors'].append(f'head: {str(e)[:160]}')
            missing = []
    for d in missing:
        if time.time() > deadline:
            res['errors'].append(f'out of time before {d}; the next run continues')
            break
        try:
            rows, source, errs = day_logs(rpc, d, head, head_ts, deadline)
            res['errors'] += errs
        except Exception as e:  # noqa: BLE001
            res['errors'].append(str(e)[:200])
            break
        t0 = int(dt.datetime.combine(d, dt.time(), UTC).timestamp())
        agg = {'protocolUsd': 0.0, 'buybackUsd': 0.0, 'events': 0, 'source': source, 'cur': {}}
        for t, l in rows:
            if not (t0 <= t < t0 + 86400):
                continue
            c = evm.addr_of(l['topics'][1])
            if c not in dec:
                try:
                    dec[c] = int(rpc.call('eth_call', [{'to': c, 'data': '0x313ce567'}, 'latest']), 16)
                except Exception:  # noqa: BLE001
                    dec[c] = 18
            units = evm.u256(l['data'], 0) / 10 ** dec[c]
            kind = 'protocol' if l['topics'][0] == T_NOTIFIED else 'buyback'
            meta = prices.get(c) or prices.get(WETH if c == ZERO else c) or {}
            p = px(meta.get('closes') or {}, d.isoformat())
            row = agg['cur'].setdefault(c, {'symbol': 'ETH' if c == ZERO else (meta.get('symbol') or c[:8]), 'protocolUsd': 0.0, 'buybackUsd': 0.0, 'unpricedUnits': 0.0})
            agg['events'] += 1
            if p is None:
                row['unpricedUnits'] += units
            else:
                row[kind + 'Usd'] += units * p
                agg[kind + 'Usd'] += units * p
        days[d.isoformat()] = agg
    for k in [k for k in days if k < (today - dt.timedelta(days=40)).isoformat()]:
        del days[k]
    vol = {r['d']: r['volumeUsd'] for r in dev.get('daily') or []}
    by_day, cur = [], {}
    for d in want:
        k = d.isoformat()
        x = days.get(k)
        v = vol.get(k) or 0
        by_day.append({'d': k, 'measured': bool(x), 'protocolUsd': round(x['protocolUsd'], 2) if x else None, 'buybackUsd': round(x['buybackUsd'], 2) if x else None,
                       'events': x['events'] if x else None, 'volumeUsd': round(v, 2),
                       'protocolPct': round(x['protocolUsd'] / v * 100, 4) if x and v else None})
        for c, r in (x or {}).get('cur', {}).items():
            t = cur.setdefault(c, {'symbol': r['symbol'], 'protocolUsd': 0.0, 'buybackUsd': 0.0, 'unpricedUnits': 0.0})
            for f in ('protocolUsd', 'buybackUsd', 'unpricedUnits'):
                t[f] += r[f]
    got = [r for r in by_day if r['measured']]
    tv, tp, tb = sum(r['volumeUsd'] for r in got), sum(r['protocolUsd'] for r in got), sum(r['buybackUsd'] for r in got)
    res.update({'byDay': by_day, 'daysMeasured': len(got), 'volumeUsd': round(tv, 2), 'protocolUsd': round(tp, 2), 'buybackUsd': round(tb, 2),
                'events': sum(r['events'] for r in got), 'source': ', '.join(sorted({days[r['d']]['source'] for r in got})) or None,
                'protocolPct': round(tp / tv * 100, 4) if tv and got else None, 'modelProtocolUsd': round(tv * MODEL_PROTOCOL_PCT / 100, 2),
                'byCurrency': sorted(({'currency': k, **{a: (round(b, 6) if isinstance(b, float) else b) for a, b in v.items()}} for k, v in cur.items()),
                                     key=lambda r: -(r['protocolUsd'] + r['buybackUsd']))[:15]})
    return res


def apply_revenue(dev, days, res):
    """Revenue = what the contracts booked to the protocol. Days not read yet (and today) use the measured
    7-day rate x that day's volume and are flagged as estimates. The documented 0.4% figure is kept as modelRevenueUsd."""
    rate = (res.get('protocolPct') or 0) / 100
    if not rate or res.get('daysMeasured', 0) < 4:
        dev['revenueBasis'] = 'model'
        return
    today = dt.datetime.now(UTC).date()
    for r in dev.get('daily') or []:
        r.setdefault('modelRevenueUsd', r['revenueUsd'])
        x = days.get(r['d'])
        if x and r['d'] < today.isoformat():
            r['revenueUsd'] = round(x['protocolUsd'], 2)
        else:
            r['revenueUsd'], r['estimate'] = round(r['volumeUsd'] * rate, 2), True
    by = {r['d']: r for r in dev['daily']}
    for n in (7, 14, 30):
        w = dev.get(f'w{n}')
        if w:
            rows = [r for d, r in by.items() if w['start'] <= d <= w['end']]
            w['modelRevenueUsd'], w['revenueUsd'] = w['revenueUsd'], round(sum(r['revenueUsd'] for r in rows), 2)
            w['estimatedDays'] = sum(1 for r in rows if r.get('estimate'))
    if dev.get('today') and dev['today']['d'] in by:
        dev['today']['revenueUsd'], dev['today']['estimate'] = by[dev['today']['d']]['revenueUsd'], True
    mc = (dev.get('mcap') or {}).get('usd')
    if mc:
        for k, w, f in (('multiple7', 'w7', 52), ('multiple14', 'w14', 365 / 14)):
            if dev.get(w, {}).get('revenueUsd'):
                dev.setdefault('model' + k[0].upper() + k[1:], dev.get(k))
                dev[k] = round(mc / (dev[w]['revenueUsd'] * f), 3)
    dev['revenueBasis'] = 'onchain'


def apply_reported(dev, get=None):
    """Revenue = what HOOKIT itself reports (the data behind hookit.fun/stats): its 0.4% fee share plus hook revenue
    (auto-burns and LP deepening). The on-chain distributor reading above only sees fees paid in the quote currency
    (fees taken in $HKT are burned directly), so it is kept as a partial cross-check, not as the revenue figure."""
    try:
        j = (get or collect.get)('https://www.hookit.fun/api/protocol-stats')
        rows = j['daily']
        today = dt.datetime.now(UTC).date()
        if rows[-1]['label'] != f'{today.day} {today:%b}':
            raise RuntimeError(f"last day is {rows[-1]['label']}, expected {today.day} {today:%b}")
        rep = {(today - dt.timedelta(days=i)).isoformat(): float(r['revenueUsd']) for i, r in enumerate(reversed(rows))}
    except Exception as e:  # noqa: BLE001
        dev['revenueBasis'] = 'model'
        dev.setdefault('checks', []).append({'check': 'HOOKIT reported revenue', 'status': 'warn', 'detail': f'hookit.fun/stats data unavailable this run ({str(e)[:120]}); showing the 0.4% model.'})
        return
    for r in dev.get('daily') or []:
        r.setdefault('modelRevenueUsd', r['revenueUsd'])
        if r['d'] in rep:
            r['revenueUsd'] = round(rep[r['d']], 2)
    by = {r['d']: r for r in dev['daily']}
    for n in (7, 14, 30):
        w = dev.get(f'w{n}')
        if w:
            rows7 = [r for d, r in by.items() if w['start'] <= d <= w['end']]
            w.setdefault('modelRevenueUsd', w['revenueUsd'])
            w['revenueUsd'] = round(sum(r['revenueUsd'] for r in rows7), 2)
            w['hookRevenueUsd'] = round(w['revenueUsd'] - w['modelRevenueUsd'], 2)
    t = dev.get('today')
    if t and t['d'] in by:
        t['revenueUsd'] = by[t['d']]['revenueUsd']
    mc = (dev.get('mcap') or {}).get('usd')
    if mc:
        for k, w, f in (('multiple7', 'w7', 52), ('multiple14', 'w14', 365 / 14)):
            if dev.get(w, {}).get('revenueUsd'):
                dev['model' + k[0].upper() + k[1:]] = dev.get(k)
                dev[k] = round(mc / (dev[w]['revenueUsd'] * f), 3)
    dev['revenueBasis'], dev['reported'] = 'reported', {'windows': j.get('windows'), 'updatedAt': j.get('updatedAt')}
    w, r7 = dev.get('w7') or {}, (j.get('windows') or {}).get('7d') or {}
    if r7.get('totalVolumeUsd'):
        dev['checks'].append({'check': 'HOOKIT reported revenue', 'status': 'info',
            'detail': f"HOOKIT's rolling 7 days: ${r7['revenueUsd']:,.0f} revenue = ${r7['feeRevenueUsd']:,.0f} fee share ({r7['feeRevenueUsd'] / r7['totalVolumeUsd'] * 100:.2f}% of ${r7['totalVolumeUsd']:,.0f} volume) "
                      f"+ ${r7['hookRevenueUsd']:,.0f} hook revenue. Buybacks in the same window: ${r7['buybackUsd']:,.0f} ({r7['buybackUsd'] / r7['totalVolumeUsd'] * 100:.2f}% of volume; the docs imply 0.24%)."})
    if w.get('modelRevenueUsd'):
        dev['checks'].append({'check': 'Reported vs 0.4% model', 'status': 'info',
            'detail': f"Finished days {w['start']} to {w['end']}: HOOKIT reports ${w['revenueUsd']:,.0f}; 0.4% of the volume this page computes is ${w['modelRevenueUsd']:,.0f}. The rest is hook revenue, plus any volume this page prices lower than HOOKIT does."})


def main():
    dev = json.load(open(DEV))
    prices = json.load(open(PRICES)) if os.path.exists(PRICES) else {}
    rpc = evm.Rpc(RPCS)
    cache = collect_load(STATE)
    res = measure(rpc, dev, prices, dt.datetime.now(UTC), cache)
    json.dump(cache, open(STATE, 'w'), separators=(',', ':'))
    res['rpcCalls'], res['rpcFails'] = rpc.calls, rpc.fails
    dev['onchain'] = res
    apply_reported(dev)
    dev['checks'] = [c for c in dev.get('checks') or [] if c.get('check') != 'On-chain protocol fees']
    if res.get('protocolPct') is not None:
        gap = res['protocolUsd'] / res['modelProtocolUsd'] - 1 if res['modelProtocolUsd'] else 0
        dev['checks'].append({'check': 'On-chain protocol fees', 'status': 'info',
            'detail': f"Contracts booked ${res['protocolUsd']:,.0f} to the protocol over {res['daysMeasured']} of the last 7 days "
                      f"({res['protocolPct']:.3f}% of volume; the model expects {MODEL_PROTOCOL_PCT:.2f}%, ${res['modelProtocolUsd']:,.0f}). "
                      f"Difference {gap * 100:+.1f}%. This reading only sees fees paid in the quote currency (fees taken in $HKT are burned directly), so it is a floor. Extra routed to buyback: ${res['buybackUsd']:,.0f}. Source: {res['source']}."})
    else:
        dev['checks'].append({'check': 'On-chain protocol fees', 'status': 'warn', 'detail': 'Could not be measured this run: ' + ' | '.join(res['errors'])[:300]})
    json.dump(dev, open(DEV, 'w'), separators=(',', ':'))
    print('onchain:', {k: res.get(k) for k in ('source', 'daysMeasured', 'events', 'volumeUsd', 'protocolUsd', 'buybackUsd', 'protocolPct', 'errors')}, 'calls', rpc.calls)
    for r in res.get('byDay') or []:
        print('  ', r)
    for r in (res.get('byCurrency') or [])[:8]:
        print('  ', r)


if __name__ == '__main__':
    main()
