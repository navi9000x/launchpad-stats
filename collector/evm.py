#!/usr/bin/env python3
"""Small EVM helpers for the dev collectors: keccak, JSON-RPC over several public endpoints,
eth_getLogs that shrinks its block range when a node refuses, and block <-> time on constant-block-time chains.
No keys are used here."""
import json, time, urllib.request

UA = 'Mozilla/5.0 (launchpad-stats; github.com/navi9000x/launchpad-stats)'

# ---------------------------------------------------------------- keccak-256 (pure Python; hashlib's sha3 is not keccak)
_RC = [0x1, 0x8082, 0x800000000000808A, 0x8000000080008000, 0x808B, 0x80000001, 0x8000000080008081, 0x8000000000008009,
       0x8A, 0x88, 0x80008009, 0x8000000A, 0x8000808B, 0x800000000000008B, 0x8000000000008089, 0x8000000000008003,
       0x8000000000008002, 0x8000000000000080, 0x800A, 0x800000008000000A, 0x8000000080008081, 0x8000000000008080,
       0x80000001, 0x8000000080008008]
_ROT = [[0, 36, 3, 41, 18], [1, 44, 10, 45, 2], [62, 6, 43, 15, 61], [28, 55, 25, 21, 56], [27, 20, 39, 8, 14]]
_M = (1 << 64) - 1


def _f(s):
    for rc in _RC:
        c = [s[x][0] ^ s[x][1] ^ s[x][2] ^ s[x][3] ^ s[x][4] for x in range(5)]
        d = [c[(x - 1) % 5] ^ (((c[(x + 1) % 5] << 1) | (c[(x + 1) % 5] >> 63)) & _M) for x in range(5)]
        s = [[s[x][y] ^ d[x] for y in range(5)] for x in range(5)]
        b = [[0] * 5 for _ in range(5)]
        for x in range(5):
            for y in range(5):
                r = _ROT[x][y]
                b[y][(2 * x + 3 * y) % 5] = ((s[x][y] << r) | (s[x][y] >> (64 - r))) & _M if r else s[x][y]
        s = [[b[x][y] ^ ((~b[(x + 1) % 5][y]) & b[(x + 2) % 5][y]) for y in range(5)] for x in range(5)]
        s[0][0] ^= rc
    return s


def keccak(data):
    if isinstance(data, str):
        data = data.encode()
    rate = 136
    p = bytearray(data) + b'\x01' + b'\x00' * ((-len(data) - 2) % rate) + b'\x80' if (len(data) + 1) % rate else bytearray(data) + b'\x81'
    s = [[0] * 5 for _ in range(5)]
    for o in range(0, len(p), rate):
        for i in range(rate // 8):
            s[i % 5][i // 5] ^= int.from_bytes(p[o + 8 * i:o + 8 * i + 8], 'little')
        s = _f(s)
    out = b''.join(s[i % 5][i // 5].to_bytes(8, 'little') for i in range(4))
    return '0x' + out.hex()


def topic(sig):
    return keccak(sig)


# ---------------------------------------------------------------- JSON-RPC
class Rpc:
    """Tries each endpoint in turn; remembers the one that last worked."""
    def __init__(self, urls, pause=0.12, timeout=25, deadline=None):
        self.urls, self.pause, self.timeout, self.calls, self.fails = list(urls), pause, timeout, 0, {}
        self.deadline = deadline          # time.time() value after which every call raises RpcBudget

    def call(self, method, params, tries=2):
        body = json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params}).encode()
        last = None
        for u in list(self.urls):
            for i in range(tries):
                if self.deadline and time.time() > self.deadline:
                    raise RpcBudget('time budget used up')
                try:
                    self.calls += 1
                    time.sleep(self.pause)
                    req = urllib.request.Request(u, data=body, headers={'Content-Type': 'application/json', 'User-Agent': UA})
                    with urllib.request.urlopen(req, timeout=self.timeout) as r:
                        o = json.loads(r.read().decode())
                    if 'error' in o:
                        raise RpcError(str(o['error'].get('message', o['error']))[:200])
                    if u != self.urls[0]:               # promote the endpoint that works
                        self.urls.remove(u)
                        self.urls.insert(0, u)
                    return o.get('result')
                except RpcError as e:
                    last = e
                    break                               # the node answered: another try will not change it, the next node might
                except Exception as e:  # noqa: BLE001
                    last = e
                    time.sleep(1.5 * (i + 1))
            self.fails[u.split('/')[2]] = str(last)[:120]
        raise last if isinstance(last, RpcError) else RuntimeError(f'{method}: {str(last)[:160]}')

    def head(self):
        b = self.call('eth_getBlockByNumber', ['latest', False])
        return int(b['number'], 16), int(b['timestamp'], 16)

    def block_ts(self, n):
        return int(self.call('eth_getBlockByNumber', [hex(n), False])['timestamp'], 16)

    def block_at_ts(self, ts, hi=None):
        """First block whose timestamp is >= ts, by binary search (works when block time changed over the chain's life)."""
        lo = 0
        if hi is None:
            hi = self.head()[0]
        while lo < hi:
            mid = (lo + hi) // 2
            if self.block_ts(mid) < ts:
                lo = mid + 1
            else:
                hi = mid
        return lo

    def logs(self, flt, a, b, chunk=45000, min_chunk=200, deadline=None, on_chunk=None):
        """All logs for filter `flt` over blocks a..b. Shrinks the range when a node refuses and grows it back slowly.
        Returns (logs, last_block_done); stops early at `deadline` (time.time() value) so a run can resume later."""
        out, x, size = [], a, chunk
        while x <= b:
            if deadline and time.time() > deadline:
                return out, x - 1
            y = min(b, x + size - 1)
            try:
                got = self.call('eth_getLogs', [dict(flt, fromBlock=hex(x), toBlock=hex(y))]) or []
            except RpcBudget:
                raise
            except Exception as e:  # noqa: BLE001
                if size <= min_chunk:
                    raise RuntimeError(f'eth_getLogs {x}-{y}: {str(e)[:160]}')
                size = max(min_chunk, size // 2)
                continue
            out += got
            if on_chunk:
                on_chunk(x, y, got)
            x = y + 1
            size = min(chunk, int(size * 1.5))
        return out, b


class RpcError(RuntimeError):
    pass


class RpcBudget(RuntimeError):
    pass


def u256(hexdata, i):
    return int(hexdata[2 + 64 * i:2 + 64 * (i + 1)], 16)


def i256(hexdata, i):
    v = u256(hexdata, i)
    return v - (1 << 256) if v >> 255 else v


def addr_of(word):
    return '0x' + word[-40:].lower()


def block_at(ts, head, head_ts, block_time):
    """Block number at unix time ts on a chain with a fixed block time (OP-stack: Base 2s, Ink 1s)."""
    return max(0, head - int(round((head_ts - ts) / block_time)))


def ts_of(block, head, head_ts, block_time):
    return int(head_ts - (head - block) * block_time)


def http_json(url, tries=3, timeout=45):
    """GET JSON with a browser-like User-Agent (some explorers refuse others) and short retries."""
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) launchpad-stats', 'Accept': 'application/json'})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode())
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(8 * (i + 1) if getattr(e, 'code', None) == 429 else 2 * (i + 1))
    raise RuntimeError(f'{url.split("?")[0]}: {str(last)[:120]}')


def blockscout_logs(base, address, topic0, a, b, get=None, max_pages=400, extra='', deadline=None):
    """Fallback log reader over a Blockscout explorer's Etherscan-style API (1,000 logs a page)."""
    get = get or http_json
    out, seen, x = [], set(), a
    for _ in range(max_pages):
        if deadline and time.time() > deadline:
            raise RpcBudget('time budget used up')
        o = get(f'{base}{"&" if "?" in base else "?"}module=logs&action=getLogs&address={address}' + (f'&topic0={topic0}' if topic0 else '') + f'{extra}&fromBlock={x}&toBlock={b}')
        rows = o.get('result') or []
        for r in rows if isinstance(rows, list) else []:
            r['topics'] = [t for t in r.get('topics') or [] if t]      # the explorer pads topics with nulls
        if not isinstance(rows, list):
            raise RuntimeError(f'blockscout: {str(rows)[:120]}')
        new = 0
        for r in rows:
            k = (r['transactionHash'], r['logIndex'])
            if k not in seen:
                seen.add(k)
                out.append(r)
                new += 1
        if len(rows) < 1000 or not new:
            break
        time.sleep(0.6)                      # the explorer rate-limits bursts
        x = int(rows[-1]['blockNumber'], 16)
    return out
