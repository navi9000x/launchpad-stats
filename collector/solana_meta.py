"""Minimal, dependency-free helpers to read a Solana token's on-chain Metaplex
metadata (name, symbol, uri) for logo lookup."""
import base64
import hashlib

B58 = '123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz'
METADATA_PROGRAM = 'metaqbxxUerdq28cj1RbAWkYQm3ybzjb6a8bt518x1s'


def b58decode(s):
    n = 0
    for ch in s:
        n = n * 58 + B58.index(ch)
    full = n.to_bytes((n.bit_length() + 7) // 8, 'big') if n else b''
    pad = len(s) - len(s.lstrip('1'))
    out = b'\x00' * pad + full
    if len(out) != 32:
        raise ValueError('not a 32-byte key')
    return out


def b58encode(b):
    n = int.from_bytes(b, 'big')
    out = ''
    while n:
        n, r = divmod(n, 58)
        out = B58[r] + out
    return '1' * (len(b) - len(b.lstrip(b'\x00'))) + out


# ed25519 point decompression: a PDA must NOT be a valid curve point.
_P = 2 ** 255 - 19
_D = (-121665 * pow(121666, _P - 2, _P)) % _P
_I = pow(2, (_P - 1) // 4, _P)


def on_curve(b):
    y = int.from_bytes(b, 'little') & ((1 << 255) - 1)
    sign = b[31] >> 7
    if y >= _P:
        return False
    x2 = (y * y - 1) * pow(_D * y * y + 1, _P - 2, _P) % _P
    if x2 == 0:
        return sign == 0
    x = pow(x2, (_P + 3) // 8, _P)
    if (x * x - x2) % _P:
        x = x * _I % _P
    return (x * x - x2) % _P == 0


def find_program_address(seeds, program):
    prog = b58decode(program)
    for bump in range(255, -1, -1):
        h = hashlib.sha256(b''.join(seeds) + bytes([bump]) + prog + b'ProgramDerivedAddress').digest()
        if not on_curve(h):
            return b58encode(h), bump
    raise ValueError('no PDA')


def metadata_pda(mint):
    return find_program_address([b'metadata', b58decode(METADATA_PROGRAM), b58decode(mint)], METADATA_PROGRAM)[0]


def parse_metadata(data_b64):
    """Metaplex metadata account: key(1) update_authority(32) mint(32) then
    borsh strings name, symbol, uri (u32 length + bytes, null-padded)."""
    d = base64.b64decode(data_b64)
    i = 1 + 32 + 32
    out = []
    for _ in range(3):
        n = int.from_bytes(d[i:i + 4], 'little')
        i += 4
        out.append(d[i:i + n].decode('utf-8', 'replace').rstrip('\x00').strip())
        i += n
    return {'name': out[0], 'symbol': out[1], 'uri': out[2]}
