"""Simulated RNDIS phone with injectable faults, plus the reference bring-up sequence."""
from . import rndis
from .errors import ParseError

MAC = bytes.fromhex("021122334455")
FAULTS = ["none", "silent", "slow", "short_reply", "wrong_request_id", "error_status", "bad_mac",
          "no_permanent_mac"]

class Phone:
    def __init__(self, fault="none"):
        self.fault, self.calls, self.filter = fault, 0, 0

    def control(self, msg):
        """Return the reply bytes, or None when the phone does not answer."""
        self.calls += 1
        kind, _, req = [int.from_bytes(msg[i:i + 4], "little") for i in (0, 4, 8)]
        if self.fault == "silent" or (self.fault == "slow" and self.calls <= 2):
            return None
        status = 0xC0000001 if self.fault == "error_status" else 0
        if (self.fault == "no_permanent_mac" and kind == rndis.QUERY
                and int.from_bytes(msg[12:16], "little") == rndis.OID_PERMANENT_MAC):
            status = 0xC00000BB
        rid = req + 1 if self.fault == "wrong_request_id" else req
        if kind == rndis.INIT:
            out = rndis.message(kind | rndis.DONE, rid, status, 1, 0, 1, 0, 8, 0x4000, 3, 0, 0)
        elif kind == rndis.QUERY:
            mac = MAC[:3] if self.fault == "bad_mac" else MAC
            out = rndis.message(kind | rndis.DONE, rid, status, len(mac), 16, tail=mac)
        else:
            self.filter = int.from_bytes(msg[28:32], "little")
            out = rndis.message(kind | rndis.DONE, rid, status)
        return out[:10] if self.fault == "short_reply" else out

def bring_up(phone, retries=3):
    """The order Linux uses: INIT, permanent MAC, packet filter. Bounded: never hangs."""
    req = 0

    def ask(kind, build, check=None):
        nonlocal req
        req += 1
        msg, data = build(req), None
        for _ in range(retries):
            data = phone.control(msg)
            if data is not None:
                break
        if data is None:
            return "no reply"
        try:
            m = rndis.reply(data, kind, req)
            if check and len(rndis.query_info(m)) != check:
                raise ParseError("MAC is not 6 bytes")
        except ParseError as e:
            return str(e)
        return ""

    error = ask(rndis.INIT, rndis.init)
    if error:
        return False, "init", error
    error = ask(rndis.QUERY, lambda r: rndis.query(r, rndis.OID_PERMANENT_MAC, 48), 6)
    if error:                       # some devices only have the current address
        error = ask(rndis.QUERY, lambda r: rndis.query(r, rndis.OID_MAC, 48), 6)
    if error:
        return False, "mac", error
    error = ask(rndis.SET, lambda r: rndis.set_(r, rndis.OID_FILTER, rndis.u32s(rndis.FILTER)))
    return (False, "filter", error) if error else (True, "up", "")
