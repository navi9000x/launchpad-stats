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


def px(closes, d):
    t = dt.date.fromisoformat(d)
    for i in range(8):
        k = (t - dt.timedelta(days=i)).isoformat()
        if k in closes:
            return closes[k]
    return None


def measure(rpc, dev, prices, now, budget=330):
    today = now.date()
    start, end = today - dt.timedelta(days=7), today - dt.timedelta(days=1)
    res = {'window': {'start': start.isoformat(), 'end': end.isoformat()}, 'errors': [], 'modelProtocolPct': MODEL_PROTOCOL_PCT}
    t0 = int(dt.datetime.combine(start, dt.time(), UTC).timestamp())
    t1 = int(dt.datetime.combine(today, dt.time(), UTC).timestamp())
    logs, source = None, None
    try:
        head, head_ts = rpc.head()
        a = evm.block_at(t0, head, head_ts, BLOCK_TIME) - 120
        b = min(head, evm.block_at(t1, head, head_ts, BLOCK_TIME) + 120)
        # anchor check: block time really is constant
        drift = abs(rpc.block_ts(a) - evm.ts_of(a, head, head_ts, BLOCK_TIME))
        if drift > 600:
            raise RuntimeError(f'block time drifted {drift}s; not trusting block ranges')
        logs, done = rpc.logs({'address': DIST, 'topics': [[T_NOTIFIED, T_BUYBACK]]}, a, b, chunk=20000, deadline=time.time() + budget)
        if done < b:
            raise RuntimeError(f'ran out of time at block {done} of {b}')
        ts = lambda l: int(l['blockTimestamp'], 16) if l.get('blockTimestamp') else evm.ts_of(int(l['blockNumber'], 16), head, head_ts, BLOCK_TIME)
        source = 'Ink RPC ' + rpc.urls[0].split('/')[2]
    except Exception as e:  # noqa: BLE001
        res['errors'].append(f'rpc: {str(e)[:200]}')
        logs = None
    if logs is None:
        try:
            first = int(collect.get(f'{SCOUT}?module=block&action=getblocknobytime&timestamp={t0}&closest=before')['result']['blockNumber'])
            last = int(collect.get(f'{SCOUT}?module=block&action=getblocknobytime&timestamp={t1}&closest=after')['result']['blockNumber'])
            logs = []
            for t in (T_NOTIFIED, T_BUYBACK):
                logs += evm.blockscout_logs(SCOUT, DIST, t, first, last, collect.get)
            ts = lambda l: int(l['timeStamp'], 16)
            source = 'Blockscout explorer.inkonchain.com'
        except Exception as e:  # noqa: BLE001
            res['errors'].append(f'blockscout: {str(e)[:200]}')
            return res
    res['source'], res['events'] = source, len(logs)
    dec = {ZERO: 18}
    cur, days = {}, {}
    for l in logs:
        t = ts(l)
        if not (t0 <= t < t1):
            continue
        d = dt.datetime.fromtimestamp(t, UTC).date().isoformat()
        c = evm.addr_of(l['topics'][1])
        if c not in dec:
            try:
                dec[c] = int(rpc.call('eth_call', [{'to': c, 'data': '0x313ce567'}, 'latest']), 16)
            except Exception:  # noqa: BLE001
                dec[c] = (prices.get(c) or {}).get('decimals') or 18
        units = evm.u256(l['data'], 0) / 10 ** dec[c]
        kind = 'protocol' if l['topics'][0] == T_NOTIFIED else 'buyback'
        closes = (prices.get(c) or prices.get(WETH if c == ZERO else c) or {}).get('closes') or {}
        p = px(closes, d)
        row = cur.setdefault(c, {'symbol': (prices.get(c) or {}).get('symbol') or ('ETH' if c == ZERO else c[:8]),
                                 'protocolUnits': 0.0, 'buybackUsd': 0.0, 'protocolUsd': 0.0, 'unpricedUnits': 0.0, 'events': 0})
        row['events'] += 1
        dd = days.setdefault(d, {'protocolUsd': 0.0, 'buybackUsd': 0.0, 'events': 0})
        dd['events'] += 1
        if kind == 'protocol':
            row['protocolUnits'] += units
        if p is None:
            row['unpricedUnits'] += units
        else:
            row[kind + 'Usd'] += units * p
            dd[kind + 'Usd'] += units * p
    vol = {r['d']: r['volumeUsd'] for r in dev.get('daily') or []}
    by_day = []
    for i in range(7):
        d = (start + dt.timedelta(days=i)).isoformat()
        x = days.get(d, {'protocolUsd': 0.0, 'buybackUsd': 0.0, 'events': 0})
        v = vol.get(d) or 0
        by_day.append({'d': d, 'protocolUsd': round(x['protocolUsd'], 2), 'buybackUsd': round(x['buybackUsd'], 2), 'events': x['events'],
                       'volumeUsd': round(v, 2), 'protocolPct': round(x['protocolUsd'] / v * 100, 4) if v else None})
    tv = sum(r['volumeUsd'] for r in by_day)
    tp = sum(r['protocolUsd'] for r in by_day)
    tb = sum(r['buybackUsd'] for r in by_day)
    res.update({'byDay': by_day, 'volumeUsd': round(tv, 2), 'protocolUsd': round(tp, 2), 'buybackUsd': round(tb, 2),
                'protocolPct': round(tp / tv * 100, 4) if tv else None,
                'modelProtocolUsd': round(tv * MODEL_PROTOCOL_PCT / 100, 2),
                'byCurrency': sorted(({'currency': k, **{a: (round(b, 6) if isinstance(b, float) else b) for a, b in v.items()}} for k, v in cur.items()),
                                     key=lambda r: -(r['protocolUsd'] + r['buybackUsd']))[:15]})
    return res


def main():
    dev = json.load(open(DEV))
    prices = json.load(open(PRICES)) if os.path.exists(PRICES) else {}
    rpc = evm.Rpc(RPCS)
    res = measure(rpc, dev, prices, dt.datetime.now(UTC))
    res['rpcCalls'], res['rpcFails'] = rpc.calls, rpc.fails
    dev['onchain'] = res
    dev['checks'] = [c for c in dev.get('checks') or [] if c.get('check') != 'On-chain protocol fees']
    if res.get('protocolPct') is not None:
        gap = res['protocolUsd'] / res['modelProtocolUsd'] - 1 if res['modelProtocolUsd'] else 0
        dev['checks'].append({'check': 'On-chain protocol fees', 'status': 'ok' if abs(gap) <= 0.15 else 'warn',
            'detail': f"Contracts booked ${res['protocolUsd']:,.0f} to the protocol over {res['window']['start']} to {res['window']['end']} "
                      f"({res['protocolPct']:.3f}% of volume; the model expects {MODEL_PROTOCOL_PCT:.2f}%, ${res['modelProtocolUsd']:,.0f}). "
                      f"Difference {gap * 100:+.1f}%. Extra routed to buyback: ${res['buybackUsd']:,.0f}. Source: {res['source']}."})
    else:
        dev['checks'].append({'check': 'On-chain protocol fees', 'status': 'warn', 'detail': 'Could not be measured this run: ' + ' | '.join(res['errors'])[:300]})
    json.dump(dev, open(DEV, 'w'), separators=(',', ':'))
    print('onchain:', {k: res.get(k) for k in ('source', 'events', 'volumeUsd', 'protocolUsd', 'buybackUsd', 'protocolPct', 'errors')}, 'calls', rpc.calls)
    for r in res.get('byDay') or []:
        print('  ', r)
    for r in (res.get('byCurrency') or [])[:8]:
        print('  ', r)


if __name__ == '__main__':
    main()
