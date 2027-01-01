"""Parse raw USB descriptors (Linux sysfs `descriptors` file) and classify the tethering function."""
import struct
from .errors import ParseError

RNDIS_IDS = {(0xE0, 0x01, 0x03), (0xEF, 0x04, 0x01), (0x02, 0x02, 0xFF)}

def parse(blob):
    """Return {vid,pid,configs:[{value,interfaces:[{num,alt,cls,sub,proto,endpoints}]}]}."""
    dev = {"vid": None, "pid": None, "configs": []}
    off, cfg, itf = 0, None, None
    while off < len(blob):
        if off + 2 > len(blob):
            raise ParseError("trailing byte")
        length, kind = blob[off], blob[off + 1]
        if length < 2 or off + length > len(blob):
            raise ParseError(f"bad bLength {length} at {off}")
        d = blob[off:off + length]
        minimum = {1: 18, 2: 9, 4: 9, 5: 7}.get(kind, 2)
        if length < minimum:
            raise ParseError(f"short descriptor type {kind} at {off}")
        if kind == 1:
            dev["vid"], dev["pid"] = struct.unpack_from("<HH", d, 8)
        elif kind == 2:
            cfg = {"value": d[5], "interfaces": []}
            dev["configs"].append(cfg)
            itf = None
        elif kind == 4:
            if cfg is None:
                raise ParseError("interface before configuration")
            itf = {"num": d[2], "alt": d[3], "cls": d[5], "sub": d[6], "proto": d[7], "endpoints": []}
            cfg["interfaces"].append(itf)
        elif kind == 5:
            if itf is None:
                raise ParseError("endpoint before interface")
            itf["endpoints"].append({"addr": d[2], "attr": d[3], "mps": struct.unpack_from("<H", d, 4)[0]})
        off += length
    if not dev["configs"]:
        raise ParseError("no configuration descriptor")
    return dev

def kind_of(i):
    t = (i["cls"], i["sub"], i["proto"])
    if t in RNDIS_IDS:
        return "RNDIS"
    if t[:2] == (0x02, 0x06):
        return "ECM"
    if t[:2] == (0x02, 0x0D):
        return "NCM"
    if t == (0x06, 0x01, 0x01):
        return "MTP"   # PTP-class; vendor-specific MTP is not detectable from class bytes
    return None

def _bulk_pair(interfaces):
    """First data interface (class 0x0A) alternate setting with bulk IN and OUT."""
    for i in interfaces:
        if i["cls"] != 0x0A:
            continue
        eps = [e for e in i["endpoints"] if e["attr"] & 3 == 2]
        inn = [e for e in eps if e["addr"] & 0x80]
        out = [e for e in eps if not e["addr"] & 0x80]
        if inn and out:
            return {"interface": i["num"], "alt": i["alt"], "in": inn[0]["addr"], "out": out[0]["addr"]}
    return None

def classify(dev):
    """One entry per configuration. A phone may offer NCM/ECM in a later configuration."""
    result = []
    for c in dev["configs"]:
        nets = [i for i in c["interfaces"] if kind_of(i) in ("RNDIS", "ECM", "NCM")]
        others = {i["num"] for i in c["interfaces"] if i["cls"] != 0x0A} - {i["num"] for i in nets}
        if nets:
            n = nets[0]
            after = [i for i in c["interfaces"] if i["num"] > n["num"]]
            result.append({"config": c["value"], "function": kind_of(n), "control": n["num"],
                           "data": _bulk_pair(after), "composite": bool(others)})
        else:
            mtp = any(kind_of(i) == "MTP" for i in c["interfaces"])
            result.append({"config": c["value"], "function": "MTP" if mtp else None,
                           "control": None, "data": None, "composite": len(others) > 1})
    return result
