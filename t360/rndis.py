"""RNDIS control messages and data packets. All wire fields are little-endian."""
import struct
from .errors import ParseError

PACKET, INIT, QUERY, SET, DONE = 1, 2, 4, 5, 0x80000000
OID_MAC, OID_FILTER = 0x01010102, 0x0001010E
OID_PERMANENT_MAC = 0x01010101
FILTER = 0x2D                   # directed | all multicast | broadcast | promiscuous, as Linux sets it
HDR = 44

def u32s(*v):
    return struct.pack("<%dI" % len(v), *v)

def message(kind, *fields, tail=b""):
    return u32s(kind, 8 + 4 * len(fields) + len(tail), *fields) + tail

def init(req, max_packet=512):
    """Buffer size as Linux picks it: largest packet (1514 + 44) rounded up to the bulk
    packet size. 512 (high speed) gives 0x800. Your bulk IN buffer must be that big."""
    max_transfer = -(-(1514 + HDR) // max_packet) * max_packet
    return message(INIT, req, 1, 0, max_transfer)

def query(req, oid, size=0):
    """Linux sends a zeroed buffer of the expected size; some devices require it."""
    return message(QUERY, req, oid, size, 20, 0, tail=bytes(size))

def set_(req, oid, value):
    return message(SET, req, oid, len(value), 20, 0, tail=value)

def reply(data, request_kind, req):
    """Validate a completion; return the whole message trimmed to its length."""
    if len(data) < 16:
        raise ParseError("short reply")
    kind, length, rid, status = struct.unpack_from("<4I", data)
    if kind != request_kind | DONE:
        raise ParseError(f"wrong reply type {kind:#x}")
    if not 16 <= length <= len(data):
        raise ParseError("bad reply length")
    if rid != req:
        raise ParseError("request id mismatch")
    if status:
        raise ParseError(f"status {status:#x}")
    return data[:length]

def query_info(msg):
    if len(msg) < 24:
        raise ParseError("short query completion")
    n, off = struct.unpack_from("<2I", msg, 16)
    start = 8 + off
    if off < 16 or start + n > len(msg):
        raise ParseError("info buffer out of range")
    return msg[start:start + n]

def pack(frame):
    return u32s(PACKET, HDR + len(frame), HDR - 8, len(frame), 0, 0, 0, 0, 0, 0, 0) + frame

def unpack(transfer, max_frame=1514):
    """Split one bulk IN transfer into Ethernet frames, rejecting anything out of bounds."""
    frames, off = [], 0
    while off < len(transfer):
        rest = len(transfer) - off
        if rest == 1 and transfer[off] == 0:
            break                       # single pad byte
        if rest < HDR:
            raise ParseError("truncated header")
        kind, length, doff, dlen = struct.unpack_from("<4I", transfer, off)
        if kind != PACKET:
            raise ParseError("not a packet message")
        if length < HDR or length > rest:
            raise ParseError("bad message length")
        if doff < HDR - 8 or doff > length - 8 or dlen > length - 8 - doff:
            raise ParseError("data out of range")
        if not 14 <= dlen <= max_frame:
            raise ParseError("bad frame size")
        frames.append(bytes(transfer[off + 8 + doff:off + 8 + doff + dlen]))
        off += length
    return frames
