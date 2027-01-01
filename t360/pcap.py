"""USB transfers from pcap or pcapng captures made with Linux usbmon or Windows USBPcap."""
import collections, struct
from .errors import ParseError

USBMON, USBMON_MMAP, USBPCAP = 189, 220, 249
SHB = b"\x0a\x0d\x0d\x0a"
Transfer = collections.namedtuple("Transfer", "bus dev ep kind direction data cut setup")

def records(blob):
    """Yield (linktype, byte_order, packet)."""
    if blob[:4] == SHB:
        yield from _pcapng(blob)
        return
    if len(blob) < 24:
        raise ParseError("not a capture file")
    if blob[:4] in (b"\xd4\xc3\xb2\xa1", b"\x4d\x3c\xb2\xa1"):
        e = "<"
    elif blob[:4] in (b"\xa1\xb2\xc3\xd4", b"\xa1\xb2\x3c\x4d"):
        e = ">"
    else:
        raise ParseError("not a pcap or pcapng file")
    link, off = struct.unpack_from(e + "I", blob, 20)[0], 24
    while off < len(blob):
        if off + 16 > len(blob):
            raise ParseError("truncated record header")
        n = struct.unpack_from(e + "4I", blob, off)[2]
        off += 16
        if off + n > len(blob):
            raise ParseError("truncated record")
        yield link, e, blob[off:off + n]
        off += n

def _pcapng(blob):
    off, e, links = 0, "<", []
    while off < len(blob):
        if off + 12 > len(blob):
            raise ParseError("truncated pcapng block")
        if blob[off:off + 4] == SHB:
            order = blob[off + 8:off + 12]
            if order not in (b"\x4d\x3c\x2b\x1a", b"\x1a\x2b\x3c\x4d"):
                raise ParseError("bad pcapng byte-order mark")
            e, links = "<" if order[0] == 0x4D else ">", []
        kind, size = struct.unpack_from(e + "II", blob, off)
        if size < 12 or size % 4 or off + size > len(blob):
            raise ParseError("bad pcapng block length")
        body = blob[off + 8:off + size - 4]
        if kind == 1:
            if len(body) < 8:
                raise ParseError("short interface block")
            links.append(struct.unpack_from(e + "H", body)[0])
        elif kind == 6:
            if len(body) < 20:
                raise ParseError("short packet block")
            iface, _, _, cap, _ = struct.unpack_from(e + "5I", body)
            if iface >= len(links) or cap > len(body) - 20:
                raise ParseError("bad packet block")
            yield links[iface], e, body[20:20 + cap]
        off += size

def transfers(blob):
    """Yield control and bulk transfers that carry data."""
    pending = {}
    for link, e, r in records(blob):
        if link in (USBMON, USBMON_MMAP):
            size = 48 if link == USBMON else 64
            if len(r) < size:
                raise ParseError("short usbmon header")
            urb, event, xfer, ep, dev = r[:8], r[8:9], r[9], r[10], r[11]
            bus, = struct.unpack_from(e + "H", r, 12)
            status, length, cap = struct.unpack_from(e + "iII", r, 28)
            # Slice what is really there: QEMU counts its header inside `cap`.
            data = r[size:size + cap]
            cut, inward = len(data) < length, bool(ep & 0x80)
            if xfer == 3:
                done = event == (b"C" if inward else b"S")
                if done and length and (not inward or status in (0, -121)):
                    yield Transfer(bus, dev, ep, "bulk", "in" if inward else "out", data, cut, None)
            elif xfer == 2:
                if event == b"S":
                    setup = r[40:48]
                    pending[urb] = setup
                    if not setup[0] & 0x80:
                        yield Transfer(bus, dev, ep, "ctrl", "out", data, cut, setup)
                elif event == b"C" and urb in pending:
                    setup = pending.pop(urb)
                    if setup[0] & 0x80 and status in (0, -121):
                        yield Transfer(bus, dev, ep, "ctrl", "in", data, cut, setup)
        elif link == USBPCAP:
            if len(r) < 27:
                raise ParseError("short USBPcap header")
            hlen, irp, status, _, info, bus, dev, ep, xfer, n = struct.unpack_from("<HQIHBHHBBI", r)
            if not 27 <= hlen <= len(r):
                raise ParseError("bad USBPcap header length")
            data, done, inward = r[hlen:hlen + n], bool(info & 1), bool(ep & 0x80)
            cut = len(data) < n
            if xfer == 3:
                if done == inward and n and not (done and status):
                    yield Transfer(bus, dev, ep, "bulk", "in" if inward else "out", data, cut, None)
            elif xfer == 2:
                if not done and hlen >= 28 and r[27] == 0 and len(data) >= 8:
                    setup = data[:8]
                    pending[irp] = setup
                    if not setup[0] & 0x80:
                        yield Transfer(bus, dev, ep, "ctrl", "out", data[8:], cut, setup)
                elif done and irp in pending and pending[irp][0] & 0x80 and data:
                    yield Transfer(bus, dev, ep, "ctrl", "in", data, cut, pending.pop(irp))
        else:
            raise ParseError(f"link type {link} is not a USB capture")
