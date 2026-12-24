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
import json, os, sys, time, datetime as dt, urllib.request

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


def price_history(addr, cache, today):
    """Daily USD closes for one quote asset on Ink: {YYYY-MM-DD: usd}."""
    key = addr.lower()
    c = cache.get(key) or {}
    if c.get('fetched') == today and c.get('closes'):
        return c['closes'], c.get('pool'), None
    look = WETH if key == ZERO else key
    try:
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
        cache[key] = {'fetched': today, 'pool': pool, 'closes': closes}
        return closes, pool, None
    except Exception as e:  # noqa: BLE001
        if c.get('closes'):
            return c['closes'], c.get('pool'), f'using cached prices ({e})'
        return {}, None, str(e)


def px_on(closes, d):
    """Close on day d, else the nearest earlier close within 3 days."""
    if d in closes:
        return closes[d]
    t = dt.date.fromisoformat(d)
    for i in range(1, 4):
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

    daily, unpriced = [], {}
    if st:
        quotes = set()
        for r in st.get('daily') or []:
            for q in r.get('quotes') or []:
                quotes.add(q['quote'].lower())
        prices, pools = {}, {}
        for q in sorted(quotes):
            closes, pool, err = price_history(q, cache, today)
            prices[q], pools[q] = closes, pool
            if err:
                out['notes'].append(f'price {q}: {err}')
        out['quotePools'] = pools
        for r in st.get('daily') or []:
            d = day(r['dayStart'])
            usd, missing = 0.0, []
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
            daily.append({'d': d, 'trades': r.get('trades'), 'volumeUsd': round(usd, 2),
                          'revenueUsd': round(usd * REV_SHARE, 2), 'unpriced': missing})
        out['tradesIndexed'] = st.get('tradesIndexed')
        out['tokensIndexed'] = st.get('tokensIndexed')
    out['daily'] = daily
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
        toks = collect.get(IDX + '/v1/tokens')
        toks = toks.get('tokens') if isinstance(toks, dict) else toks
        rows = []
        for t in toks or []:
            v = t.get('volume24hUsd') or t.get('volume24h')
            addr = (t.get('address') or t.get('token') or '').lower()
            if addr and isinstance(v, (int, float)):
                rows.append((float(v), addr, t.get('symbol') or t.get('ticker') or ''))
        rows.sort(reverse=True)
        out['topCoins'] = [{'address': a, 'symbol': s, 'volume24hUsd': round(v, 2)} for v, a, s in rows[:8]]
        if rows:
            addrs = ','.join(a for _, a, _ in rows[:5])
            dp = collect.get(f'https://api.dexscreener.com/tokens/v1/ink/{addrs}') or []
            for c in out['topCoins'][:5]:
                vs = [float((p.get('volume') or {}).get('h24') or 0) for p in dp
                      if (p.get('baseToken') or {}).get('address', '').lower() == c['address']]
                c['dexscreener24hUsd'] = round(sum(vs), 2) if vs else None
        else:
            out['notes'].append('tokens endpoint: no per-coin USD volume field found; sample keys: '
                                + ', '.join(sorted((toks or [{}])[0].keys())[:30]) if toks else 'tokens endpoint empty')
    except Exception as e:  # noqa: BLE001
        out['errors'].append(f'tokens: {e}')

    with open(OUT, 'w') as f:
        json.dump(out, f, separators=(',', ':'))
    with open(PRICES, 'w') as f:
        json.dump(cache, f, separators=(',', ':'))
    print(f"dev: {len(daily)} days, w7={out['w7']}, mcap={mc}, errors={out['errors']}")


if __name__ == '__main__':
    main()
