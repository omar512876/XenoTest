#!/usr/bin/env python3
"""Show what a phone offers over USB.
   python3 probe.py phone.pcap        a capture that includes plugging the phone in (Linux or Windows)
   python3 probe.py descriptors.bin   a copy of /sys/bus/usb/devices/<n-n>/descriptors (Linux)"""
import json, pathlib, sys
_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
from t360 import pcap, usb
from t360.analyze import Device, _control
from t360.errors import ParseError

def probe(blob):
    if blob[:1] == b"\x12":          # raw descriptors start with an 18-byte device descriptor
        sets = [blob]
    else:
        devices = {}
        for t in pcap.transfers(blob):
            if t.kind == "ctrl":
                _control(devices.setdefault((t.bus, t.dev), Device()), t)
        sets = [d.descriptor + b"".join(d.configs.values()) for d in devices.values()
                if d.descriptor and d.configs]
    out = []
    for raw in sets:
        d = usb.parse(raw)
        if d.get("vid") is None or d.get("pid") is None:
            raise ParseError("descriptor stream has no device descriptor")
        out.append({"vid": f"{d['vid']:04x}", "pid": f"{d['pid']:04x}", "configs": usb.classify(d)})
    # a whole-bus capture also holds hubs and other devices: show phones first, or only them
    phones = [o for o in out if any(c["function"] for c in o["configs"])]
    return phones or out

def main():
    if len(sys.argv) != 2 or sys.argv[1] in ("-h", "--help"):
        sys.exit(__doc__)
    try:
        found = probe(pathlib.Path(sys.argv[1]).read_bytes())
    except (ParseError, OSError) as e:
        sys.exit(f"cannot read: {e}")
    if not found:
        sys.exit("no descriptors in this capture: start capturing before you plug the phone in")
    print(json.dumps(found, indent=2))

if __name__ == "__main__":
    main()
