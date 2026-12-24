#!/usr/bin/env python3
"""Temporary dev probe 2. Prints public data only."""
import json, re, urllib.request
UA = {'User-Agent': 'Mozilla/5.0 (launchpad-stats dev probe)', 'Accept': '*/*'}
def get(url, data=None, n=700, raw=False, method=None):
    try:
        h = dict(UA)
        if data is not None: h['Content-Type'] = 'application/json'
        req = urllib.request.Request(url, data=json.dumps(data).encode() if data is not None else None, headers=h, method=method)
        with urllib.request.urlopen(req, timeout=40) as r:
            b = r.read().decode('utf-8', 'replace')
        if raw: return b
        print('OK ', url[:120], '|', b[:n].replace('\n', ' '))
        return b
    except urllib.error.HTTPError as e:
        print('ERR', url[:120], e.code, e.read().decode('utf-8', 'replace')[:200].replace('\n', ' '))
    except Exception as e:
        print('ERR', url[:120], e)
    return None
def rpc(url, m, p, n=500): return get(url, {'jsonrpc': '2.0', 'id': 1, 'method': m, 'params': p}, n=n)
X = 'https://explorer.inkonchain.com/api'
C = {'dist': '0xaf9AA3268aa4fCc2a71cE82a24cf717b9E8746E0', 'burner': '0xdc0ee353f7e3c13f4f100ddf902c1Ec82C165e83', 'hookC': '0x8a29B2c508007707bbFF1814386AA968bbeCbFff',
     'escrow': '0xC099bD7D9Cb55A41A04bfD232394895694318fc0', 'vault': '0xa340403173Fd30b204F1AE6f649A626a09830C0c'}
for k, a in C.items():
    b = get(f'{X}/v2/smart-contracts/{a}', raw=True)
    try:
        o = json.loads(b); abi = o.get('abi') or []
        print('ABI', k, o.get('name'), '| views:', [f"{f['name']}({','.join(i['type'] for i in f['inputs'])})->{','.join(x['type'] for x in f['outputs'])}" for f in abi if f.get('type') == 'function' and f.get('stateMutability') in ('view', 'pure')])
        print('   events:', [f"{f['name']}({','.join(('*' if i.get('indexed') else '') + i['type'] + ' ' + i['name'] for i in f['inputs'])})" for f in abi if f.get('type') == 'event'])
        print('   writes:', [f['name'] for f in abi if f.get('type') == 'function' and f.get('stateMutability') not in ('view', 'pure')])
    except Exception as e:
        print('ABI', k, 'failed', e)
    get(f'{X}/v2/addresses/{a}/counters', n=300)
b = get(f"{X}/v2/addresses/{C['dist']}/internal-transactions?filter=to", raw=True)
try:
    o = json.loads(b); print('internal n', len(o['items']), 'next', o.get('next_page_params'))
    for it in o['items'][:6]: print('  ', it['timestamp'], it['from']['name'], it['value'], it.get('type'), it.get('transaction_hash'))
except Exception as e: print('int fail', e)
b = get(f"{X}/v2/addresses/{C['dist']}/token-transfers?filter=to", raw=True)
try:
    o = json.loads(b); print('tt n', len(o['items']), 'next', o.get('next_page_params'))
    for it in o['items'][:6]: print('  ', it['timestamp'], it['from'].get('name'), it['token'].get('symbol'), it['total'].get('value'), it['total'].get('decimals'))
except Exception as e: print('tt fail', e)
get(f"{X}?module=account&action=txlistinternal&address={C['dist']}&startblock=64000000&endblock=99999999&page=1&offset=5&sort=desc", n=900)
get(f"{X}?module=logs&action=getLogs&address={C['dist']}&fromBlock=64600000&toBlock=latest", n=1200)
get(f"{X}/v2/addresses/{C['dist']}/logs", n=1800)
# Quadra
t = get('https://quadracomputer.xyz/llms.txt', raw=True) or ''
print('LLMS', len(t)); print(t[:14000])
for p in ('/api/launchpad', '/api/charts', '/api/flow', '/api/usage', '/api/weekend/scorecard', '/api/weekend/live', '/api/projects', '/api/stocks'):
    get('https://quadracomputer.xyz' + p, n=1500)
html = get('https://quadracomputer.xyz/', raw=True) or ''
for s in sorted(set(re.findall(r'["\'(]([^"\'()\s]+\.js)[^"\']*["\')]', html)))[:3]:
    js = get('https://quadracomputer.xyz' + s, raw=True) or ''
    for key in ('/api/launchpad', '/api/charts', '/api/flow', 'feeRouter', 'FeeRouter', 'furnace', 'Furnace', 'treasury', 'backstop', 'factoryV3', 'getLogs', 'subgraph', 'goldsky', 'ponder', 'envio', 'thegraph'):
        for m in list(re.finditer(re.escape(key), js))[:3]:
            print('JS', key, '::', js[max(0, m.start() - 160):m.start() + 260].replace('\n', ' '))
F3 = '0x006Da367654a487bb277fe25ff54f0fE0f741377'
for u in ('https://base-rpc.publicnode.com', 'https://base.llamarpc.com', 'https://1rpc.io/base', 'https://base.drpc.org', 'https://base.meowrpc.com', 'https://mainnet.base.org'):
    b = get(u, {'jsonrpc': '2.0', 'id': 1, 'method': 'eth_blockNumber', 'params': []}, raw=True)
    if not b: continue
    try: head = int(json.loads(b)['result'], 16)
    except Exception as e: print('bad', u, b[:100]); continue
    for span in (2000, 10000, 50000):
        rpc(u, 'eth_getLogs', [{'address': F3, 'fromBlock': hex(head - span), 'toBlock': hex(head)}], n=260)
get(f'https://api.routescan.io/v2/network/mainnet/evm/8453/etherscan/api?module=logs&action=getLogs&address={F3}&fromBlock=0&toBlock=latest&page=1&offset=5', n=1500)
get(f'https://base.blockscout.com/api/v2/addresses/{F3}/logs', n=1500)
get(f'https://base.blockscout.com/api/v2/smart-contracts/{F3}', n=200)
get('https://api.llama.fi/summary/fees/quadra', n=500)
