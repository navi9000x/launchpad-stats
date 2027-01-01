#!/usr/bin/env python3
"""Dev-only: Quadra (Base) launchpad volume, fees and revenue, computed from the chain.

Quadra publishes no revenue figure and has no stats API, so this reads Base directly:
  1. Launches: events from Quadra's LaunchFactory contracts (v1, v2, v3, holder factory) give each coin and its pool id.
  2. Pool keys: Uniswap v4 PoolManager `Initialize` events give each pool's two currencies.
  3. Trades: PoolManager `Swap` events for those pools. Each one carries the exact fee charged (in millionths),
     so the 50% -> 1%/3% anti-sniper opening fee is counted as it was really charged.
Revenue = Quadra's share of pool fees: 20%, or 15% on coins with a recorded referrer (the creator always gets 80%).
Source for the split: quadracomputer.xyz/llms.txt and /docs.

The scan is incremental: site/data/dev_quadra_cache.json remembers the last block read, so hourly runs only read new blocks.
The first runs backfill history in pieces (each run stops after its time budget and the next one carries on).
Output: site/data/dev_quadra.json. Never touches latest.json. No key is needed.
"""
import json, os, sys, time, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import collect
import evm
import dev_hookit as hk     # cg_history(), STABLE, gt(), day()

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'site', 'data', 'dev_quadra.json')
CACHE = os.path.join(ROOT, 'site', 'data', 'dev_quadra_cache.json')
RPCS = ['https://base-rpc.publicnode.com', 'https://base.gateway.tenderly.co', 'https://mainnet.base.org', 'https://base.drpc.org']
PM = '0x498581ff718922c3f8e6a244956af099b2652b2b'
QUADRA = '0xb200000000000000000000bdb78b7b145fb15d7f'
ZERO = '0x0000000000000000000000000000000000000000'
FACTORIES = {'0x006da367654a487bb277fe25ff54f0fe0f741377': 'v3', '0xef1f427bb57e0ecd7bb8051ce8bc7aab709a0c03': 'v2',
             '0xcdb2ec1c487fbcb6b4af25ccd86aff8120fab8a5': 'v1', '0x9d5ff9895b4436b44ec46630d754d809570b916f': 'holder'}
T_LAUNCHED = evm.topic('Launched(address,address,bytes32,uint256,uint256)')
T_REFERRED = evm.topic('Referred(address,address)')
T_INIT = evm.topic('Initialize(bytes32,address,address,uint24,int24,address,uint160,int24)')
T_SWAP = evm.topic('Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)')
START_DAY = '2026-10-15'            # only used by the slower RPC reader below (kept as a second route)
CHUNK = 45000
ID_BATCH = 150
SHARE, SHARE_REFERRED = 0.20, 0.15
UTC = dt.timezone.utc
V = 4


def load_cache():
    c = hk.load(CACHE, {})
    if c.get('v') != V:
        c = {'v': V, 'scannedTo': None, 'from': None, 'to': None, 'fromTs': None, 'startBlock': None, 'launchTo': {}, 'pending': {}, 'referred': {},
             'pools': {}, 'days': {}, 'poolDays': {}, 'poolHours': {}, 'tokens': {}, 'prices': {}, 'diag': {}}
    return c


def token_meta(rpc, cache, addr):
    if addr == ZERO:
        return {'sym': 'ETH', 'dec': 18}
    t = cache['tokens'].get(addr)
    if t:
        return t
    if addr in KNOWN_DEC:
        t = cache['tokens'][addr] = {'sym': KNOWN_DEC[addr][0], 'dec': KNOWN_DEC[addr][1]}
        return t
    dec, sym = 18, addr[:8]
    try:
        if SCOUT_KEY:
            raise RuntimeError('keyed route: use the node')
        o = evm.http_json(f'https://base.blockscout.com/api/v2/tokens/{addr}', tries=2)
        t = cache['tokens'][addr] = {'sym': o.get('symbol') or sym, 'dec': int(o['decimals'])}
        return t
    except Exception:  # noqa: BLE001
        pass
    try:
        dec = int(rpc.call('eth_call', [{'to': addr, 'data': '0x313ce567'}, 'latest']), 16)
    except Exception:  # noqa: BLE001
        pass
    try:
        raw = rpc.call('eth_call', [{'to': addr, 'data': '0x95d89b41'}, 'latest'])
        n = evm.u256(raw, 1)
        sym = bytes.fromhex(raw[2 + 128:2 + 128 + 2 * n]).decode('utf-8', 'replace') or sym
    except Exception:  # noqa: BLE001
        pass
    t = cache['tokens'][addr] = {'sym': sym, 'dec': dec}
    return t


SCOUT_KEY = os.environ.get('BLOCKSCOUT_API_KEY', '').strip()      # free key from dev.blockscout.com; read from the environment only, never written
SCOUT = f'https://api.blockscout.com/v2/api?chain_id=8453&apikey={SCOUT_KEY}' if SCOUT_KEY else 'https://base.blockscout.com/api'
SEP = '&' if '?' in SCOUT else '?'
KNOWN_DEC = {'0x833589fcd6edb6e08f4c7c32d4f71b54bda02913': ('USDC', 6), '0xd9aaec86b65d86f6a7b5b1b0c42ffa531710b6ca': ('USDbC', 6)}
SWAP_DAYS = 32                      # trades are read for the last 32 days (enough for 7, 14 and 30-day totals)


def scan_explorer(rpc, cache, now_ts, deadline, save=None):
    """Read Quadra from Base's Blockscout explorer API (keyless, 1,000 events a call, real timestamps):
    all launches ever, then each pool's trades for the last 32 days. Each pool keeps its own cursor, so hourly runs
    only ask for what is new. Returns True when every pool was read up to this run's head block."""
    get = evm.http_json
    head = int(get(f'{SCOUT}{SEP}module=block&action=eth_block_number')['result'], 16)
    if not cache.get('startBlock'):
        cache['startBlock'] = int(get(f'{SCOUT}{SEP}module=block&action=getblocknobytime&timestamp={now_ts - SWAP_DAYS * 86400}&closest=before')['result']['blockNumber'])
        cache['from'], cache['fromTs'] = cache['startBlock'], now_ts - SWAP_DAYS * 86400
    start, pending, cur = cache['startBlock'], cache['pending'], cache.setdefault('cur', {})
    t0 = time.time()
    for fac in FACTORIES:
        a = cache['launchTo'].get(fac, -1) + 1
        note_launch_logs(cache, evm.blockscout_logs(SCOUT, fac, None, a, head, deadline=deadline), pending)
        cache['launchTo'][fac] = head
    for pid in sorted(pending, key=lambda i: pending[i]['b']):
        p = pending[pid]
        for l in evm.blockscout_logs(SCOUT, PM, T_INIT, p['b'], p['b'], extra=f'&topic1={pid}&topic0_1_opr=and', deadline=deadline):
            c0, c1 = evm.addr_of(l['topics'][2]), evm.addr_of(l['topics'][3])
            if p['t'] in (c0, c1):
                p['q'], p['s'] = (c1, 0) if p['t'] == c0 else (c0, 1)
        del pending[pid]
        if 'q' in p:
            token_meta(rpc, cache, p['q'])
            cache['pools'][pid] = p
        else:
            cache['diag']['launchesWithoutPoolKey'] = cache['diag'].get('launchesWithoutPoolKey', 0) + 1
        time.sleep(0.25)
    for p in cache['pools'].values():
        if p['t'] in cache['referred']:
            p['r'] = 1
    if save:
        save()
    print(f'  launches: {len(cache["pools"])} pools, {time.time() - t0:.0f}s', flush=True)
    cutoff_hour = int(now_ts // 3600) - 30
    todo = sorted(cache['pools'], key=lambda i: cur.get(i, 0))                 # stalest first
    done = 0
    for pid in todo:
        if time.time() > deadline:
            break
        p = cache['pools'][pid]
        a = max(start, p['b'], cur.get(pid, 0) + 1)
        logs = evm.blockscout_logs(SCOUT, PM, T_SWAP, a, head, extra=f'&topic1={pid}&topic0_1_opr=and', deadline=deadline)
        days, pd, ph = {}, {}, {}
        for l in logs:
            add_swap(cache, rpc, p, pid, l, int(l['timeStamp'], 16), days, pd, ph, cutoff_hour)
        commit(cache, days, pd, ph)
        cur[pid] = head
        done += 1
        if save and (logs or done % 25 == 0):
            save()
        time.sleep(0.25)
    print(f'  trades: {done} of {len(todo)} pools read to block {head:,}, {time.time() - t0:.0f}s', flush=True)
    keep_from = (dt.datetime.fromtimestamp(now_ts, UTC).date() - dt.timedelta(days=9)).isoformat()
    cache['poolDays'] = {d: m for d, m in cache['poolDays'].items() if d >= keep_from}
    cache['poolHours'] = {h: m for h, m in cache['poolHours'].items() if int(h) >= cutoff_hour}
    cache['to'] = cache['scannedTo'] = min([cur.get(i, 0) for i in cache['pools']] or [head])
    return done == len(todo)


def add_swap(cache, rpc, p, pid, l, ts, days, pd, ph, cutoff_hour):
    """Add one Swap event to the running totals."""
    d = hk.day(ts)
    qa = evm.i256(l['data'], 1 if p['s'] == 0 else 0)          # quote-side amount; negative = trader paid it in (a buy)
    fee = min(evm.u256(l['data'], 5), 999999) / 1e6
    units = abs(qa) / 10 ** token_meta(rpc, cache, p['q'])['dec']
    fee_units = units * fee if qa < 0 else units * fee / (1 - fee)
    a = days.setdefault(d, {}).setdefault(p['q'], [0.0, 0.0, 0.0, 0])
    a[0] += units
    a[1] += fee_units
    a[2] += fee_units * (SHARE_REFERRED if p.get('r') else SHARE)
    a[3] += 1
    m = pd.setdefault(d, {})
    m[pid] = m.get(pid, 0.0) + units
    h = int(ts // 3600)
    if h >= cutoff_hour:
        m = ph.setdefault(str(h), {})
        m[pid] = m.get(pid, 0.0) + units


def note_launch_logs(cache, flogs, new):
    """Sort one batch of factory logs into launches (pool id -> coin), referrals and everything else."""
    diag = cache['diag']
    for l in flogs:
        tp, ver = l['topics'], FACTORIES.get(l['address'].lower(), '?')
        if tp[0] == T_REFERRED and len(tp) >= 3:
            cache['referred'][evm.addr_of(tp[1])] = 1
        elif len(tp) == 4 and (tp[0] == T_LAUNCHED or (ver != 'v3' and int(tp[3], 16) and evm.addr_of(tp[1]).startswith('0xb2'))):
            new[tp[3].lower()] = {'t': evm.addr_of(tp[1]), 'f': ver, 'b': int(l['blockNumber'], 16)}
        else:
            k = ver + ':' + tp[0][:10]
            other = diag.setdefault('otherFactoryEvents', {})
            other[k] = other.get(k, 0) + 1


def find_launches(rpc, cache, start_block, safe, save):
    """Phase A: every coin Quadra's factories launched, then each pool's two currencies. Resumable per factory."""
    pending, done_to = cache['pending'], cache['launchTo']
    for fac in FACTORIES:
        a = done_to.get(fac, start_block - 1) + 1
        if a > safe:
            continue
        def on_chunk(x, y, got, fac=fac):
            note_launch_logs(cache, got, pending)
            done_to[fac] = y
            if save:
                save()
        rpc.logs({'address': fac}, a, safe, chunk=2_000_000, min_chunk=1000, on_chunk=on_chunk)
    # pool keys: the Initialize event is in the same block as the launch
    ids = sorted(pending, key=lambda i: pending[i]['b'])
    for i in range(0, len(ids), 100):
        batch = ids[i:i + 100]
        lo, hi = pending[batch[0]]['b'], pending[batch[-1]]['b']
        ilogs, _ = rpc.logs({'address': PM, 'topics': [T_INIT, batch]}, lo, hi, chunk=500_000, min_chunk=1000)
        for l in ilogs:
            p = pending.get(l['topics'][1].lower())
            if not p:
                continue
            c0, c1 = evm.addr_of(l['topics'][2]), evm.addr_of(l['topics'][3])
            if p['t'] in (c0, c1):
                p['q'], p['s'] = (c1, 0) if p['t'] == c0 else (c0, 1)      # s = which side the launched coin is on
        for pid in batch:
            p = pending.pop(pid)
            if 'q' in p:
                token_meta(rpc, cache, p['q'])
                cache['pools'][pid] = p
            else:
                cache['diag']['launchesWithoutPoolKey'] = cache['diag'].get('launchesWithoutPoolKey', 0) + 1
        if save:
            save()
    for p in cache['pools'].values():
        if p['t'] in cache['referred']:
            p['r'] = 1


def read_swaps(rpc, cache, x, y, cutoff_hour):
    """Phase B, one block range: every trade in every known pool. Returns the totals without touching the cache."""
    pools = cache['pools']
    ids = [pid for pid, p in pools.items() if p['b'] <= y]
    tx, ty = rpc.block_ts(x), rpc.block_ts(y)
    days, pd, ph = {}, {}, {}
    for i in range(0, len(ids), ID_BATCH):
        slogs, _ = rpc.logs({'address': PM, 'topics': [T_SWAP, ids[i:i + ID_BATCH]]}, x, y, chunk=CHUNK)
        for l in slogs:
            pid = l['topics'][1].lower()
            p = pools[pid]
            ts = int(l['blockTimestamp'], 16) if l.get('blockTimestamp') else int(tx + (ty - tx) * (int(l['blockNumber'], 16) - x) / max(1, y - x))
            add_swap(cache, rpc, p, pid, l, ts, days, pd, ph, cutoff_hour)
    return days, pd, ph, tx


def commit(cache, days, pd, ph):
    for d, qs in days.items():
        for q, a in qs.items():
            b = cache['days'].setdefault(d, {}).setdefault(q, [0.0, 0.0, 0.0, 0])
            for i in range(4):
                b[i] += a[i]
    for src, dst in ((pd, cache['poolDays']), (ph, cache['poolHours'])):
        for k, m in src.items():
            t = dst.setdefault(k, {})
            for pid, u in m.items():
                t[pid] = t.get(pid, 0.0) + u


def scan(rpc, cache, head, head_ts, deadline, save=None):
    """Launches first (all history, few events), then trades: new blocks first, then older history a chunk at a time,
    newest first, so the last 7 days are complete long before the full history is.
    A chunk is added to the cache only when all of its reads succeeded."""
    start_ts = int(dt.datetime.combine(dt.date.fromisoformat(START_DAY), dt.time(), UTC).timestamp())
    if not cache.get('startBlock'):
        cache['startBlock'] = rpc.block_at_ts(start_ts, head)
    start_block, safe = cache['startBlock'], head - 5
    cutoff_hour = int(head_ts // 3600) - 30
    t0 = time.time()
    try:
        find_launches(rpc, cache, start_block, safe, save)
        print(f'  launches read to block {safe:,}: {len(cache["pools"])} pools, {rpc.calls} calls, {time.time() - t0:.0f}s', flush=True)
        if cache['to'] is None:                       # first run: anchor at the head and work backwards
            cache['from'], cache['to'], cache['fromTs'] = safe + 1, safe, head_ts
        while time.time() < deadline and (cache['to'] < safe or cache['from'] > start_block):
            if cache['to'] < safe:
                x, y, fwd = cache['to'] + 1, min(safe, cache['to'] + CHUNK), True
            else:
                x, y, fwd = max(start_block, cache['from'] - CHUNK), cache['from'] - 1, False
            days, pd, ph, tx = read_swaps(rpc, cache, x, y, cutoff_hour)
            commit(cache, days, pd, ph)
            if fwd:
                cache['to'] = y
            else:
                cache['from'], cache['fromTs'] = x, tx
            if save:
                save()
            print(f'  trades {"new" if fwd else "older"} {x:,}-{y:,}: covered from {hk.day(cache["fromTs"])}, {rpc.calls} calls, {time.time() - t0:.0f}s', flush=True)
    except evm.RpcBudget:
        pass                                          # out of time mid-read: nothing partial was kept
    keep_from = (dt.datetime.fromtimestamp(head_ts, UTC).date() - dt.timedelta(days=9)).isoformat()
    cache['poolDays'] = {d: m for d, m in cache['poolDays'].items() if d >= keep_from}
    cache['poolHours'] = {h: m for h, m in cache['poolHours'].items() if int(h) >= cutoff_hour}
    cache['scannedTo'] = cache['to']


def price_history(addr, cache, today, sym):
    """Daily USD closes for a quote asset on Base: (closes, source, estimate, note). Cached per asset per day."""
    c = cache['prices'].get(addr) or {}
    if c.get('fetched') == today and c.get('closes'):
        return c['closes'], c.get('source'), bool(c.get('estimate')), None
    tried = []
    def keep(closes, src, est=False):
        cache['prices'][addr] = {'fetched': today, 'source': src, 'closes': closes, 'estimate': est}
        return closes, src, est, None
    if addr == ZERO or sym.upper() in ('ETH', 'WETH'):
        try:
            return keep(hk.cg_history('ethereum'), 'CoinGecko ethereum')
        except Exception as e:  # noqa: BLE001
            tried.append(f'coingecko: {e}')
    elif sym.upper() in hk.STABLE or sym.upper() == 'USDBC':
        return keep({(dt.date.fromisoformat(today) - dt.timedelta(days=i)).isoformat(): 1.0 for i in range(130)}, f'stablecoin ({sym}) at $1')
    else:
        try:
            o = collect.cg(f'/coins/base/contract/{addr}/market_chart?vs_currency=usd&days=120&interval=daily')
            closes = {hk.day(t / 1000): float(p) for t, p in o.get('prices') or []}
            if closes:
                return keep(closes, 'CoinGecko (by contract)')
            tried.append('coingecko: empty')
        except Exception as e:  # noqa: BLE001
            tried.append(f'coingecko: {str(e)[:80]}')
        try:
            pl = hk.gt(f'/networks/base/tokens/{addr}/pools?page=1').get('data') or []
            best = max(pl, key=lambda p: float(p['attributes'].get('reserve_in_usd') or 0))['attributes']['address']
            rows = hk.gt(f'/networks/base/pools/{best}/ohlcv/day?limit=120&currency=usd&token={addr}')['data']['attributes']['ohlcv_list']
            closes = {hk.day(r[0]): float(r[4]) for r in rows if r and r[4]}
            if closes:
                return keep(closes, f'GeckoTerminal pool {best[:10]}')
            tried.append('geckoterminal: empty')
        except Exception as e:  # noqa: BLE001
            tried.append(f'geckoterminal: {str(e)[:80]}')
        try:
            pairs = collect.get(f'https://api.dexscreener.com/tokens/v1/base/{addr}') or []
            own = [p for p in pairs if (p.get('baseToken') or {}).get('address', '').lower() == addr and p.get('priceUsd')]
            if own:
                px = float(max(own, key=lambda p: (p.get('liquidity') or {}).get('usd') or 0)['priceUsd'])
                return keep({(dt.date.fromisoformat(today) - dt.timedelta(days=i)).isoformat(): px for i in range(8)},
                            'DexScreener spot price, last 7 days only', True)
            tried.append('dexscreener: no pair')
        except Exception as e:  # noqa: BLE001
            tried.append(f'dexscreener: {str(e)[:80]}')
    if c.get('closes'):
        return c['closes'], c.get('source'), bool(c.get('estimate')), 'using cached prices (' + '; '.join(tried) + ')'
    return {}, None, False, '; '.join(tried) or 'no source'


def px_on(closes, d):
    t = dt.date.fromisoformat(d)
    for i in range(8):
        k = (t - dt.timedelta(days=i)).isoformat()
        if k in closes:
            return closes[k]
    return None


def window(daily, today, n):
    a, b = (today - dt.timedelta(days=n)).isoformat(), (today - dt.timedelta(days=1)).isoformat()
    rows = [r for r in daily if a <= r['d'] <= b]
    return {'start': a, 'end': b, 'volumeUsd': round(sum(r['volumeUsd'] for r in rows), 2), 'feesUsd': round(sum(r['feesUsd'] for r in rows), 2),
            'revenueUsd': round(sum(r['revenueUsd'] for r in rows), 2)}


def build(cache, complete, head_ts, errors, notes):
    now = dt.datetime.fromtimestamp(head_ts, UTC)
    today = now.date()
    tk = lambda a: {'sym': 'ETH', 'dec': 18} if a == ZERO else cache['tokens'].get(a, {'sym': a[:8], 'dec': 18})
    quotes = sorted({q for m in cache['days'].values() for q in m}, key=lambda q: -sum(m[q][3] for m in cache['days'].values() if q in m))
    closes, sources = {}, {}
    for q in quotes[:60]:
        c, src, est, note = price_history(q, cache, today.isoformat(), tk(q)['sym'])
        closes[q] = c
        sources[q] = {'symbol': tk(q)['sym'], 'source': src, 'estimate': est}
        if note:
            notes.append(f'price {tk(q)["sym"]}: {note}')
    # a day counts only when the scan covers all of it
    first_ts = cache.get('fromTs')
    full = cache.get('from') is not None and cache.get('startBlock') is not None and cache['from'] <= cache['startBlock']
    covered = None if first_ts is None else (dt.datetime.fromtimestamp(first_ts, UTC).date() + dt.timedelta(days=1)).isoformat()
    daily = []
    for d in sorted(cache['days']):
        if covered is None or d < covered:
            continue
        vol = fees = rev = 0.0
        trades, unpriced, est = 0, [], False
        for q, (u, fu, pu, n) in cache['days'][d].items():
            trades += n
            p = px_on(closes.get(q) or {}, d)
            if p is None:
                unpriced.append(tk(q)['sym'])
                continue
            est = est or sources.get(q, {}).get('estimate', False)
            vol += u * p
            fees += fu * p
            rev += pu * p
        daily.append({'d': d, 'trades': trades, 'volumeUsd': round(vol, 2), 'feesUsd': round(fees, 2), 'revenueUsd': round(rev, 2),
                      'unpriced': sorted(set(unpriced)), 'estimate': est})
    out = {'generatedAt': dt.datetime.now(UTC).isoformat(), 'pad': 'quadra', 'name': 'Quadra', 'chain': 'Base', 'errors': errors, 'notes': notes,
           'scanComplete': bool(complete) and full, 'scannedTo': cache['scannedTo'], 'quoteSources': sources, 'daily': daily,
           'tradesIndexed': sum(r['trades'] for r in daily), 'tokensIndexed': len(cache['pools']),
           'launchesByFactory': {v: sum(1 for p in cache['pools'].values() if p['f'] == v) for v in sorted(set(FACTORIES.values()))},
           'referredCoins': sum(1 for p in cache['pools'].values() if p.get('r')), 'diag': cache['diag'],
           'revenueRule': 'Quadra keeps 20% of each pool\'s trading fee (15% when the coin has an approved referrer). Fee per trade is read from the Swap event.'}
    checks = out['checks'] = []
    out['coveredFrom'] = covered
    live = bool(complete) and covered is not None                    # new blocks were read to the head this run
    for n in (7, 14, 30):
        if live and covered <= (today - dt.timedelta(days=n)).isoformat():
            out[f'w{n}'] = window(daily, today, n)
    complete = live and 'w7' in out
    if complete:
        t = next((r for r in daily if r['d'] == today.isoformat()), None)
        out['today'] = {'d': today.isoformat(), 'volumeUsd': t['volumeUsd'], 'revenueUsd': t['revenueUsd']} if t else None
        w = out['w7']
        out['keepsPct7'] = round(w['revenueUsd'] / w['feesUsd'] * 100, 2) if w['feesUsd'] else None
        out['feePctOfVolume7'] = round(w['feesUsd'] / w['volumeUsd'] * 100, 3) if w['volumeUsd'] else None
        checks.append({'check': 'Chain scan', 'status': 'ok' if full else 'info', 'detail': f"Read through block {cache['scannedTo']:,}: {len(cache['pools'])} pools, {out['tradesIndexed']:,} trades, every day from {covered} on." + ('' if full else ' Older history is still loading.')})
    else:
        checks.append({'check': 'Chain scan', 'status': 'warn', 'detail': f"Still loading from the chain ({len(cache['pools'])} pools found; trades covered from {covered or 'nothing yet'}). Totals appear once the last 7 days are fully read; each hourly run reads more."})
    recent = {d for d in cache['days'] if d >= (today - dt.timedelta(days=7)).isoformat()}
    bad = sorted({s for r in daily if r['d'] in recent for s in r['unpriced']})
    checks.append({'check': 'Unpriced quote assets', 'status': 'warn' if bad else 'ok',
                   'detail': ('No price in the last 7 days for: ' + ', '.join(bad)) if bad else 'Every quote asset traded in the last 7 days has a price.'})
    # market cap: CoinGecko, cross-checked with DexScreener
    mc = dx = None
    try:
        o = collect.cg(f'/coins/base/contract/{QUADRA}')
        md = o.get('market_data') or {}
        mc = {'usd': (md.get('market_cap') or {}).get('usd') or (md.get('fully_diluted_valuation') or {}).get('usd'),
              'price': (md.get('current_price') or {}).get('usd'), 'source': 'CoinGecko', 'id': o.get('id')}
    except Exception as e:  # noqa: BLE001
        notes.append(f'coingecko market cap: {str(e)[:100]}')
    try:
        pairs = [p for p in collect.get(f'https://api.dexscreener.com/tokens/v1/base/{QUADRA}') or [] if (p.get('baseToken') or {}).get('address', '').lower() == QUADRA]
        best = max(pairs, key=lambda p: (p.get('liquidity') or {}).get('usd') or 0)
        dx = {'price': float(best['priceUsd']), 'mcap': best.get('marketCap'), 'fdv': best.get('fdv')}
    except Exception as e:  # noqa: BLE001
        notes.append(f'dexscreener market cap: {str(e)[:100]}')
    if not (mc and mc.get('usd')) and dx and dx.get('mcap'):
        mc = {'usd': dx['mcap'], 'price': dx['price'], 'source': 'DexScreener'}
    out['mcap'], out['dexscreener'] = mc, dx
    if mc and mc.get('usd') and dx and dx.get('mcap'):
        gap = abs(mc['usd'] - dx['mcap']) / dx['mcap']
        checks.append({'check': 'Market cap', 'status': 'ok' if gap < 0.1 else 'warn', 'detail': f"{mc['source']} ${mc['usd']:,.0f} vs DexScreener ${dx['mcap']:,.0f} ({gap * 100:.1f}% apart)."})
    elif not (mc and mc.get('usd')):
        checks.append({'check': 'Market cap', 'status': 'warn', 'detail': 'No market cap source answered.'})
    if complete and mc and mc.get('usd'):
        out['multiple7'] = round(mc['usd'] / (out['w7']['revenueUsd'] * 52), 3) if out['w7']['revenueUsd'] else None
        out['multiple14'] = round(mc['usd'] / (out['w14']['revenueUsd'] * 365 / 14), 3) if out.get('w14', {}).get('revenueUsd') else None
    # top coins: last 24 hours from the scan, against DexScreener's own 24h figure for the same pool
    if complete:
        hnow = int(head_ts // 3600)
        vol24 = {}
        for h, m in cache['poolHours'].items():
            if int(h) > hnow - 24:
                for pid, u in m.items():
                    p = cache['pools'][pid]
                    px = px_on(closes.get(p['q']) or {}, today.isoformat())
                    if px:
                        vol24[pid] = vol24.get(pid, 0.0) + u * px
        top = sorted(vol24.items(), key=lambda kv: -kv[1])[:12]
        dex = {}
        try:
            addrs = sorted({cache['pools'][pid]['t'] for pid, _ in top})
            for i in range(0, len(addrs), 30):
                for p in collect.get('https://api.dexscreener.com/tokens/v1/base/' + ','.join(addrs[i:i + 30])) or []:
                    dex[(p.get('pairAddress') or '').lower()] = p
        except Exception as e:  # noqa: BLE001
            notes.append(f'dexscreener top coins: {str(e)[:100]}')
        rows = []
        for pid, v in top:
            p, x = cache['pools'][pid], dex.get(pid)
            rows.append({'address': p['t'], 'pool': pid, 'symbol': ((x or {}).get('baseToken') or {}).get('symbol') or p['t'][:8], 'quote': tk(p['q'])['sym'],
                         'volume24hUsd': round(v, 2), 'dexscreener24hUsd': ((x or {}).get('volume') or {}).get('h24') if x else None})
        out['topCoins'] = rows
        both = [r for r in rows if r['dexscreener24hUsd']]
        if both:
            a, b = sum(r['volume24hUsd'] for r in both), sum(r['dexscreener24hUsd'] for r in both)
            gap = abs(a - b) / b if b else 0
            checks.append({'check': 'Coin volumes vs DexScreener', 'status': 'ok' if gap < 0.15 else 'warn',
                           'detail': f'Top {len(both)} coins, last ~24h: chain scan ${a:,.0f} vs DexScreener ${b:,.0f} ({gap * 100:.1f}% apart). The scan counts whole hours, so a few percent is normal.'})
    other = cache['diag'].get('otherFactoryEvents') or {}
    if cache['diag'].get('launchesWithoutPoolKey'):
        checks.append({'check': 'Launches without a pool', 'status': 'warn', 'detail': f"{cache['diag']['launchesWithoutPoolKey']} factory events could not be matched to a pool and are not counted."})
    checks.append({'check': 'Fee split', 'status': 'info', 'detail': f"{out['referredCoins']} of {len(cache['pools'])} coins have a referrer (Quadra keeps 15% there, 20% elsewhere). "
                   f"Older v1/v2 and holder-factory coins are assumed to use the same 20%. Other factory events seen: {len(other)} kinds."})
    return out


def write(path, obj):
    tmp = path + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(obj, f, separators=(',', ':'))
    os.replace(tmp, path)


SITE = 'https://quadracomputer.xyz/api/launchpad'


def mcap_block(out, notes):
    mc = dx = None
    try:
        o = collect.cg(f'/coins/base/contract/{QUADRA}')
        md = o.get('market_data') or {}
        mc = {'usd': (md.get('market_cap') or {}).get('usd') or (md.get('fully_diluted_valuation') or {}).get('usd'),
              'price': (md.get('current_price') or {}).get('usd'), 'source': 'CoinGecko'}
    except Exception as e:  # noqa: BLE001
        notes.append(f'coingecko market cap: {str(e)[:100]}')
    try:
        pairs = [p for p in collect.get(f'https://api.dexscreener.com/tokens/v1/base/{QUADRA}') or [] if (p.get('baseToken') or {}).get('address', '').lower() == QUADRA]
        best = max(pairs, key=lambda p: (p.get('liquidity') or {}).get('usd') or 0)
        dx = {'price': float(best['priceUsd']), 'mcap': best.get('marketCap'), 'fdv': best.get('fdv')}
    except Exception as e:  # noqa: BLE001
        notes.append(f'dexscreener market cap: {str(e)[:100]}')
    if not (mc and mc.get('usd')) and dx and dx.get('mcap'):
        mc = {'usd': dx['mcap'], 'price': dx['price'], 'source': 'DexScreener'}
    out['mcap'], out['dexscreener'] = mc, dx
    if mc and mc.get('usd') and dx and dx.get('mcap'):
        gap = abs(mc['usd'] - dx['mcap']) / dx['mcap']
        out['checks'].append({'check': 'Market cap', 'status': 'ok' if gap < 0.1 else 'warn', 'detail': f"{mc['source']} ${mc['usd']:,.0f} vs DexScreener ${dx['mcap']:,.0f} ({gap * 100:.1f}% apart)."})
    else:
        out['checks'].append({'check': 'Market cap', 'status': 'warn', 'detail': 'Only one market cap source answered.' if mc and mc.get('usd') else 'No market cap source answered.'})


DAYS = os.path.join(ROOT, 'site', 'data', 'dev_quadra_days.json')


def load_days():
    try:
        with open(DAYS) as f:
            return json.load(f).get('days') or {}
    except Exception:  # noqa: BLE001
        return {}


def save_days(hist, new):
    out = dict(hist)
    for d, r in new.items():
        out[d] = {k: (round(v, 2) if isinstance(v, float) else v) for k, v in r.items()}
    with open(DAYS, 'w') as f:
        json.dump({'note': 'Quadra revenue per UTC day, kept here because the revenue API widens its bars as its history grows', 'days': dict(sorted(out.items()))}, f, separators=(',', ':'))


def build_from_site(now):
    """Quadra's own revenue API (the data behind quadracomputer.xyz/revenue): per-pool daily bars, already in USD
    at each hour's price. Quadra's share of a fee: 100% on $QUADRA's own pool (40% is burned, 60% kept),
    20% on any other coin, 15% on a coin a referrer brought."""
    h = {'x-quadra': '1', 'Accept': 'application/json'}
    j = collect.get(SITE + '/pools?range=all', headers=h)
    c = collect.get(SITE + '/coins', headers=h)
    d24 = collect.get(SITE + '/pools?range=24h', headers=h)
    d7 = collect.get(SITE + '/pools?range=7d', headers=h)
    if not j.get('pools'):
        raise RuntimeError(f"quadra api: {j.get('error') or 'no pools'}")
    coins = {x['token'].lower(): x for x in c.get('coins') or []}
    today, errors, notes = now.date(), [], []
    def blank(d):
        return {'d': d, 'trades': 0, 'volumeUsd': 0.0, 'feesUsd': 0.0, 'revenueUsd': 0.0, 'ownTokenUsd': 0.0, 'unpriced': [], 'estimate': False}

    def by_bar(src):
        """{bar start time: totals} for one API answer."""
        o = {}
        for p in src.get('pools') or []:
            t = p['token'].lower()
            share = 1.0 if t == QUADRA else (SHARE_REFERRED if (coins.get(t) or {}).get('referrer') else SHARE)
            for b in p.get('bars') or []:
                r = o.setdefault(src['start'] + b[0] * src['bar'], blank(None))
                r['trades'] += b[1]
                r['volumeUsd'] += b[4][0]
                r['feesUsd'] += b[4][1]
                r['revenueUsd'] += b[4][1] * share
                if t == QUADRA:
                    r['ownTokenUsd'] += b[4][1]
                if b[2] and not b[4][0] and p.get('quoteSymbol') not in r['unpriced']:
                    r['unpriced'].append(p.get('quoteSymbol') or '?')
        return o

    def add(r, x, f=1.0):
        for k in ('volumeUsd', 'feesUsd', 'revenueUsd', 'ownTokenUsd'):
            r[k] += x[k] * f
        r['trades'] += round(x['trades'] * f)
        r['unpriced'] = sorted(set(r['unpriced']) | set(x['unpriced']))

    # The "all" range widens its bars as the history grows (one day, then two). A bar wider than a day cannot be
    # read as a day, so days come from, in order: a range whose bars are a day or finer, the days saved from
    # earlier runs, and only then a wide bar split evenly across its days (marked as an estimate).
    hist = load_days()
    sources = [('all', j)]
    if (j.get('bar') or 0) > 86400:
        for rng in ('90d', '30d', '14d'):
            try:
                x = collect.get(SITE + f'/pools?range={rng}', headers=h)
                if x.get('pools') and x.get('bar'):
                    sources.append((rng, x))
            except Exception as e:  # noqa: BLE001
                notes.append(f'range {rng}: {str(e)[:80]}')
        sources.append(('7d', d7))
    notes.append('bar sizes: ' + ', '.join(f"{n} {x.get('bar')}s" for n, x in sources))
    days, fine = {}, set()
    for n, x in sorted([s for s in sources if s[1].get('bar') and s[1]['bar'] <= 86400 and s[1].get('start') is not None], key=lambda s: s[1]['start']):
        part = {}
        for ts, r in by_bar(x).items():
            add(part.setdefault(hk.day(ts), blank(hk.day(ts))), r)
        first = hk.day(x['start'])
        for d, r in part.items():
            if d == first and x['start'] % 86400 and n != 'all':
                continue          # the range starts partway through this day
            if d not in fine:
                days[d] = r
                fine.add(d)
    for d, r in hist.items():
        if d not in days and d < today.isoformat():
            days[d] = dict(blank(d), **r)
    split = 0
    if (j.get('bar') or 0) > 86400:
        for ts, r in by_bar(j).items():
            span = [hk.day(ts + k * 86400) for k in range(max(1, round(j['bar'] / 86400)))]
            span = [d for d in span if d <= today.isoformat()]
            known = [d for d in span if d in days]
            if known or not span:
                continue
            for d in span:
                x = days.setdefault(d, blank(d))
                add(x, r, 1 / len(span))
                x['estimate'] = True
                split += 1
    elif j.get('bar'):
        for ts, r in by_bar(j).items():
            d = hk.day(ts)
            if d not in fine:
                add(days.setdefault(d, blank(d)), r)
    save_days(hist, {d: r for d, r in days.items() if d < today.isoformat() and not r['estimate']})
    daily = [dict(r, **{k: round(r[k], 2) for k in ('volumeUsd', 'feesUsd', 'revenueUsd', 'ownTokenUsd')}) for _, r in sorted(days.items())]
    out = {'generatedAt': dt.datetime.now(UTC).isoformat(), 'pad': 'quadra', 'name': 'Quadra', 'chain': 'Base', 'errors': errors, 'notes': notes,
           'source': 'quadracomputer.xyz/api/launchpad (the data behind quadracomputer.xyz/revenue)', 'scanComplete': True, 'coveredFrom': daily[0]['d'] if daily else None,
           'daily': daily, 'tradesIndexed': sum(r['trades'] for r in daily), 'tokensIndexed': len(j['pools']), 'quoteSources': {},
           'referredCoins': sum(1 for x in coins.values() if x.get('referrer')), 'checks': []}
    def win(n):
        w = window(daily, today, n)
        rows = [r for r in daily if w['start'] <= r['d'] <= w['end']]
        w['ownTokenUsd'] = round(sum(r['ownTokenUsd'] for r in rows), 2)
        w['launchpadOnlyUsd'] = round(w['revenueUsd'] - w['ownTokenUsd'], 2)
        return w
    out['w7'], out['w14'], out['w30'] = win(7), win(14), win(30)
    t = days.get(today.isoformat())
    out['today'] = {'d': today.isoformat(), 'volumeUsd': round(t['volumeUsd'], 2), 'revenueUsd': round(t['revenueUsd'], 2)} if t else None
    w = out['w7']
    out['keepsPct7'] = round(w['revenueUsd'] / w['feesUsd'] * 100, 2) if w['feesUsd'] else None
    out['ownTokenPct7'] = round(w['ownTokenUsd'] / w['revenueUsd'] * 100, 1) if w['revenueUsd'] else None
    behind = max(j.get('behind') or 0, c.get('behind') or 0)
    out['checks'].append({'check': 'Quadra indexer', 'status': 'ok' if behind < 600 and not j.get('unread') else 'warn',
                          'detail': f"{behind} blocks behind Base, {j.get('unread') or 0} pools unread, {len(j['pools'])} pools, {out['tradesIndexed']:,} trades."})
    est = [r['d'] for r in daily if r['estimate']]
    if (j.get('bar') or 0) > 86400:
        out['checks'].append({'check': 'Daily figures', 'status': 'warn' if est else 'ok',
                              'detail': (f"Quadra's all-time data now comes in {j['bar'] // 86400}-day bars. {len(est)} days had no daily figure and are an even split of a wider bar: {', '.join(est[-6:])}."
                                         if est else f"Quadra's all-time data now comes in {j['bar'] // 86400}-day bars; every day shown comes from daily or hourly bars, or from the days saved on earlier runs.")})
    out['checks'].append({'check': 'Revenue mix', 'status': 'info', 'detail': f"Last 7 days: ${w['revenueUsd']:,.0f} to Quadra, of which ${w['ownTokenUsd']:,.0f} ({out['ownTokenPct7']}%) is the fee on trades of $QUADRA itself "
                          f"and ${w['launchpadOnlyUsd']:,.0f} is its cut of other coins' fees."})
    mcap_block(out, notes)
    mc = out['mcap']
    if mc and mc.get('usd'):
        out['multiple7'] = round(mc['usd'] / (w['revenueUsd'] * 52), 3) if w['revenueUsd'] else None
        out['multiple14'] = round(mc['usd'] / (out['w14']['revenueUsd'] * 365 / 14), 3) if out['w14']['revenueUsd'] else None
        out['multiple7LaunchpadOnly'] = round(mc['usd'] / (w['launchpadOnlyUsd'] * 52), 3) if w['launchpadOnlyUsd'] > 0 else None
    # top coins, last 24h, against DexScreener's figure for the same pool
    top = sorted(d24.get('pools') or [], key=lambda p: -((p.get('now') or {}).get('closed') or [0])[0])[:12]
    dex = {}
    try:
        for p in collect.get('https://api.dexscreener.com/tokens/v1/base/' + ','.join(sorted({p['token'] for p in top}))) or []:
            dex[(p.get('pairAddress') or '').lower()] = p
    except Exception as e:  # noqa: BLE001
        notes.append(f'dexscreener top coins: {str(e)[:100]}')
    rows = []
    for p in top:
        x = dex.get(((coins.get(p['token'].lower()) or {}).get('poolId') or '').lower())
        rows.append({'address': p['token'], 'symbol': p.get('symbol'), 'quote': p.get('quoteSymbol'), 'volume24hUsd': round(p['now']['closed'][0], 2),
                     'dexscreener24hUsd': ((x or {}).get('volume') or {}).get('h24') if x else None})
    v7 = {p['token'].lower(): ((p.get('now') or {}).get('closed') or [0])[0] for p in d7.get('pools') or []}
    for r, p in zip(rows, top):
        r['volume7dUsd'] = round(v7.get(p['token'].lower()) or 0, 2)
        r['name'] = p.get('name') or ''
    out['topCoins'] = rows
    v24 = {p['token'].lower(): ((p.get('now') or {}).get('closed') or [0])[0] for p in d24.get('pools') or []}
    out['weekCoins'] = [{'address': p['token'], 'symbol': p.get('symbol'), 'name': p.get('name') or '',
                         'volume7dUsd': round(((p.get('now') or {}).get('closed') or [0])[0], 2), 'volume24hUsd': round(v24.get(p['token'].lower()) or 0, 2)}
                        for p in sorted(d7.get('pools') or [], key=lambda p: -((p.get('now') or {}).get('closed') or [0])[0])[:10]
                        if ((p.get('now') or {}).get('closed') or [0])[0] > 0]
    out['pad24'] = round(sum(((p.get('now') or {}).get('closed') or [0])[0] for p in d24.get('pools') or []), 2)
    out['pad7'] = round(sum(v7.values()), 2)
    both = [r for r in rows if r['dexscreener24hUsd']]
    if both:
        a, b = sum(r['volume24hUsd'] for r in both), sum(r['dexscreener24hUsd'] for r in both)
        gap = abs(a - b) / b if b else 0
        out['checks'].append({'check': 'Coin volumes vs DexScreener', 'status': 'ok' if gap < 0.15 else 'warn',
                              'detail': f'Top {len(both)} coins, last 24h: Quadra ${a:,.0f} vs DexScreener ${b:,.0f} ({gap * 100:.1f}% apart).'})
    return out


def main(budget=int(os.environ.get('QUADRA_BUDGET') or 360)):
    try:
        try:
            out = build_from_site(dt.datetime.now(UTC))
        except Exception as e:  # noqa: BLE001
            print('quadra site api: first try failed, trying once more:', str(e)[:160])
            time.sleep(25)
            out = build_from_site(dt.datetime.now(UTC))
        write(OUT, out)
        print('quadra (site api):', {k: out.get(k) for k in ('w7', 'w14', 'w30', 'today', 'mcap', 'multiple7', 'multiple14', 'multiple7LaunchpadOnly', 'keepsPct7', 'ownTokenPct7')})
        for c in out['checks']:
            print('  ', c['status'], c['check'], '-', c['detail'][:260])
        for r in out['topCoins']:
            print('  ', r)
        print('  last days', [(r['d'], r['trades'], r['volumeUsd'], r['feesUsd'], r['revenueUsd']) for r in out['daily'][-9:]])
        return
    except Exception as e:  # noqa: BLE001
        print('quadra site api failed:', str(e)[:200])
        old = hk.load(OUT, {})
        if old.get('source') and old.get('daily'):          # keep the last good file rather than replace it with a slower, emptier read
            old.setdefault('errors', []).append(f'Quadra API unavailable this run; showing data from {old.get("generatedAt")}')
            old['errors'] = old['errors'][-1:]
            write(OUT, old)
            return
    errors, notes = [], []
    cache = load_cache()
    rpc = evm.Rpc(RPCS)
    up_to_date, head_ts = False, int(time.time())
    try:
        rpc.deadline = time.time() + budget
        up_to_date = scan_explorer(rpc, cache, head_ts, rpc.deadline, save=lambda: write(CACHE, cache))
        rpc.deadline = None
    except Exception as e:  # noqa: BLE001
        msg = str(e)[:220].replace(SCOUT_KEY, '***') if SCOUT_KEY else str(e)[:220]
        errors.append(f'scan: {msg}' + ('' if SCOUT_KEY else ' (Base has no free keyless log source that answers; add a BLOCKSCOUT_API_KEY secret)'))
    rpc.deadline = None
    out = build(cache, up_to_date and not errors, head_ts, errors, notes)
    out['rpcCalls'], out['rpcFails'] = rpc.calls, rpc.fails
    write(CACHE, cache)
    write(OUT, out)
    print('quadra:', {k: out.get(k) for k in ('scanComplete', 'coveredFrom', 'scannedTo', 'tokensIndexed', 'tradesIndexed', 'launchesByFactory', 'w7', 'w14', 'mcap', 'multiple7', 'keepsPct7', 'feePctOfVolume7', 'errors')},
          'calls', rpc.calls, 'fails', rpc.fails)
    print('  diag', cache['diag'], '| cache bytes', os.path.getsize(CACHE))
    for c in out['checks']:
        print('  ', c['status'], c['check'], '-', c['detail'][:260])
    for r in (out.get('topCoins') or [])[:12]:
        print('  ', r)
    print('  sources', {v['symbol']: v['source'] for v in out['quoteSources'].values()})
    print('  last days', [(r['d'], r['trades'], r['volumeUsd'], r['feesUsd'], r['revenueUsd']) for r in out['daily'][-9:]])


if __name__ == '__main__':
    main()
