#!/usr/bin/env python3
"""Explain a capture of a phone tethering: how far startup got and whether packets parse.

Linux:   sudo modprobe usbmon
         sudo tcpdump -i usbmon0 -s 0 -w phone.pcap      (start this BEFORE plugging the phone in)
Windows: capture with Wireshark + USBPcap, starting before you plug in (pcap or pcapng both work)
Then:    python3 replay.py phone.pcap [--trace] [--json]
Captures hold your traffic: read them before sharing."""
import argparse, collections, json, pathlib, sys
_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
from t360.analyze import analyze
from t360.errors import ParseError

def replay(blob, device=None):
    found = analyze(blob, device)
    counts, errors = collections.Counter(), collections.Counter()
    for d in found:
        counts.update(d["counts"])
        errors.update(d["errors"])
    return {"counts": dict(counts), "errors": dict(errors), "devices": found}

def describe(res, trace=False):
    if not res["devices"]:
        return "No phone network function found. Start the capture before plugging in, with tethering on."
    out = []
    for d in res["devices"]:
        out.append(f"bus {d['bus']} device {d['device']}: {d['function']}"
                   + (" (composite)" if d["composite"] else ""))
        out += [f"  [{'ok' if ok else '--'}] {name}" for name, ok in d["stages"]]
        out.append(f"  packets: {d['counts']}  ARP: {d['arp_frames']}  lease: {d['lease'] or 'none'}")
        if d["bad_checksums"]:
            out.append(f"  DHCP packets with bad checksums: {d['bad_checksums']}")
        if d["errors"]:
            out.append(f"  PARSE ERRORS: {d['errors']}")
        if trace and d["rndis_requests"]:
            out.append("  RNDIS requests the host sent (send these from your driver and compare):")
            out += [f"    {r['request']}: {r['bytes']}" for r in d["rndis_requests"]]
    return "\n".join(out)

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("capture")
    ap.add_argument("--device", type=int)
    ap.add_argument("--trace", action="store_true", help="print the RNDIS request bytes")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    try:
        res = replay(pathlib.Path(a.capture).read_bytes(), a.device)
    except (ParseError, OSError) as e:
        sys.exit(f"cannot replay: {e}")
    print(json.dumps(res, indent=2) if a.json else describe(res, a.trace))
    return 0 if res["counts"].get("frames") and not res["errors"] else 1

if __name__ == "__main__":
    sys.exit(main())
