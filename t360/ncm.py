"""CDC-NCM 16-bit transfer blocks."""
import struct
from .errors import ParseError

def pack(frames, seq=0):
    ndp_len = 8 + 4 * (len(frames) + 1)
    off, entries, body = 12 + ndp_len, [], b""
    for f in frames:
        pad = -(off + len(body)) % 4
        body += bytes(pad)
        entries.append((off + len(body), len(f)))
        body += f
    total = off + len(body)
    ndp = struct.pack("<4sHH", b"NCM0", ndp_len, 0)
    ndp += b"".join(struct.pack("<HH", *e) for e in entries + [(0, 0)])
    return struct.pack("<4sHHHH", b"NCMH", 12, seq, total, 12) + ndp + body

def unpack(block, max_frame=1514):
    if len(block) < 12:
        raise ParseError("short NTB")
    sig, hlen, _, blen, ndp = struct.unpack_from("<4sHHHH", block)
    blen = blen or len(block)           # 0 is legal: the block ends with the short packet
    if sig != b"NCMH" or hlen != 12 or not 12 <= blen <= len(block):
        raise ParseError("bad NTH16")
    frames, seen = [], set()
    while ndp:
        if ndp in seen or ndp < 12 or ndp % 4 or ndp + 16 > blen:
            raise ParseError("bad NDP index")
        seen.add(ndp)
        sig, nlen, nxt = struct.unpack_from("<4sHH", block, ndp)
        if sig not in (b"NCM0", b"NCM1") or nlen < 16 or nlen % 4 or ndp + nlen > blen:
            raise ParseError("bad NDP16")
        crc = 4 if sig == b"NCM1" else 0
        for p in range(ndp + 8, ndp + nlen, 4):
            off, n = struct.unpack_from("<HH", block, p)
            if not off or not n:
                break
            if off < 12 or off + n > blen or not 14 <= n - crc <= max_frame:
                raise ParseError("datagram out of range")
            frames.append(bytes(block[off:off + n - crc]))
            if len(frames) > 256:
                raise ParseError("too many datagrams")
        ndp = nxt
    return frames
