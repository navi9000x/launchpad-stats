#!/usr/bin/env python3
"""Dev-only: Rings (Solana) launchpad revenue and volume, from Rings' own public API.

Sources (no key needed):
  api.rings.run/v1/stats   what Rings says it earned per day, split into: burned (RINGS bought back and burned),
                           lp (RINGS + SOL locked as liquidity), holders (SOL paid to holders), creators, coinBurns.
  api.rings.run/v1/coins   every launched coin with its 24h volume in its pair asset, plus Rings' price for each pair asset.
  DexScreener              market cap of $RINGS, and a second opinion on the top coins' 24h volume.

Revenue shown here is the conservative reading: burned + lp only. Those two are certainly Rings' own share.
Creators' cut is left out (same rule as every other pad). The holders' cut is left out too: each coin's record has its own
holders/creator/burn/flywheel split, so those payouts are read as going to the launched coins' holders. Both readings are reported.

Output: site/data/dev_rings.json, read only by the hidden dev page. Never touches latest.json.
"""
import datetime as dt
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import collect

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'site', 'data', 'dev_rings.json')
HIST = os.path.join(ROOT, 'site', 'data', 'dev_rings_vol.json')     # saved every run: each coin's daily volume, daily prices, $RINGS' own daily volume
API = 'https://api.rings.run/v1'
RINGS = '65iH8k736QNhuUHm1tt8X7yJXpJ517HPPq8BrVdwring'
INITIAL_SUPPLY = 1_000_000_000
UTC = dt.timezone.utc
PARTS = ('burned', 'lp', 'holders', 'creators', 'coinBurns')


def num(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def day_of(v):
    """Rings gives the day as text; accept a millisecond or second timestamp too."""
    if isinstance(v, (int, float)):
        return dt.datetime.fromtimestamp(v / 1000 if v > 1e11 else v, UTC).strftime('%Y-%m-%d')
    return str(v)[:10]


def daily_rows(stats):
    rows = []
    for r in stats.get('days') or []:
        p = {k: num(r.get(k)) for k in PARTS}
        rows.append({'d': day_of(r.get('day')), 'reportedUsd': round(num(r.get('revenue')), 2), **{k + 'Usd': round(v, 2) for k, v in p.items()},
                     'revenueUsd': round(p['burned'] + p['lp'], 2), 'feesUsd': round(num(r.get('revenue')), 2),
                     'volumeUsd': None, 'trades': 0, 'unpriced': [], 'estimate': False})
    return sorted(rows, key=lambda r: r['d'])


def window(rows, today, n):
    """The last n full UTC days before today. None unless every one of those days is present."""
    end = dt.date.fromisoformat(today) - dt.timedelta(days=1)
    want = [(end - dt.timedelta(days=i)).isoformat() for i in range(n)]
    by = {r['d']: r for r in rows}
    if any(d not in by for d in want):
        return None
    s = lambda k: round(sum(by[d][k] for d in want), 2)
    vol = round(sum(by[d]['coinVolumeUsd'] for d in want), 2) if all(by[d].get('coinVolumeUsd') is not None for d in want) else None
    w = {'start': want[-1], 'end': want[0], 'volumeUsd': vol, 'revenueUsd': s('revenueUsd'), 'feesUsd': s('reportedUsd'),
         'burnedUsd': s('burnedUsd'), 'lpUsd': s('lpUsd'), 'holdersUsd': s('holdersUsd'), 'creatorsUsd': s('creatorsUsd'), 'coinBurnsUsd': s('coinBurnsUsd')}
    w['withHoldersUsd'] = round(w['revenueUsd'] + w['holdersUsd'], 2)
    return w


def coin_rows(coins):
    """Every coin's 24h volume in dollars, using Rings' own price for the pair asset. Returns rows, volume by pair, unpriced pairs."""
    px = coins.get('pairUsd') or {}
    rows, by_pair, unpriced = [], {}, {}
    for c in coins.get('coins') or []:
        v = num(c.get('volume24hInPair'))
        if v <= 0:
            continue
        pair = c.get('pair') or '?'
        p = px.get(pair)
        if not p:
            unpriced[pair] = unpriced.get(pair, 0) + v
            continue
        usd = v * float(p)
        by_pair[pair] = by_pair.get(pair, 0) + usd
        rows.append({'address': c.get('mint') or '', 'symbol': c.get('symbol') or '', 'name': c.get('name') or '', 'quote': pair,
                     'phase': c.get('phase'), 'volume24hUsd': round(usd, 2), 'dexscreener24hUsd': None})
    rows.sort(key=lambda r: -r['volume24hUsd'])
    return rows, by_pair, unpriced


def load_hist():
    try:
        h = json.load(open(HIST))
    except Exception:  # noqa: BLE001
        h = {}
    for k in ('coins', 'px', 'own'):
        h.setdefault(k, {})
    return h


def update_hist(h, coins, now, own24=None, budget=240, fetch=None):
    """Keeps the history file current. Rings gives daily candles per coin (volume in the coin's pair asset), so every coin that ever
    traded is read once, then only coins traded since the last look. Also saves today's pair prices, and $RINGS' own volume for the
    day that just ended (only a rolling 24h figure exists for it, so it is taken in the first run after midnight UTC)."""
    fetch = fetch or (lambda mint: collect.get(f'{API}/coins/{mint}?tf=1d', tries=2))
    today, t0, failed, read = now.strftime('%Y-%m-%d'), time.time(), 0, 0
    h['px'][today] = {k: float(v) for k, v in (coins.get('pairUsd') or {}).items() if v}
    if own24 and now.hour <= 2:
        h['own'].setdefault((now.date() - dt.timedelta(days=1)).isoformat(), round(float(own24), 2))
    todo = []
    for c in coins.get('coins') or []:
        m, last = c.get('mint'), int(num(c.get('lastTradeAt')))
        if not m or not num(c.get('trades')):
            continue
        seen = (h['coins'].get(m) or {}).get('at', 0)
        if last > seen - 3600:                       # traded since (or within the hour before) the last look
            todo.append((last, m, c.get('pair') or '?'))
    for last, m, pair in sorted(todo, reverse=True):     # most recently traded first, so a run cut short still has today's coins
        if time.time() - t0 > budget:
            break
        try:
            days = {}
            for k in (fetch(m) or {}).get('candles') or []:
                if num(k.get('v')) > 0:
                    days[day_of(int(k['t']))] = round(num(k['v']), 6)
            e = h['coins'].setdefault(m, {'pair': pair, 'd': {}})
            e['pair'] = pair
            e['d'].update(days)
            e['at'] = int(now.timestamp())
            read += 1
        except Exception:  # noqa: BLE001
            failed += 1
    left = len(todo) - read - failed
    h['state'] = {'at': now.isoformat(), 'read': read, 'failed': failed, 'left': left, 'coins': len(h['coins'])}
    return h


def hist_days(h):
    """{day: {'coinUsd', 'ownUsd' or None, 'est'}} from the history file. A day's volume is priced with that day's saved pair prices;
    days from before prices were being saved use the earliest saved prices and are marked as estimates."""
    pxdays = sorted(h['px'])
    out = {}
    if not pxdays:
        return out
    for m, e in h['coins'].items():
        for d, v in e['d'].items():
            use = d if d in h['px'] else next((x for x in pxdays if x > d), pxdays[-1])
            p = h['px'][use].get(e['pair'])
            if not p:
                continue
            r = out.setdefault(d, {'coinUsd': 0.0, 'ownUsd': None, 'est': False, 'by': {}})
            r['coinUsd'] += v * p
            r['by'][m] = v * p
            r['est'] = r['est'] or use != d
    for d, v in h['own'].items():
        if d in out:
            out[d]['ownUsd'] = v
    return out


def mult(mcap, rev, days):
    return round(mcap / (rev * (52 if days == 7 else 365 / days)), 3) if mcap and rev and rev > 0 else None


def build(stats, coins, now, mcap=None, dex_vol=None, errors=None, notes=None, hist=None):
    """Pure: everything the dev page shows, from the two Rings responses. mcap = {'usd', 'price', 'source'} or None."""
    errors, notes, checks = list(errors or []), list(notes or []), []
    today = now.strftime('%Y-%m-%d')
    rows = daily_rows(stats)
    hd = hist_days(hist) if hist else {}
    for r in rows:
        x = hd.get(r['d'])
        if x and r['d'] < today:
            r['coinVolumeUsd'] = round(x['coinUsd'], 2)
            r['ownTokenVolUsd'] = x['ownUsd']
            r['volumeUsd'] = round(x['coinUsd'] + (x['ownUsd'] or 0), 2)       # the pad's coins plus $RINGS itself, once its daily figure is saved
            r['estimate'] = x['est']
    full = [r for r in rows if r['d'] < today]
    tot = stats.get('totals') or {}
    out = {'generatedAt': now.isoformat(), 'pad': 'rings', 'name': 'Rings', 'chain': 'Solana', 'errors': errors, 'notes': notes, 'checks': checks,
           'source': 'api.rings.run/v1/stats and /v1/coins', 'scanComplete': True, 'coveredFrom': rows[0]['d'] if rows else None,
           'daily': full, 'revenueBasis': 'burned + locked liquidity (holder and creator payouts left out)',
           'tradesIndexed': 0, 'tokensIndexed': len(coins.get('coins') or []), 'quoteSources': {}}
    for n in (7, 14, 30):
        out[f'w{n}'] = window(rows, today, n)
    t = next((r for r in rows if r['d'] == today), None)
    out['today'] = {'d': today, 'volumeUsd': None, 'revenueUsd': t['revenueUsd'], 'reportedUsd': t['reportedUsd']} if t else None

    # Rings' buckets should add up to what it calls revenue
    w7 = out['w7']
    if w7:
        parts = w7['burnedUsd'] + w7['lpUsd'] + w7['holdersUsd'] + w7['creatorsUsd'] + w7['coinBurnsUsd']
        off = parts / w7['feesUsd'] - 1 if w7['feesUsd'] else None
        checks.append({'check': 'Buckets add up to reported revenue (7d)', 'status': 'ok' if off is not None and abs(off) <= .1 else 'warn',
                       'detail': f"burned ${w7['burnedUsd']:,.0f} + liquidity ${w7['lpUsd']:,.0f} + holders ${w7['holdersUsd']:,.0f} + creators ${w7['creatorsUsd']:,.0f} + coin burns ${w7['coinBurnsUsd']:,.0f}"
                                 f" = ${parts:,.0f} against ${w7['feesUsd']:,.0f} reported" + (f' ({off * 100:+.1f}%). Payouts run a few hours behind the trades.' if off is not None else '.')})
        checks.append({'check': 'Who the holder payouts go to', 'status': 'info',
                       'detail': f"Each coin's record carries its own fee split between holders, creator, burn and \"flywheel\" (the $RINGS buyback). So the ${w7['holdersUsd']:,.0f} to \"holders\" this week"
                                 ' is read as going to holders of the launched coins, not to $RINGS holders, and is left out of revenue.'})
    else:
        checks.append({'check': 'Seven full days of data', 'status': 'bad', 'detail': 'Rings did not report every one of the last 7 days.'})

    # volume: only a 24h figure per coin exists
    crows, by_pair, unpriced = coin_rows(coins)
    pad24 = round(sum(by_pair.values()), 2)
    out['pad24'], out['volumeByPair24h'] = pad24, {k: round(v, 2) for k, v in sorted(by_pair.items(), key=lambda kv: -kv[1])}
    out['coinsTraded24h'] = len(crows)
    px = coins.get('pairUsd') or {}
    mints = {c.get('pair'): c.get('pairMint') for c in coins.get('coins') or [] if c.get('pair')}
    for pair in list(by_pair) + list(unpriced):
        out['quoteSources'][mints.get(pair) or pair] = {'symbol': pair, 'source': f"Rings' own price (${float(px[pair]):,.6g})" if px.get(pair) else None, 'estimate': False}
    if unpriced:
        checks.append({'check': 'Every pair asset has a price', 'status': 'warn', 'detail': 'No price for: ' + ', '.join(sorted(unpriced)) + '. Their volume is not counted.'})
    fee = num(coins.get('feeBps')) / 10000
    out['feePct'] = fee * 100
    last = full[-1] if full else None
    if pad24 and last and fee:
        take = last['reportedUsd'] / pad24
        ok = take <= .045                       # the fee tops out at 4.5% where a creator added one
        checks.append({'check': 'Revenue is explained by coin volume', 'status': 'ok' if ok else 'warn',
                       'detail': f"Coins traded ${pad24:,.0f} in the last 24h. The fee is {fee * 100:.1f}% on the curve and 1% after a coin graduates, so ${pad24 * .01:,.0f} to ${pad24 * fee:,.0f} of fees. Rings reported ${last['reportedUsd']:,.0f} for {last['d']}"
                                 f" ({take * 100:.2f}% of volume). The two windows are not the same 24 hours." + ('' if ok else ' Revenue is higher than the largest possible fee on this volume.')})
        out['impliedTakePct'] = round(take * 100, 3)
    if pad24:
        own = by_pair.get('RINGS', 0) / pad24
        listed = any((c.get('mint') or '') == RINGS for c in coins.get('coins') or [])
        out['ringsPairedPct24h'] = round(own * 100, 2)
        ownv = (mcap or {}).get('volume24hUsd')
        out['ownTokenOutsideVol24h'] = ownv
        out['ownTokenPct24h'] = round(ownv / (ownv + pad24) * 100, 2) if ownv else None
        out['ecosystemVol24h'] = round(ownv + pad24, 2) if ownv else None
        checks.append({'check': '$RINGS share of the pad', 'status': 'warn',
                       'detail': f'Not fully measurable. Coins quoted in $RINGS were {own * 100:.1f}% of 24h coin volume (a floor). '
                                 + ('$RINGS is itself a launched coin here. ' if listed else '$RINGS is not in the pad\'s coin list; ')
                                 + (f'it traded ${ownv:,.0f} in 24h on its own pools, {ownv / (ownv + pad24) * 100:.0f}% of coins plus $RINGS combined. ' if ownv else '')
                                 + 'Rings locks liquidity in the main $RINGS pool (2% fee), and it does not publish whether fees from that pool are in its revenue.'})
        if crows:
            top = crows[0]
            share = top['volume24hUsd'] / pad24
            checks.append({'check': 'Volume concentration', 'status': 'warn' if share > 1 / 3 else 'ok',
                           'detail': f"{top['symbol']} is {share * 100:.0f}% of 24h volume (${top['volume24hUsd']:,.0f} of ${pad24:,.0f}). {len(crows)} coins traded."})
    streams = {s.get('key'): s for s in stats.get('streams') or []}
    l7 = sum(num(s.get('last7')) for s in streams.values())
    if l7:
        checks.append({'check': 'Where revenue comes from', 'status': 'info',
                       'detail': 'Last 7 days by product: ' + ', '.join(f"{k} ${num(s.get('last7')):,.0f}" for k, s in streams.items()) + '.'})

    # market cap
    burned = num(tot.get('burnedRings'))
    out['burn'] = {'burnedTokens': round(burned, 2), 'pct': round(burned / INITIAL_SUPPLY * 100, 2), 'burnedUsd': round(num(tot.get('burned')), 2)}
    out['holderWallets'] = tot.get('holderWallets')
    out['mcap'] = mcap or {'usd': None, 'source': 'no price'}
    m = (mcap or {}).get('usd')
    rpx = px.get('RINGS')
    if m and rpx and burned:
        alt = float(rpx) * (INITIAL_SUPPLY - burned)
        off = m / alt - 1
        checks.append({'check': 'Market cap, two ways', 'status': 'ok' if abs(off) <= .1 else 'warn',
                       'detail': f"{mcap.get('source')}: ${m:,.0f}. Rings' price x (1B minus {burned / 1e6:.1f}M burned): ${alt:,.0f} ({off * 100:+.1f}%)."})
    out['multiple7'] = mult(m, w7 and w7['revenueUsd'], 7)
    out['multiple14'] = mult(m, out['w14'] and out['w14']['revenueUsd'], 14)
    out['multiple7WithHolders'] = mult(m, w7 and w7['withHoldersUsd'], 7)
    out['multiple7Reported'] = mult(m, w7 and w7['feesUsd'], 7)
    if w7 and out['w14']:
        prev = out['w14']['feesUsd'] - w7['feesUsd']
        if prev > 0:
            ch = w7['feesUsd'] / prev
            checks.append({'check': 'Week over week', 'status': 'warn' if ch > 3 or ch < 1 / 3 else 'info',
                           'detail': f"Reported revenue ${w7['feesUsd']:,.0f} this week against ${prev:,.0f} the week before ({ch:.1f}x). A multiple from one week moves a lot."})

    if hd and last and hd.get(last['d']):
        v = hd[last['d']]['coinUsd']
        take = last['reportedUsd'] / v if v else None
        if take is not None:
            checks.append({'check': 'Revenue against the same day\'s coin volume', 'status': 'ok' if .004 <= take <= .045 else 'warn',
                           'detail': f"{last['d']}: coins traded ${v:,.0f} (daily candles of every coin), Rings reported ${last['reportedUsd']:,.0f}. That is {take * 100:.2f}% of volume; the fee is 1% to 1.5%, up to 4.5% with a creator fee."})
    if hist:
        st = hist.get('state') or {}
        saved = sorted(d for d in hd if d < today)
        checks.append({'check': 'Daily history being saved', 'status': 'ok' if not st.get('left') and not st.get('failed') else 'warn',
                       'detail': f"{len(saved)} days of coin volume on file ({saved[0] if saved else 'none'} to {saved[-1] if saved else 'none'}) across {st.get('coins', 0)} coins; "
                                 f"{len(hist['own'])} days of $RINGS' own volume; {len(hist['px'])} days of prices. This run read {st.get('read', 0)} coins, {st.get('failed', 0)} failed, {st.get('left', 0)} still to read."})
        wk = [(now.date() - dt.timedelta(days=i + 1)).isoformat() for i in range(7)]
        sym = {c.get('mint'): c for c in coins.get('coins') or []}
        tot = {}
        for d in wk:
            for m, u in (hd.get(d) or {}).get('by', {}).items():
                tot[m] = tot.get(m, 0) + u
        v24 = {r['address']: r['volume24hUsd'] for r in crows}
        out['weekCoins'] = [{'address': m, 'symbol': (sym.get(m) or {}).get('symbol') or '', 'name': (sym.get(m) or {}).get('name') or '',
                             'volume7dUsd': round(u, 2), 'volume24hUsd': v24.get(m, 0)} for m, u in sorted(tot.items(), key=lambda kv: -kv[1])[:10]]
        out['pad7'] = round(sum(tot.values()), 2) if all(d in hd for d in wk) else None
        for r in crows:
            r['volume7dUsd'] = round(tot[r['address']], 2) if r['address'] in tot else None
    for r in crows[:12]:
        r['dexscreener24hUsd'] = (dex_vol or {}).get(r['address'])
    out['topCoins'] = crows[:12]
    x = lambda v: f'{v:.2f}x' if v else 'n/a'
    d = lambda v: f'${v:,.0f}' if v is not None else 'n/a'
    out['extraCards'] = [['24H COIN VOLUME', d(pad24)], ['COINS TRADED 24H', str(len(crows))], ['MULTIPLE ON TOTAL FEES', x(out['multiple7Reported'])],
                         ['7D WITH HOLDER PAYOUTS', d(w7 and w7['withHoldersUsd'])], ['MULTIPLE WITH HOLDERS', x(out['multiple7WithHolders'])],
                         ['$RINGS 24H VOLUME', d(out.get('ownTokenOutsideVol24h'))], ['$RINGS SHARE OF ECOSYSTEM', f"{out['ownTokenPct24h']:.1f}%" if out.get('ownTokenPct24h') is not None else 'n/a'],
                         ['RINGS BURNED', f"{burned / 1e6:.1f}M ({burned / INITIAL_SUPPLY * 100:.1f}%)"]]
    out['keepsPct7'] = round(w7['revenueUsd'] / w7['feesUsd'] * 100, 2) if w7 and w7['feesUsd'] else None
    notes.append('Daily volume = every coin\'s daily candle from Rings\' API, priced with the pair prices saved that day (days before saving began use the first saved prices and are marked est.).'
                 if hist else 'Daily volume is not published as one figure. Only a rolling 24h figure per coin exists, so the volume columns are empty.')
    notes.append('"Total fees" in the daily table is what Rings reports as revenue. "Revenue" is burned + locked liquidity only.')
    return out


def rings_mcap(notes):
    """Market cap from the deepest $RINGS pool on DexScreener."""
    try:
        pairs = [p for p in collect.get(f'https://api.dexscreener.com/tokens/v1/solana/{RINGS}') or [] if (p.get('baseToken') or {}).get('address') == RINGS]
        if pairs:
            p = max(pairs, key=lambda q: ((q.get('liquidity') or {}).get('usd') or 0))
            if p.get('marketCap'):
                return {'usd': float(p['marketCap']), 'price': float(p.get('priceUsd') or 0), 'source': 'DexScreener', 'pool': p.get('pairAddress'),
                        'volume24hUsd': round(sum(((q.get('volume') or {}).get('h24') or 0) for q in pairs), 2)}
        notes.append('dexscreener market cap: no pool found')
    except Exception as e:  # noqa: BLE001
        notes.append(f'dexscreener market cap: {str(e)[:100]}')
    return None


LOGO = os.path.join(ROOT, 'site', 'assets', 'logo_rings.png')


def save_logo(notes):
    """The token's own logo from DexScreener, for the preview page. Keeps the file already there when the fetch fails."""
    try:
        for p in collect.get(f'https://api.dexscreener.com/tokens/v1/solana/{RINGS}') or []:
            url = ((p.get('info') or {}).get('imageUrl') or '') if (p.get('baseToken') or {}).get('address') == RINGS else ''
            if url.startswith('https://'):
                got = collect.fetch_bytes(url, 400_000, 'image/*')
                data = got[1] if isinstance(got, tuple) else got
                if data and len(data) > 500:
                    with open(LOGO, 'wb') as f:
                        f.write(data)
                    return
    except Exception as e:  # noqa: BLE001
        notes.append(f'logo: {str(e)[:80]}')


def dex_volumes(addrs, notes):
    out = {}
    try:
        for i in range(0, len(addrs), 30):
            for p in collect.get('https://api.dexscreener.com/tokens/v1/solana/' + ','.join(addrs[i:i + 30])) or []:
                a = (p.get('baseToken') or {}).get('address')
                v = (p.get('volume') or {}).get('h24')
                if a in addrs and v is not None:      # DexScreener lists some hSOL pools with trade counts but no dollar volume: that is "no figure", not zero
                    out[a] = round(out.get(a, 0) + v, 2)
    except Exception as e:  # noqa: BLE001
        notes.append(f'dexscreener top coins: {str(e)[:100]}')
    return out


def main():
    now = dt.datetime.now(UTC)
    errors, notes = [], []
    try:
        stats, coins = collect.get(API + '/stats'), collect.get(API + '/coins')
    except Exception as e:  # noqa: BLE001
        print('Rings API failed, keeping the previous file:', str(e)[:200])
        return 0
    mcap = rings_mcap(notes)
    save_logo(notes)
    top, _, _ = coin_rows(coins)
    hist = update_hist(load_hist(), coins, now, (mcap or {}).get('volume24hUsd'))
    tmp = HIST + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(hist, f, separators=(',', ':'))
    os.replace(tmp, HIST)
    out = build(stats, coins, now, mcap, dex_volumes([r['address'] for r in top[:12]], notes), errors, notes, hist)
    tmp = OUT + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(out, f, separators=(',', ':'))
    os.replace(tmp, OUT)
    w = out['w7'] or {}
    print(f"Rings: 7d revenue ${w.get('revenueUsd')}, reported ${w.get('feesUsd')}, 24h volume ${out['pad24']}, multiple {out['multiple7']}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
