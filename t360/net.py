"""Ethernet/IPv4/UDP/ARP/DHCP: a minimal client and a simulated phone-side router, over RNDIS or NCM."""
import struct
from . import ncm, rndis
from .errors import ParseError

CLIENT, ROUTER = bytes.fromhex("020000000360"), bytes.fromhex("021122334455")
ROUTER_IP, OFFER_IP = bytes([192, 168, 42, 129]), bytes([192, 168, 42, 10])
ZERO, BCAST = bytes(4), b"\xff" * 6
COOKIE = b"\x63\x82\x53\x63"
DISCOVER, OFFER, REQUEST, ACK, NAK = 1, 2, 3, 5, 6
WRAP = {"rndis": (rndis.pack, rndis.unpack), "ncm": (lambda f: ncm.pack([f]), ncm.unpack)}
FAULTS = ["none", "lose_first", "silent", "nak", "bad_checksum", "wrong_xid", "no_router", "no_arp"]

def checksum(data):
    if len(data) % 2:
        data += b"\0"
    s = sum(struct.unpack(f">{len(data) // 2}H", data))
    while s >> 16:
        s = (s & 0xFFFF) + (s >> 16)
    return ~s & 0xFFFF

def udp_frame(smac, dmac, sip, dip, sport, dport, payload):
    udp = struct.pack(">HHHH", sport, dport, 8 + len(payload), 0) + payload
    crc = checksum(sip + dip + struct.pack(">BBH", 0, 17, len(udp)) + udp) or 0xFFFF
    udp = udp[:6] + struct.pack(">H", crc) + udp[8:]
    ip = struct.pack(">BBHHHBBH4s4s", 0x45, 0, 20 + len(udp), 0, 0, 64, 17, 0, sip, dip)
    ip = ip[:10] + struct.pack(">H", checksum(ip)) + ip[12:]
    return dmac + smac + b"\x08\x00" + ip + udp

def parse_udp(frame, verify=True):
    """Return (sport, dport, payload) for a valid unfragmented IPv4 UDP frame."""
    if len(frame) < 42 or frame[12:14] != b"\x08\x00":
        raise ParseError("not IPv4")
    ip = frame[14:]
    ihl, total = (ip[0] & 15) * 4, struct.unpack_from(">H", ip, 2)[0]
    if ip[0] >> 4 != 4 or ihl < 20 or total > len(ip) or total < ihl + 8 or ip[9] != 17:
        raise ParseError("bad IPv4 header")
    if (verify and checksum(ip[:ihl])) or struct.unpack_from(">H", ip, 6)[0] & 0x3FFF:
        raise ParseError("IPv4 checksum or fragment")
    udp = ip[ihl:total]
    sport, dport, length, crc = struct.unpack_from(">HHHH", udp)
    if not 8 <= length <= len(udp):
        raise ParseError("bad UDP length")
    udp = udp[:length]
    if verify and crc and checksum(ip[12:20] + struct.pack(">BBH", 0, 17, length) + udp):
        raise ParseError("UDP checksum")
    return sport, dport, udp[8:]

def dhcp(op, xid, mac, kind, yiaddr=ZERO, options=()):
    head = struct.pack(">BBBBIHH4s4s4s4s16s192x", op, 1, 6, 0, xid, 0, 0x8000,
                       ZERO, yiaddr, ZERO, ZERO, mac)
    opts = b"".join(bytes([c, len(v)]) + v for c, v in [(53, bytes([kind])), *options])
    return (head + COOKIE + opts + b"\xff").ljust(300, b"\0")

def parse_dhcp(data):
    if len(data) < 240 or data[236:240] != COOKIE:
        raise ParseError("not DHCP")
    opts, i = {}, 240
    while i < len(data) and data[i] != 255:
        if data[i] == 0:
            i += 1
            continue
        if i + 2 > len(data) or i + 2 + data[i + 1] > len(data):
            raise ParseError("truncated option")
        opts[data[i]] = data[i + 2:i + 2 + data[i + 1]]
        i += 2 + data[i + 1]
    if len(opts.get(53, b"")) != 1:
        raise ParseError("no message type")
    return {"op": data[0], "xid": struct.unpack_from(">I", data, 4)[0], "yiaddr": data[16:20],
            "mac": data[28:34], "type": opts[53][0], "options": opts}

def arp(op, smac, sip, tmac, tip):
    dst = BCAST if op == 1 else tmac
    body = struct.pack(">HHBBH6s4s6s4s", 1, 0x800, 6, 4, op, smac, sip, tmac, tip)
    return (dst + smac + b"\x08\x06" + body).ljust(60, b"\0")

def parse_arp(frame):
    if len(frame) < 42 or frame[12:14] != b"\x08\x06":
        raise ParseError("not ARP")
    h, p, hl, pl, op, sha, spa, _, tpa = struct.unpack_from(">HHBBH6s4s6s4s", frame, 14)
    if (h, p, hl, pl) != (1, 0x800, 6, 4):
        raise ParseError("bad ARP")
    return op, sha, spa, tpa

class Router:
    """The phone side. exchange() takes one USB transfer and returns the reply transfers."""
    def __init__(self, fault="none", wrap="rndis"):
        self.fault, self.seen = fault, 0
        self.pack, self.unpack = WRAP[wrap]

    def exchange(self, transfer):
        return [self.pack(r) for f in self.unpack(transfer) for r in self._handle(f)]

    def _handle(self, f):
        self.seen += 1
        if self.fault == "silent" or (self.fault == "lose_first" and self.seen == 1):
            return []
        if f[12:14] == b"\x08\x06":
            op, sha, spa, tpa = parse_arp(f)
            if op != 1 or tpa != ROUTER_IP or self.fault == "no_arp":
                return []
            return [arp(2, ROUTER, ROUTER_IP, sha, spa)]
        sport, dport, data = parse_udp(f)
        if (sport, dport) != (68, 67):
            return []
        m = parse_dhcp(data)
        kind = OFFER if m["type"] == DISCOVER else NAK if self.fault == "nak" else ACK
        options = [(54, ROUTER_IP), (1, bytes([255, 255, 255, 0])), (51, struct.pack(">I", 3600))]
        if self.fault != "no_router":
            options.append((3, ROUTER_IP))
        xid = m["xid"] ^ 1 if self.fault == "wrong_xid" else m["xid"]
        out = udp_frame(ROUTER, m["mac"], ROUTER_IP, b"\xff" * 4, 67, 68,
                        dhcp(2, xid, m["mac"], kind, ZERO if kind == NAK else OFFER_IP, options))
        if self.fault == "bad_checksum":
            out = out[:-1] + bytes([out[-1] ^ 1])
        return [out]

def link_up(router, wrap="rndis", retries=3, xid=0x36000001):
    """DHCP then ARP for the gateway. Returns (ok, stage, info). Bounded."""
    pack, unpack = WRAP[wrap]

    def ask(frame, accept):
        for _ in range(retries):
            for transfer in router.exchange(pack(frame)):
                try:
                    for f in unpack(transfer):
                        got = accept(f)
                        if got:
                            return got
                except ParseError:
                    continue            # drop bad frames, then retry
        return None

    def dhcp_reply(kinds):
        def accept(f):
            sport, dport, data = parse_udp(f)
            m = parse_dhcp(data)
            ok = (sport, dport, m["op"], m["xid"], m["mac"]) == (67, 68, 2, xid, CLIENT)
            return m if ok and m["type"] in kinds else None
        return accept

    def send(kind, options=()):
        return udp_frame(CLIENT, BCAST, ZERO, b"\xff" * 4, 68, 67, dhcp(1, xid, CLIENT, kind, options=options))

    offer = ask(send(DISCOVER), dhcp_reply({OFFER}))
    if not offer:
        return False, "discover", {}
    server = offer["options"].get(54, b"")
    ack = ask(send(REQUEST, [(50, offer["yiaddr"]), (54, server)]), dhcp_reply({ACK, NAK}))
    if not ack or ack["type"] == NAK:
        return False, "request", {}
    ip, gw = ack["yiaddr"], ack["options"].get(3, b"")[:4]
    if len(gw) != 4:
        return False, "router", {}

    def arp_reply(f):
        op, sha, spa, tpa = parse_arp(f)
        return sha if (op, spa, tpa) == (2, gw, ip) else None

    mac = ask(arp(1, CLIENT, ip, bytes(6), gw), arp_reply)
    if not mac:
        return False, "arp", {}
    dotted = lambda b: ".".join(map(str, b))
    return True, "up", {"ip": dotted(ip), "gateway": dotted(gw), "gateway_mac": mac.hex()}
