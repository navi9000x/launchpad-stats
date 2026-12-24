#!/usr/bin/env python3
"""Temporary dev probe: prints what data sources answer from the runner. No secrets are printed."""
import json, os, re, urllib.request
KEY = os.environ.get('ALCHEMY_API_KEY', '').strip()
UA = {'User-Agent': 'Mozilla/5.0 (launchpad-stats dev probe)', 'Accept': '*/*'}
def scrub(s): return str(s).replace(KEY, '***') if KEY else str(s)
def get(url, data=None, n=700, raw=False):
    try:
        h = dict(UA)
        if data is not None: h['Content-Type'] = 'application/json'
        req = urllib.request.Request(url, data=json.dumps(data).encode() if data is not None else None, headers=h)
        with urllib.request.urlopen(req, timeout=40) as r:
            b = r.read().decode('utf-8', 'replace')
        if raw: return b
        print('OK ', scrub(url)[:110], '|', scrub(b[:n]).replace('\n', ' '))
        return b
    except urllib.error.HTTPError as e:
        print('ERR', scrub(url)[:110], e.code, scrub(e.read().decode('utf-8', 'replace')[:300]).replace('\n', ' '))
    except Exception as e:
        print('ERR', scrub(url)[:110], scrub(e))
    return None
def rpc(url, m, p): return get(url, {'jsonrpc': '2.0', 'id': 1, 'method': m, 'params': p})
print('key length', len(KEY), 'has whitespace', KEY != KEY.strip() or ' ' in KEY)
for net in ('ink-mainnet', 'base-mainnet', 'eth-mainnet'):
    rpc(f'https://{net}.g.alchemy.com/v2/{KEY}', 'eth_blockNumber', [])
# Ink public sources
rpc('https://rpc-gel.inkonchain.com', 'eth_blockNumber', [])
D = '0xaf9AA3268aa4fCc2a71cE82a24cf717b9E8746E0'
get(f'https://explorer.inkonchain.com/api/v2/addresses/{D}')
get(f'https://explorer.inkonchain.com/api/v2/addresses/{D}/internal-transactions?filter=to')
get(f'https://explorer.inkonchain.com/api/v2/addresses/{D}/token-transfers?filter=to')
get(f'https://explorer.inkonchain.com/api/v2/addresses/{D}/transactions?filter=to')
# Quadra site: find its API routes
for host in ('https://quadracomputer.xyz', 'https://www.quadracomputer.xyz'):
    html = get(host + '/', raw=True)
    if not html: print('no html', host); continue
    srcs = sorted(set(re.findall(r'["\'(]([^"\'()\s]+\.js)[^"\']*["\')]', html)))
    print('scripts', len(srcs))
    apis, addrs = set(), set()
    for s in srcs[:80]:
        u = s if s.startswith('http') else host + (s if s.startswith('/') else '/' + s)
        js = get(u, raw=True) or ''
        apis |= set(re.findall(r'["\'`](/api/[A-Za-z0-9_\-/\[\]\.]+)', js))
        addrs |= set(re.findall(r'(\w{0,24})["\']?\s*[:=]\s*["\'](0x[a-fA-F0-9]{40})["\']', js))
    print('API', sorted(apis))
    print('ADDR', sorted(addrs)[:80])
    break
for p in ('/api/coins', '/api/launches', '/api/stats', '/api/tokens', '/api/feed', '/api/fees', '/api/volume', '/api/launchpad', '/sitemap.xml', '/llms.txt', '/api/openapi.json'):
    get('https://quadracomputer.xyz' + p)
# Base logs
F3 = '0x006Da367654a487bb277fe25ff54f0fE0f741377'
get(f'https://base.blockscout.com/api/v2/addresses/{F3}/logs', n=1500)
get(f'https://base.blockscout.com/api/v2/addresses/{F3}')
b = rpc('https://mainnet.base.org', 'eth_blockNumber', [])
if b:
    head = int(json.loads(b)['result'], 16)
    rpc('https://mainnet.base.org', 'eth_getLogs', [{'address': F3, 'fromBlock': hex(head - 9000), 'toBlock': hex(head)}])
    rpc(f'https://base-mainnet.g.alchemy.com/v2/{KEY}', 'eth_getLogs', [{'address': F3, 'fromBlock': hex(head - 200000), 'toBlock': hex(head)}])
get('https://api.llama.fi/protocol/quadra', n=400)
get('https://api.geckoterminal.com/api/v2/networks/base/tokens/0xb200000000000000000000bdb78b7b145fb15d7f/pools?page=1', n=600)
