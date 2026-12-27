#!/usr/bin/env python3
"""Dev-only collector for HOOKIT (hookit.fun, Ink). Writes site/data/dev.json for the
hidden dev page. Never touches latest.json, so the live site is unaffected.

Sources
  Volume:   HOOKIT's own indexer, /api/indexer/v1/protocol/stats -> daily[] with per-quote-asset
            volumes in raw token units (quote, quoteDecimals, volumeQuote).
  Prices:   GeckoTerminal daily closes per quote asset on Ink (cached, refreshed once a day).
            Native ETH (0x000..0) is priced as WETH on Ink.
  Revenue:  computed from HOOKIT's documented fee rules: 1% base fee, 30% protocol + 10% $HKT holders
            = 0.4% of volume. Hook taxes go to creator-defined pots and are not platform revenue.
  Mcap:     CoinGecko (id "hookit"), cross-checked against DexScreener.
  Check:    DexScreener 24h volume of the top HOOKIT coins vs HOOKIT's own 24h figure.

Standard library only. API keys come from the environment and are never written out.
"""
import json, os, sys, time, datetime as dt, urllib.request, urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import collect  # reuse get(), cg()

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'site', 'data', 'dev.json')
PRICES = os.path.join(ROOT, 'site', 'data', 'dev_prices.json')
IDX = 'https://www.hookit.fun/api/indexer'
GT = 'https://api.geckoterminal.com/api/v2'
WETH = '0x4200000000000000000000000000000000000006'
ZERO = '0x0000000000000000000000000000000000000000'
HKT = '0xcf010ba185fd6ee6027b141e2c32614d673f8258'
REV_SHARE = 0.004          # 1% base x (30% protocol + 10% holders)
UTC = dt.timezone.utc


def day(ts):
    return dt.datetime.fromtimestamp(int(ts), UTC).date().isoformat()


def load(p, default):
    try:
        with open(p) as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return default


def gt(path):
    time.sleep(2.5)  # GeckoTerminal free tier: 30 calls a minute
    return collect.get(GT + path, headers={'Accept': 'application/json;version=20230302'})


STABLE = {'USDC', 'USDT', 'USDG', 'USDT0', 'USD₮0', 'DAI', 'USDE', 'USDS', 'PYUSD', 'FRXUSD', 'USDC.E', 'RLUSD'}


def cg_history(cid):
    """CoinGecko daily closes for a coin id over the last 120 days: {YYYY-MM-DD: usd}."""
    o = collect.cg(f'/coins/{cid}/market_chart?vs_currency=usd&days=120&interval=daily')
    out = {}
    for t, p in o.get('prices') or []:
        out[day(t / 1000)] = float(p)   # 00:00 UTC point = previous day's close; close enough for daily volume
    return out


def cg_search(sym):
    """CoinGecko id for a symbol (exact symbol match, highest market cap rank)."""
    r = collect.cg('/search?query=' + urllib.parse.quote(sym)).get('coins') or []
    hits = [c for c in r if (c.get('symbol') or '').upper() == sym.upper()]
    hits.sort(key=lambda c: c.get('market_cap_rank') or 10 ** 9)
    return hits[0]['id'] if hits else None


def gt_info(addrs):
    """GeckoTerminal token info (symbol, price, CoinGecko id) for up to 30 Ink tokens."""
    info = {}
    for i in range(0, len(addrs), 30):
        try:
            d = gt('/networks/ink/tokens/multi/' + ','.join(addrs[i:i + 30])).get('data') or []
            for t in d:
                a = t.get('attributes') or {}
                info[(a.get('address') or '').lower()] = {'symbol': a.get('symbol'), 'price': a.get('price_usd'),
                                                          'cg': a.get('coingecko_coin_id')}
        except Exception:  # noqa: BLE001
            pass
    return info


def gt_closes(look):
    pools = gt(f'/networks/ink/tokens/{look}/pools?page=1').get('data') or []
    if not pools:
        raise RuntimeError('no pools on GeckoTerminal')
    best = max(pools, key=lambda p: float(p['attributes'].get('reserve_in_usd') or 0))
    pool = best['attributes']['address']
    o = gt(f'/networks/ink/pools/{pool}/ohlcv/day?limit=120&currency=usd&token={look}')
    rows = o['data']['attributes']['ohlcv_list']
    closes = {day(r[0]): float(r[4]) for r in rows if r and r[4]}
    if not closes:
        raise RuntimeError('empty OHLCV')
    return closes, pool


def dex_now(addr):
    """Current USD price from DexScreener: as a pair's base token, else derived from a pair it quotes."""
    pairs = collect.get(f'https://api.dexscreener.com/token-pairs/v1/ink/{addr}') or []
    best, bl = None, -1
    for p in pairs:
        liq = (p.get('liquidity') or {}).get('usd') or 0
        b, q = (p.get('baseToken') or {}), (p.get('quoteToken') or {})
        px = None
        if b.get('address', '').lower() == addr and p.get('priceUsd'):
            px = float(p['priceUsd'])
        elif q.get('address', '').lower() == addr and p.get('priceUsd') and p.get('priceNative'):
            pn = float(p['priceNative'])           # base price in quote units
            px = float(p['priceUsd']) / pn if pn else None
        if px and liq > bl:
            best, bl = px, liq
    return best


def price_history(addr, cache, today, info):
    """Daily USD prices for one quote asset, trying sources in order of reliability.
    Returns (closes, source, note). Cached per asset for a day."""
    key = addr.lower()
    c = cache.get(key) or {}
    if c.get('v') == 3 and c.get('fetched') == today and c.get('closes'):
        return c['closes'], c.get('source'), None
    meta = info.get(WETH if key == ZERO else key) or {}
    sym = (meta.get('symbol') or '').upper()
    tried = []
    def keep(closes, src):
        cache[key] = {'v': 3, 'fetched': today, 'source': src, 'symbol': sym, 'closes': closes}
        return closes, src, None
    # 1. ETH: CoinGecko history
    if key in (ZERO, WETH) or sym in ('ETH', 'WETH'):
        try:
            return keep(cg_history('ethereum'), 'CoinGecko ethereum')
        except Exception as e:  # noqa: BLE001
            tried.append(f'coingecko: {e}')
    # 2. Stablecoins
    if sym in STABLE:
        days = {(dt.date.fromisoformat(today) - dt.timedelta(days=i)).isoformat(): 1.0 for i in range(130)}
        return keep(days, f'stablecoin ({sym}) at $1')
    # 3. Any token GeckoTerminal maps to a CoinGecko id (BTC, tokenized stocks, majors)
    if meta.get('cg'):
        try:
            return keep(cg_history(meta['cg']), f'CoinGecko {meta["cg"]}')
        except Exception as e:  # noqa: BLE001
            tried.append(f'coingecko {meta["cg"]}: {e}')
    # 3b. Wrapped xStocks (wAMZNx -> AMZNx): CoinGecko tracks the underlying xStock with full daily history
    if sym.startswith('W') and sym.endswith('X') and len(sym) > 3:
        try:
            cid = cg_search(sym[1:-1] + 'x')
            if cid:
                return keep(cg_history(cid), f'CoinGecko {cid} (underlying of {sym})')
        except Exception as e:  # noqa: BLE001
            tried.append(f'coingecko search: {e}')
    # 4. GeckoTerminal daily candles from its deepest Ink pool
    try:
        closes, pool = gt_closes(WETH if key == ZERO else key)
        return keep(closes, f'GeckoTerminal pool {pool[:10]}')
    except Exception as e:  # noqa: BLE001
        tried.append(f'geckoterminal: {e}')
    # 5. Current price only (DexScreener, then GeckoTerminal's spot), applied to the last 7 days
    px = None
    try:
        px = dex_now(key)
    except Exception as e:  # noqa: BLE001
        tried.append(f'dexscreener: {e}')
    src = 'DexScreener spot price, last 7 days only'
    if not px and meta.get('price'):
        px, src = float(meta['price']), 'GeckoTerminal spot price, last 7 days only'
    if px:
        days = {(dt.date.fromisoformat(today) - dt.timedelta(days=i)).isoformat(): px for i in range(8)}
        cache[key] = {'v': 3, 'fetched': today, 'source': src, 'symbol': sym, 'closes': days, 'estimate': True}
        return days, src, None
    if c.get('closes'):
        return c['closes'], c.get('source'), 'using cached prices (' + '; '.join(tried) + ')'
    return {}, None, '; '.join(tried) or 'no source'


VOL = os.path.join(ROOT, 'site', 'data', 'dev_hookit_vol.json')
VOL_V = 1
KEEP_DAYS = 40           # hourly pad totals kept this long
SWEEP_GAP_H = 22         # an hourly sweep only sees coins traded in the last 24h; a longer gap means a full re-read


def fetch_candles(addrs, limit, workers=5):
    """Hourly candles for many coins, a few requests at a time with retries. Returns ({address: candles}, [failed])."""
    from concurrent.futures import ThreadPoolExecutor
    def one(a):
        for k in range(4):
            try:
                return a, collect.get(IDX + f'/v1/tokens/{a}/candles?interval=1h&limit={limit}', tries=1).get('candles') or []
            except Exception:  # noqa: BLE001
                time.sleep(1.5 * (k + 1))
        return a, None
    with ThreadPoolExecutor(max_workers=workers) as ex:
        res = list(ex.map(one, addrs))
    return {a: c for a, c in res if c is not None}, [a for a, c in res if c is None]


def hours_usd(candles, quote_of, dec, price):
    """USD traded per hour across coins. candles {coin: [{t, vQuote}]}, quote_of {coin: quote asset},
    dec {quote: decimals}, price(quote, day) -> usd or None. Returns ({hourStart: usd}, {coins skipped: reason})."""
    out, skipped = {}, {}
    for a, cs in candles.items():
        q = quote_of.get(a)
        if q not in dec:
            skipped[a] = 'no decimals for its quote asset'
            continue
        for c in cs:
            v = int(c.get('vQuote') or 0)
            if not v:
                continue
            px = price(q, day(c['t']))
            if px is None:
                skipped[a] = 'no price for its quote asset'
                break
            h = int(c['t']) - int(c['t']) % 3600
            out[h] = out.get(h, 0.0) + v / 10 ** dec[q] * px
    return out, skipped


def coin_usd(cs, q, dec, price, since):
    """USD one coin traded since a time, from its hourly candles. None when its quote asset has no decimals or price."""
    if q not in dec:
        return None
    tot = 0.0
    for c in cs:
        v = int(c.get('vQuote') or 0)
        if v and c['t'] >= since:
            px = price(q, day(c['t']))
            if px is None:
                return None
            tot += v / 10 ** dec[q] * px
    return tot


WEEK_KEEP_USD = 5000     # coins with at least this much in a week are remembered between runs


def week_coins(now, ctx, store_week, n=10):
    """The pad's top coins by volume over the rolling 7 days. Coins read this run are exact. A coin that was big
    earlier in the week but has not traded in the last 24h is not in this run's read, so the remembered ones that
    could still make the list are read again. Returns (rows [(address, usd)], {address: usd} for every coin read, new store)."""
    since = int(now.timestamp()) - 7 * 86400
    v7 = {}
    for a, cs in ctx['cands'].items():
        v = coin_usd(cs, ctx['quote_of'].get(a), ctx['dec'], ctx['price'], since)
        if v is not None:
            v7[a] = v
    ranked = sorted(v7.values(), reverse=True)
    floor = ranked[n - 1] if len(ranked) >= n else 0.0
    old = {a: w for a, w in (store_week or {}).items() if a not in v7 and a in ctx['quote_of']
           and int(w.get('t') or 0) >= since and (w.get('v7') or 0) > floor}
    if old:
        again, _ = fetch_candles(sorted(old, key=lambda a: -old[a]['v7'])[:20], 200)
        for a, cs in again.items():
            v = coin_usd(cs, ctx['quote_of'].get(a), ctx['dec'], ctx['price'], since)
            if v is not None:
                v7[a] = v
    keep = {a: {'t': int(now.timestamp()), 'v7': round(v, 2)} for a, v in v7.items() if v >= WEEK_KEEP_USD}
    for a, w in (store_week or {}).items():          # remembered coins not read this run stay until their week has passed
        if a not in keep and a not in v7 and int(w.get('t') or 0) >= since:
            keep[a] = w
    return sorted(v7.items(), key=lambda kv: -kv[1])[:n], v7, keep


def quote_decimals(q):
    """decimals() of a quote asset, read from Ink."""
    import evm
    raw = evm.Rpc(collect.EVM_RPCS['ink'], pause=0.25, timeout=15).call('eth_call', [{'to': q, 'data': '0x313ce567'}, 'latest'], tries=2)
    n = int(raw, 16)
    if not 0 <= n <= 36:
        raise RuntimeError(f'odd decimals {n}')
    return n


def pad_hours(now, pools, prices, dec, price_more, out):
    """Pad volume per hour, built from every coin's hourly candles (the indexer's own daily totals leave out
    whole pools). Finished hours are cached in dev_hookit_vol.json; each run re-reads the coins traded in the
    last 24h, and a full read of every coin happens on the first run or after a gap.
    Returns (hours {ts: usd}, covered_from ts, complete bool, time of the last complete read)."""
    store = load(VOL, {})
    nowts = int(now.timestamp())
    full = store.get('v') != VOL_V or not store.get('from') or nowts - int(store.get('asOf') or 0) > SWEEP_GAP_H * 3600
    hours = {} if full else {int(k): v for k, v in (store.get('hours') or {}).items()}
    known = dict(store.get('dec') or {})
    rows = [t for t in pools if (t.get('contractAddress') or '')]
    quote_of = {t['contractAddress'].lower(): (t.get('quoteAddress') or '').lower() for t in rows}
    spot = {(t.get('quoteAddress') or '').lower(): collect.num(t.get('quoteUsd')) for t in rows}
    vol24 = {t['contractAddress'].lower(): collect.num(t.get('volume24h')) or 0.0 for t in rows}
    if full:
        want = list(quote_of)
    else:                                   # coins traded in the last 24h, biggest first, down to 99.95% of the volume
        act = sorted((a for a in vol24 if vol24[a] > 0), key=lambda a: -vol24[a])
        tot, run, want = sum(vol24[a] for a in act), 0.0, []
        for a in act:
            want.append(a)
            run += vol24[a]
            if run >= tot * 0.9995:
                break
        if HKT not in want and HKT in quote_of:
            want.append(HKT)
    for q in sorted({quote_of[a] for a in want}):
        if q not in dec:
            if q not in known:
                try:
                    known[q] = quote_decimals(q)
                except Exception as e:  # noqa: BLE001
                    out['notes'].append(f'decimals {q}: {str(e)[:80]}')
            if q in known:
                dec[q] = known[q]
        if q not in prices:
            price_more(q)
    def price(q, d):
        px = px_on(prices.get(q) or {}, d)
        return px if px is not None else (spot.get(q) if d >= (now.date() - dt.timedelta(days=7)).isoformat() else None)
    cands, failed = fetch_candles(want, 1000 if full else 200)
    new, skipped = hours_usd(cands, quote_of, dec, price)
    lost = sum(vol24.get(a, 0.0) for a in list(failed) + list(skipped))
    tot24 = sum(vol24.values()) or 1.0
    complete = lost / tot24 < 0.005 and bool(cands)
    cut = nowts - 23 * 3600
    for h, v in new.items():
        if full:
            hours[h] = v
        elif h >= cut:
            hours[h] = max(hours.get(h, 0.0), v)      # each read is a subset of the coins, so the larger total is the closer one
    keep = nowts - KEEP_DAYS * 86400
    hours = {h: round(v, 2) for h, v in hours.items() if h >= keep}
    frm = keep if full else max(int(store.get('from') or keep), keep)
    if full and not complete:
        frm = None                                   # a failed full read covers nothing
    st = {'v': VOL_V, 'from': frm, 'asOf': nowts if complete else store.get('asOf') if not full else None,
          'dec': known, 'hours': {str(h): hours[h] for h in sorted(hours)}, 'week': store.get('week') or {}}
    try:
        top, v7, st['week'] = week_coins(now, {'cands': cands, 'quote_of': quote_of, 'dec': dec, 'price': price}, st['week'])
        out['_week'], out['_v7'] = top, v7
    except Exception as e:  # noqa: BLE001
        out['notes'].append(f'week coins: {str(e)[:120]}')
    with open(VOL, 'w') as f:
        json.dump(st, f, separators=(',', ':'))
    out['padVolume'] = {'read': 'every coin' if full else 'coins traded in the last 24h', 'coins': len(want), 'failed': len(failed),
                        'skipped': len(skipped), 'complete': complete}
    out['checks'].append({'check': 'Pad volume from coin candles', 'status': 'ok' if complete else 'warn',
                          'detail': f"Read {len(cands)} of {len(want)} coins ({'every coin' if full else 'those traded in the last 24h'}); "
                                    f"{len(failed)} failed, {len(skipped)} could not be priced, about ${lost:,.0f} of 24h volume not counted."})
    return hours, frm, complete, int(st['asOf'] or 0)


def px_on(closes, d):
    """Close on day d, else the nearest earlier close within 7 days (thin pools skip days)."""
    if d in closes:
        return closes[d]
    t = dt.date.fromisoformat(d)
    for i in range(1, 8):
        k = (t - dt.timedelta(days=i)).isoformat()
        if k in closes:
            return closes[k]
    return None


def main():
    now = dt.datetime.now(UTC)
    today = now.date().isoformat()
    out = {'generatedAt': now.isoformat(), 'pad': 'hookit', 'errors': [], 'checks': [], 'notes': []}
    cache = load(PRICES, {})

    # --- indexer health + daily volume
    try:
        h = collect.get(IDX + '/health')
        out['indexer'] = {k: h.get(k) for k in ('ok', 'cursor', 'latestBlock', 'lagBlocks', 'startBlock', 'tokens', 'lastPollError')}
        lag = h.get('lagBlocks') or 0
        out['checks'].append({'check': 'Indexer lag', 'status': 'ok' if lag < 600 else 'warn',
                              'detail': f'{lag} blocks behind the chain head (Ink blocks are ~1s).'})
    except Exception as e:  # noqa: BLE001
        out['errors'].append(f'health: {e}')
    try:
        st = collect.get(IDX + '/v1/protocol/stats')
    except Exception as e:  # noqa: BLE001
        out['errors'].append(f'stats: {e}')
        st = None

    try:
        L = collect.get('https://www.hookit.fun/api/launches')
        if isinstance(L, dict):
            out['launchesKeys'] = sorted(L.keys())[:20]
            L = next((v for v in L.values() if isinstance(v, list) and v and isinstance(v[0], dict)), [])
    except Exception as e:  # noqa: BLE001
        out['errors'].append(f'launches: {e}')
        L = None

    daily, unpriced, prices, dec = [], {}, {}, {}
    if st:
        quotes = set()
        for r in st.get('daily') or []:
            for q in r.get('quotes') or []:
                quotes.add(q['quote'].lower())
        info = gt_info(sorted(quotes | {WETH}))
        srcs = {}
        for q in sorted(quotes):
            closes, src, err = price_history(q, cache, today, info)
            prices[q] = closes
            srcs[q] = {'symbol': (cache.get(q) or {}).get('symbol') or (info.get(q) or {}).get('symbol'), 'source': src,
                       'estimate': bool((cache.get(q) or {}).get('estimate'))}
            if err:
                out['notes'].append(f'price {q}: {err}')
        out['quoteSources'] = srcs
        for r in st.get('daily') or []:
            d = day(r['dayStart'])
            usd, missing, est = 0.0, [], False
            for q in r.get('quotes') or []:
                a = q['quote'].lower()
                amt = int(q.get('volumeQuote') or 0) / 10 ** int(q.get('quoteDecimals') or 18)
                p = px_on(prices.get(a, {}), d)
                if p is None:
                    if amt:
                        missing.append(a)
                        unpriced[a] = unpriced.get(a, 0) + amt
                    continue
                usd += amt * p
                if (srcs.get(a) or {}).get('estimate'):
                    est = True
            daily.append({'d': d, 'trades': r.get('trades'), 'volumeUsd': round(usd, 2),
                          'revenueUsd': round(usd * REV_SHARE, 2), 'unpriced': missing, 'estimate': est})
        for r0 in st.get('daily') or []:
            for q in r0.get('quotes') or []:
                dec[q['quote'].lower()] = int(q.get('quoteDecimals') or 18)

        # --- the pad's real volume: every coin's hourly candles. The indexer's daily totals above leave out whole pools
        # (most coins not paired with ETH before Dec 23, and $HKT's own pool), so they are kept only for reference.
        try:
            def price_more(q):
                closes, src, err = price_history(q, cache, today, gt_info([q]))
                prices[q] = closes
                srcs[q] = {'symbol': (cache.get(q) or {}).get('symbol'), 'source': src, 'estimate': bool((cache.get(q) or {}).get('estimate'))}
                if err:
                    out['notes'].append(f'price {q}: {err}')
            hours, frm, complete, asof = pad_hours(now, L or [], prices, dec, price_more, out) if L else ({}, None, False, 0)
            byday = {}
            for h, v in hours.items():
                byday[day(h)] = byday.get(day(h), 0.0) + v
            for r in daily:
                t0 = int(dt.datetime.fromisoformat(r['d']).replace(tzinfo=UTC).timestamp())
                r['indexerVolumeUsd'] = r['volumeUsd']
                if frm and frm <= t0 and asof >= min(t0 + 86400, int(now.timestamp())):
                    r['volumeUsd'] = round(byday.get(r['d'], 0.0), 2)
                    r['revenueUsd'] = round(r['volumeUsd'] * REV_SHARE, 2)
                    r['volumeFrom'] = 'candles'
                else:
                    r['volumeFrom'] = 'indexer'
            out['hours7'] = round(sum(v for h, v in hours.items() if h >= now.timestamp() - 7 * 86400), 2) if frm and complete and frm <= now.timestamp() - 7 * 86400 else None
            out['volumeSource'] = "hookit.fun indexer, hourly candles of every coin"
        except Exception as e:  # noqa: BLE001
            out['errors'].append(f'pad volume: {str(e)[:160]}')
            for r in daily:
                r['volumeFrom'] = 'indexer'
        out['tradesIndexed'] = st.get('tradesIndexed')
        out['tokensIndexed'] = st.get('tokensIndexed')
    out['daily'] = daily

    # --- how much of the pad's volume is trading of $HKT itself (hourly candles of its ETH pool, same ETH prices as above)
    try:
        cs = collect.get(IDX + f'/v1/tokens/{HKT}/candles?interval=1h&limit=1000').get('candles') or []
        if len(cs) < 24:
            raise RuntimeError('too few candles')
        eth, own = prices.get(ZERO) or {}, {}
        for c in cs:
            own[day(c['t'])] = own.get(day(c['t']), 0.0) + int(c['vQuote']) / 1e18
        first = day(min(c['t'] for c in cs) + 86399)          # first UTC day the candles cover in full
        for r in daily:
            px = px_on(eth, r['d'])
            if r['d'] >= first and px is not None and r.get('volumeFrom') == 'candles':
                r['ownTokenVolUsd'] = round(own.get(r['d'], 0.0) * px, 2)
        out['ownTokenFrom'] = first
    except Exception as e:  # noqa: BLE001
        out['notes'].append(f'HKT own-token volume: {str(e)[:120]}')
    if unpriced:
        out['checks'].append({'check': 'Unpriced quote assets', 'status': 'warn',
                              'detail': 'No price found for: ' + ', '.join(f'{a} ({v:,.2f} units)' for a, v in unpriced.items())})

    # --- windows (complete UTC days only; today is partial)
    done = [r for r in daily if r['d'] < today]
    def win(n):
        rows = done[-n:]
        return {'start': rows[0]['d'], 'end': rows[-1]['d'], 'volumeUsd': round(sum(r['volumeUsd'] for r in rows), 2),
                'revenueUsd': round(sum(r['revenueUsd'] for r in rows), 2)} if len(rows) == n else None
    out['w7'], out['w14'], out['w30'] = win(7), win(14), win(30)
    out['today'] = next(({'d': r['d'], 'volumeUsd': r['volumeUsd'], 'revenueUsd': r['revenueUsd']} for r in daily if r['d'] == today), None)

    # --- market cap: CoinGecko, cross-checked with DexScreener
    try:
        m = collect.cg('/coins/markets?vs_currency=usd&ids=hookit')
        if m:
            out['mcap'] = {'usd': m[0].get('market_cap'), 'fdv': m[0].get('fully_diluted_valuation'),
                           'price': m[0].get('current_price'), 'source': 'CoinGecko', 'at': now.isoformat()}
    except Exception as e:  # noqa: BLE001
        out['errors'].append(f'coingecko: {e}')
    dex = {}
    try:
        pairs = collect.get(f'https://api.dexscreener.com/tokens/v1/ink/{HKT}') or []
        pairs = [p for p in pairs if (p.get('baseToken') or {}).get('address', '').lower() == HKT]
        if pairs:
            top = max(pairs, key=lambda p: (p.get('liquidity') or {}).get('usd') or 0)
            dex = {'price': float(top.get('priceUsd') or 0), 'mcap': top.get('marketCap'), 'fdv': top.get('fdv')}
            out['dexscreener'] = dex
    except Exception as e:  # noqa: BLE001
        out['errors'].append(f'dexscreener: {e}')
    mc = (out.get('mcap') or {}).get('usd')
    if not mc and dex.get('mcap'):
        out['mcap'] = {'usd': dex['mcap'], 'source': 'DexScreener', 'at': now.isoformat()}
        mc = dex['mcap']
        out['checks'].append({'check': 'Market cap', 'status': 'warn', 'detail': 'CoinGecko had no market cap; using DexScreener.'})
    elif mc and dex.get('mcap'):
        diff = abs(mc - dex['mcap']) / dex['mcap']
        out['checks'].append({'check': 'Market cap', 'status': 'ok' if diff < 0.1 else 'warn',
                              'detail': f'CoinGecko ${mc:,.0f} vs DexScreener ${dex["mcap"]:,.0f} ({diff:.1%} apart).'})
    if mc and out['w7']:
        out['multiple7'] = round(mc / (out['w7']['revenueUsd'] * 52), 3) if out['w7']['revenueUsd'] else None
    if mc and out['w14']:
        out['multiple14'] = round(mc / (out['w14']['revenueUsd'] * 365 / 14), 3) if out['w14']['revenueUsd'] else None

    # --- cross-check: HOOKIT's own 24h volume per coin vs DexScreener
    try:
        if L is None:
            raise RuntimeError('coin list not available')
        rows = []
        for t in L or []:
            addr = (t.get('contractAddress') or t.get('address') or '').lower()
            v, qu = t.get('volume24h'), t.get('quoteUsd')
            try:
                v = float(v); qu = float(qu) if qu not in (None, '') else None
            except (TypeError, ValueError):
                continue
            if addr and v > 0:
                rows.append({'address': addr, 'symbol': t.get('ticker') or t.get('symbol') or '', 'volume24hUsd': round(v, 2),
                             'name': t.get('name') or '', 'image': (lambda u: u if u.startswith(('https://', 'ipfs://')) else ('https://www.hookit.fun' + u if u.startswith('/') else ''))(str(t.get('image') or '')),
                             'mcap': collect.num(t.get('marketCap')), 'quote': (t.get('quoteAddress') or '').lower(), 'quoteUsd': qu})
        byaddr = {r['address']: r for r in rows}
        for t in L or []:                 # coins with no trades in the last 24h can still be in the week's top 10
            a = (t.get('contractAddress') or t.get('address') or '').lower()
            if a and a not in byaddr:
                byaddr[a] = {'address': a, 'symbol': t.get('ticker') or t.get('symbol') or '', 'volume24hUsd': 0.0, 'name': t.get('name') or '',
                             'image': (lambda u: u if u.startswith(('https://', 'ipfs://')) else ('https://www.hookit.fun' + u if u.startswith('/') else ''))(str(t.get('image') or '')),
                             'mcap': collect.num(t.get('marketCap'))}
        week, v7x = out.pop('_week', None), out.pop('_v7', {})
        # --- fee settings per coin, to see how much of the pad's revenue each coin's trading can be: every pool pays the 1% base fee,
        #     and a coin can add a hook tax whose burn / LP-deepening part HOOKIT counts as "hook revenue"
        try:
            raw = {(t.get('contractAddress') or t.get('address') or '').lower(): t for t in L or []}
            slim = lambda t: {k: t.get(k) for k in ('ticker', 'name', 'contractAddress', 'address', 'lpFee', 'hookTaxBps', 'hookType', 'hooks', 'modules', 'bitmask', 'rail', 'quoteAsset')}  # noqa: E731
            taxed = sorted(((v, a) for a, v in v7x.items() if a in raw and collect.num(raw[a].get('hookTaxBps'))), reverse=True)
            tax_usd = sum(v * collect.num(raw[a].get('hookTaxBps')) / 1e4 for v, a in taxed)
            tot7 = sum(v for a, v in v7x.items() if a in raw)
            out['hookProfile'] = {'own': slim(raw[HKT]) if HKT in raw else None, 'ownVolume7dUsd': round(v7x.get(HKT, 0), 2),
                                  'coinsRead': len(v7x), 'volume7dUsd': round(tot7, 2), 'taxedVolume7dUsd': round(sum(v for v, a in taxed), 2),
                                  'hookTaxUsd7d': round(tax_usd, 2),
                                  'samples': [dict(slim(raw[a]), volume7dUsd=round(v, 2)) for v, a in taxed[:6]]}
        except Exception as e:  # noqa: BLE001
            out['notes'].append(f'hook profile: {str(e)[:100]}')
        if week:
            out['weekCoins'] = [dict({k: byaddr[a].get(k) for k in ('address', 'symbol', 'name', 'image', 'mcap', 'volume24hUsd')}, volume7dUsd=round(v, 2))
                                for a, v in week if a in byaddr and v > 0]
        rows.sort(key=lambda r: -r['volume24hUsd'])
        out['launchesVolume24hUsd'] = round(sum(r['volume24hUsd'] for r in rows), 2)
        out['topCoins'] = rows[:10]
        out['pad24'] = out['launchesVolume24hUsd']
        # 7 days per coin from the indexer's hourly candles (volume in the coin's quote asset, at that asset's price now)
        cut = now.timestamp() - 7 * 86400
        for c in out['topCoins']:
            try:
                if not c.get('quoteUsd') or c['quote'] not in dec:
                    continue
                cs = collect.get(IDX + f"/v1/tokens/{c['address']}/candles?interval=1h&limit=200").get('candles') or []
                c['volume7dUsd'] = round(sum(int(x['vQuote']) for x in cs if x['t'] >= cut) / 10 ** dec[c['quote']] * c['quoteUsd'], 2)
                if c['address'] in v7x:      # the same figure the week's list uses (each day at that day's price)
                    c['volume7dUsd'] = round(v7x[c['address']], 2)
            except Exception as e:  # noqa: BLE001
                out['notes'].append(f"7d volume {c['symbol']}: {str(e)[:80]}")
        # the pad's rolling 7 days: the hourly totals built from every coin's candles (none when that read is incomplete)
        out['pad7'] = out.get('hours7') or None
        out['launchesSample'] = sorted((L or [{}])[0].keys()) if L else []
        if rows:
            dp = collect.get('https://api.dexscreener.com/tokens/v1/ink/' + ','.join(r['address'] for r in rows[:10])) or []
            for c in out['topCoins']:
                vs = [float((p.get('volume') or {}).get('h24') or 0) for p in dp
                      if (p.get('baseToken') or {}).get('address', '').lower() == c['address']]
                c['dexscreener24hUsd'] = round(sum(vs), 2) if vs else None
            both = [c for c in out['topCoins'] if c.get('dexscreener24hUsd')]
            if both:
                h, d = sum(c['volume24hUsd'] for c in both), sum(c['dexscreener24hUsd'] for c in both)
                diff = abs(h - d) / d
                out['checks'].append({'check': 'Coin volumes vs DexScreener', 'status': 'ok' if diff < 0.1 else 'warn',
                                      'detail': f'Top {len(both)} coins, last 24h: HOOKIT ${h:,.0f} vs DexScreener ${d:,.0f} ({diff:.1%} apart).'})
    except Exception as e:  # noqa: BLE001
        out['errors'].append(f'launches: {e}')

    out.pop('_week', None); out.pop('_v7', None)
    with open(OUT, 'w') as f:
        json.dump(out, f, separators=(',', ':'))
    with open(PRICES, 'w') as f:
        json.dump(cache, f, separators=(',', ':'))
    print(f"dev: {len(daily)} days, w7={out['w7']}, mcap={mc}, errors={out['errors']}")


if __name__ == '__main__':
    main()
