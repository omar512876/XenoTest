"""Explain a tethering capture: which device, which function, and how far startup got."""
import collections, struct
from . import ncm, net, pcap, rndis, usb
from .errors import ParseError

OIDS = {0x00010202: "OID_GEN_PHYSICAL_MEDIUM", 0x01010101: "OID_802_3_PERMANENT_ADDRESS",
        0x01010102: "OID_802_3_CURRENT_ADDRESS", 0x0001010E: "OID_GEN_CURRENT_PACKET_FILTER",
        0x00010106: "OID_GEN_MAXIMUM_FRAME_SIZE", 0x00010114: "OID_GEN_MEDIA_CONNECT_STATUS"}
DHCP = {1: "discover", 2: "offer", 3: "request", 5: "ack", 6: "nak"}

class Device:
    def __init__(self):
        self.descriptor, self.configs, self.config = b"", {}, None
        self.control, self.bulk, self.filter_set, self.rndis_ok = [], [], False, set()

def _control(d, t):
    s = t.setup
    req_type, request, value = s[0], s[1], struct.unpack_from("<H", s, 2)[0]
    if (req_type, request) == (0x80, 6):
        if value >> 8 == 1 and len(t.data) >= 18:
            d.descriptor = t.data[:18]
        elif value >> 8 == 2 and len(t.data) >= 9:
            total = struct.unpack_from("<H", t.data, 2)[0]
            if len(t.data) >= total:
                d.configs[t.data[5]] = t.data[:total]
    elif (req_type, request) == (0x00, 9):
        d.config = value
    elif (req_type, request) == (0x21, 0x00) and len(t.data) >= 12:
        kind, _, rid = struct.unpack_from("<3I", t.data)
        name = {rndis.INIT: "INIT", rndis.QUERY: "QUERY", rndis.SET: "SET"}.get(kind)
        if name:
            if kind != rndis.INIT and len(t.data) >= 16:
                oid = struct.unpack_from("<I", t.data, 12)[0]
                name += " " + OIDS.get(oid, hex(oid))
                if kind == rndis.SET and oid == rndis.OID_FILTER:
                    d.filter_set = True
            d.control.append({"request": name, "id": rid, "bytes": t.data.hex()})
    elif (req_type, request) == (0xA1, 0x01) and len(t.data) >= 16:
        kind, _, rid, status = struct.unpack_from("<4I", t.data)
        if kind & rndis.DONE and not status:
            d.rndis_ok.add(kind & ~rndis.DONE)
    elif (req_type, request) == (0x21, 0x43):
        d.filter_set = True

def _network(d):
    """Classification of the selected configuration, or None if the capture lacks descriptors."""
    if not d.descriptor or not d.configs:
        return None
    try:
        found = usb.classify(usb.parse(d.descriptor + b"".join(d.configs.values())))
    except ParseError:
        return None
    chosen = [c for c in found if c["config"] == d.config]
    return (chosen or found)[0]

def _frames(function, data):
    if function == "ECM":
        if not 14 <= len(data) <= 1514:
            raise ParseError("bad ECM frame size")
        return [data]
    return (ncm if function == "NCM" else rndis).unpack(data)

def _device_report(key, d):
    info = _network(d)
    function = info and info["function"]
    counts, errors, dhcp = collections.Counter(), collections.Counter(), collections.Counter()
    arp, lease, bad_sum = 0, None, 0
    for t in d.bulk:
        kind = function if info else None       # without descriptors, judge each transfer
        if info and info["data"] and t.ep not in (info["data"]["in"], info["data"]["out"]):
            counts["other_bulk"] += 1
            continue
        if kind not in ("RNDIS", "NCM", "ECM"):
            kind = "NCM" if t.data[:4] == b"NCMH" else "RNDIS" if t.data[:4] == b"\x01\0\0\0" else None
            function = function or kind
        if t.cut:
            counts["truncated_in_capture"] += 1
            continue
        if not kind:
            counts["other_bulk"] += 1
            continue
        try:
            frames = _frames(kind, t.data)
        except ParseError as e:
            errors[f"{kind} {t.direction}: {e}"] += 1
            continue
        counts[kind.lower() + "_transfers"] += 1
        for f in frames:
            counts["frames"] += 1
            if f[12:14] == b"\x08\x06":
                arp += 1
                continue
            try:
                sport, dport, payload = net.parse_udp(f, verify=False)
                if {sport, dport} != {67, 68}:
                    continue
                m = net.parse_dhcp(payload)
            except ParseError:
                continue
            try:
                net.parse_udp(f)
            except ParseError:
                bad_sum += 1
            dhcp[DHCP.get(m["type"], "other")] += 1
            if m["type"] == 5:
                lease = ".".join(map(str, m["yiaddr"]))
    steps = [("descriptors read", bool(info)), ("network function found", function in ("RNDIS", "NCM", "ECM"))]
    if function == "RNDIS":
        steps += [("RNDIS INIT answered", rndis.INIT in d.rndis_ok), ("packet filter set", d.filter_set)]
    elif function:
        steps += [("packet filter set", d.filter_set)]
    steps += [("frames flowing", counts["frames"] > 0)]
    steps += [("DHCP " + n, dhcp[n] > 0) for n in ("discover", "offer", "request", "ack")]
    return {"bus": key[0], "device": key[1], "function": function,
            "composite": bool(info and info["composite"]), "counts": dict(counts), "errors": dict(errors),
            "arp_frames": arp, "dhcp": dict(dhcp), "lease": lease, "bad_checksums": bad_sum,
            "stages": steps, "rndis_requests": d.control}

def analyze(blob, device=None):
    devices = collections.OrderedDict()
    for t in pcap.transfers(blob):
        if device is not None and t.dev != device:
            continue
        d = devices.setdefault((t.bus, t.dev), Device())
        if t.kind == "ctrl":
            _control(d, t)
        else:
            d.bulk.append(t)
    reports = [_device_report(k, d) for k, d in devices.items()]
    # keep only devices that look like a phone's network function
    return [r for r in reports if r["function"] in ("RNDIS", "NCM", "ECM")]
