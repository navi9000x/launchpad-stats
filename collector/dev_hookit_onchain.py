#!/usr/bin/env python3
"""Dev-only: measure HOOKIT's fee flows on-chain (Ink) with Alchemy, to check the 0.4% revenue model.

Reads every transfer INTO HOOKIT's fee contracts over the last 7 complete UTC days
(alchemy_getAssetTransfers: native ETH incl. internal calls, plus ERC-20s), prices them with the
same daily prices dev_hookit.py uses, and adds the result to site/data/dev.json under "onchain".

Recipients (addresses from hookit.fun/docs):
  ProtocolRevenueDistributor  - protocol's 30% of the 1% base fee (expected 0.3% of volume)
  HktBuybackBurner            - $HKT buyback-and-burn executor
  HolderAirdropVaultV3        - $HKT holders' 10% (paid as the launched token)
  FeeEscrowV3                 - creators' 60% (expected 0.6% of volume; sanity check of the split)
  HKT creator wallet          - creator share of $HKT's own pool (platform token)

The Alchemy key is read from ALCHEMY_API_KEY and never printed or written: errors are scrubbed.
"""
import json, os, sys, time, datetime as dt, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEV = os.path.join(ROOT, 'site', 'data', 'dev.json')
PRICES = os.path.join(ROOT, 'site', 'data', 'dev_prices.json')
KEY = os.environ.get('ALCHEMY_API_KEY', '').strip()
URL = f'https://ink-mainnet.g.alchemy.com/v2/{KEY}'
UTC = dt.timezone.utc
ZERO = '0x0000000000000000000000000000000000000000'
WETH = '0x4200000000000000000000000000000000000006'
RECIPIENTS = {
    'protocolDistributor': '0xaf9AA3268aa4fCc2a71cE82a24cf717b9E8746E0',
    'hktBuybackBurner': '0xdc0ee353f7e3c13f4f100ddf902c1Ec82C165e83',
    'holderAirdropVault': '0xa340403173Fd30b204F1AE6f649A626a09830C0c',
    'creatorFeeEscrow': '0xC099bD7D9Cb55A41A04bfD232394895694318fc0',
    'hktCreator': '0x93A00F2977E82ff72B487820E50ECf5c7A99e855',
}
INTERNAL = {a.lower() for a in RECIPIENTS.values()}


def scrub(s):
    s = str(s)
    return s.replace(KEY, '***') if KEY else s


def rpc(method, params):
    body = json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params}).encode()
    last = None
    for i in range(4):
        try:
            req = urllib.request.Request(URL, data=body, headers={'Content-Type': 'application/json'})
            with urllib.request.urlopen(req, timeout=60) as r:
                o = json.loads(r.read().decode())
            if 'error' in o:
                raise RuntimeError(o['error'].get('message', 'rpc error'))
            return o['result']
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(2 * (i + 1))
    raise RuntimeError(scrub(f'{method}: {last}'))


def transfers(to, from_block, cats):
    out, page = [], None
    for _ in range(60):
        p = {'fromBlock': hex(from_block), 'toBlock': 'latest', 'toAddress': to, 'category': cats,
             'withMetadata': True, 'excludeZeroValue': True, 'maxCount': '0x3e8'}
        if page:
            p['pageKey'] = page
        r = rpc('alchemy_getAssetTransfers', [p])
        out += r.get('transfers') or []
        page = r.get('pageKey')
        if not page:
            break
    return out


def px(closes, d):
    t = dt.date.fromisoformat(d)
    for i in range(0, 8):
        k = (t - dt.timedelta(days=i)).isoformat()
        if k in closes:
            return closes[k]
    return None


def main():
    if not KEY:
        print('onchain: no ALCHEMY_API_KEY, skipped')
        return
    dev = json.load(open(DEV))
    prices = json.load(open(PRICES)) if os.path.exists(PRICES) else {}
    now = dt.datetime.now(UTC)
    today = now.date()
    start = today - dt.timedelta(days=7)          # 7 complete days: start .. today-1
    res = {'window': {'start': start.isoformat(), 'end': (today - dt.timedelta(days=1)).isoformat()}, 'recipients': {}, 'errors': []}
    try:
        head = int(rpc('eth_blockNumber', []), 16)
        hb = rpc('eth_getBlockByNumber', [hex(head), False])
        # Ink makes ~1 block/s; step back far enough, then filter by timestamp
        span = int((now - dt.datetime.combine(start, dt.time(), UTC)).total_seconds() * 1.15) + 3600
        from_block = max(head - span, 0)
        res['blocks'] = {'from': from_block, 'head': head, 'headTime': int(hb['timestamp'], 16)}
    except Exception as e:  # noqa: BLE001
        res['errors'].append(scrub(e))
        dev['onchain'] = res
        json.dump(dev, open(DEV, 'w'), separators=(',', ':'))
        print('onchain: failed at block lookup')
        return
    for name, addr in RECIPIENTS.items():
        rows = None
        for cats in (['external', 'internal', 'erc20'], ['external', 'erc20']):
            try:
                rows = transfers(addr, from_block, cats)
                res.setdefault('categories', {})[name] = cats
                break
            except Exception as e:  # noqa: BLE001
                res['errors'].append(scrub(f'{name} {cats}: {e}'))
        if rows is None:
            continue
        agg, n, skipped_internal = {}, 0, 0
        for t in rows:
            ts = (t.get('metadata') or {}).get('blockTimestamp') or ''
            d = ts[:10]
            if not (res['window']['start'] <= d <= res['window']['end']):
                continue
            if (t.get('from') or '').lower() in INTERNAL:
                skipped_internal += 1          # moves between HOOKIT's own fee contracts: don't double count
                continue
            asset = ((t.get('rawContract') or {}).get('address') or ZERO).lower()
            if t.get('category') in ('external', 'internal'):
                asset = ZERO
            v = float(t.get('value') or 0)
            a = agg.setdefault(asset, {'symbol': t.get('asset'), 'units': 0.0, 'usd': 0.0, 'unpriced': 0.0, 'count': 0})
            a['units'] += v
            a['count'] += 1
            c = (prices.get(asset) or prices.get(WETH if asset == ZERO else asset) or {}).get('closes') or {}
            p = px(c, d)
            if p is None:
                a['unpriced'] += v
            else:
                a['usd'] += v * p
            n += 1
        res['recipients'][name] = {'address': addr, 'transfers': n, 'skippedInternal': skipped_internal,
                                   'usd': round(sum(a['usd'] for a in agg.values()), 2),
                                   'byAsset': sorted(({'asset': k, **{x: (round(y, 6) if isinstance(y, float) else y) for x, y in a.items()}}
                                                      for k, a in agg.items()), key=lambda r: -r['usd'])[:12]}
    # compare with the fee model, same 7 days
    days = {r['d']: r for r in dev.get('daily') or []}
    vol = sum(days[d]['volumeUsd'] for d in days if res['window']['start'] <= d <= res['window']['end'])
    res['modelVolumeUsd'] = round(vol, 2)
    R = res['recipients']
    def rate(k):
        return round(R[k]['usd'] / vol * 100, 4) if vol and k in R else None
    res['impliedPctOfVolume'] = {k: rate(k) for k in R}
    dev['onchain'] = res
    if vol and 'protocolDistributor' in R and 'creatorFeeEscrow' in R:
        dev.setdefault('checks', []).append({'check': 'On-chain fee flows', 'status': 'info',
            'detail': f"Last 7 days on-chain: protocol distributor ${R['protocolDistributor']['usd']:,.0f} ({rate('protocolDistributor')}% of volume, model 0.30%), "
                      f"creator escrow ${R['creatorFeeEscrow']['usd']:,.0f} ({rate('creatorFeeEscrow')}%, model 0.60%), "
                      f"buyback burner ${R.get('hktBuybackBurner', {}).get('usd', 0):,.0f}, HKT creator ${R.get('hktCreator', {}).get('usd', 0):,.0f}."})
    json.dump(dev, open(DEV, 'w'), separators=(',', ':'))
    print('onchain:', json.dumps({k: (v['usd'], v['transfers']) for k, v in R.items()}), 'vol', round(vol), 'errors', len(res['errors']))


if __name__ == '__main__':
    main()
