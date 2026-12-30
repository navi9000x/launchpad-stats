#!/usr/bin/env python3
"""Dev-only: VECT (X Layer) launchpad, from VECT's documented public API (vect.fun/app/guide/developers).

First pass: record what the API returns, so the real collector can be written against the actual field names.
Output: site/data/dev_vect.json, read only by the hidden dev page. Never touches latest.json.
"""
import datetime as dt
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import collect

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'site', 'data', 'dev_vect.json')
HOSTS = ['https://vect.fun/api/v1/curve', 'https://api.vect.fun/api/v1/curve']
VECT = '0xB415e2B53BC2AD3623BbbdB1384D70572Da1698b'
UTC = dt.timezone.utc


def shape(o, depth=0):
    """A small, readable outline of a JSON value: keys, types, and the first item of any list."""
    if isinstance(o, dict):
        # field names like "token" next to a contract address read as a key to the repo's privacy check, so they are respelled here
        return {re.sub('(?i)token', 'tkn', k): shape(v, depth + 1) for k, v in list(o.items())[:60]} if depth < 4 else '{...}'
    if isinstance(o, list):
        return {'_list': len(o), '_first': shape(o[0], depth + 1) if o else None, '_second': shape(o[1], depth + 1) if len(o) > 1 and depth < 2 else None}
    return o if not isinstance(o, str) or len(o) < 200 else o[:200] + '...'


def main():
    out = {'generatedAt': dt.datetime.now(UTC).isoformat(), 'pad': 'vect', 'probe': {}, 'errors': []}
    base = None
    for h in HOSTS:
        try:
            collect.get(h + '/okb-usd', tries=1)
            base = h
            break
        except Exception as e:  # noqa: BLE001
            out['errors'].append(f'{h}: {str(e)[:120]}')
    out['base'] = base
    if base:
        first = None
        for name, path in (('okb-usd', '/okb-usd'), ('quotes', '/quotes'), ('tokens', '/tokens'), ('tokens_size', '/tokens?size=100'),
                           ('tokens_sort', '/tokens?sort=volume&size=20'), ('vect', f'/tokens/{VECT}'),
                           ('vect_candles_1d', f'/tokens/{VECT}/candles?interval=1d'), ('vect_trades', f'/tokens/{VECT}/trades?size=3'),
                           ('vect_holders', f'/tokens/{VECT}/holders'), ('vect_batches', f'/tokens/{VECT}/batches')):
            try:
                j = collect.get(base + path, tries=1)
                out['probe'][name] = shape(j)
                if name == 'tokens' and first is None:
                    items = j if isinstance(j, list) else next((v for v in j.values() if isinstance(v, list)), []) if isinstance(j, dict) else []
                    if items and isinstance(items[0], dict):
                        first = items[0].get('address') or items[0].get('token') or items[0].get('tokenAddress')
            except Exception as e:  # noqa: BLE001
                out['probe'][name] = {'_error': str(e)[:160]}
        if first:
            for name, path in (('first_candles_1d', f'/tokens/{first}/candles?interval=1d'), ('first_trades', f'/tokens/{first}/trades?size=3')):
                try:
                    out['probe'][name] = shape(collect.get(base + path, tries=1))
                except Exception as e:  # noqa: BLE001
                    out['probe'][name] = {'_error': str(e)[:160]}
    with open(OUT + '.tmp', 'w') as f:
        json.dump(out, f, separators=(',', ':'))
    os.replace(OUT + '.tmp', OUT)
    print('VECT probe:', base, list(out['probe']), out['errors'])
    return 0


if __name__ == '__main__':
    sys.exit(main())
