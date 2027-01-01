#!/usr/bin/env python3
"""Bind the harness to a build: python3 set_candidate.py --packet release.zip --xex default.xex
Retire it:                        python3 set_candidate.py --retire"""
import argparse, hashlib, sys
import harness

def _digest(path):
    if not path:
        return None
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def update(cand, packet=None, xex=None):
    if harness.is_current(cand):
        cand["superseded"] = cand.get("superseded", []) + [
            {k: cand[k] for k in ("packet_sha256", "xex_sha256")}]
    cand.update(packet_sha256=_digest(packet), xex_sha256=_digest(xex), current=bool(packet and xex))
    return cand

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--packet")
    ap.add_argument("--xex")
    ap.add_argument("--retire", action="store_true")
    a = ap.parse_args(argv)
    if a.retire == bool(a.packet or a.xex) or bool(a.packet) != bool(a.xex):
        sys.exit(__doc__)
    path = harness.DATA / "candidate.json"
    try:
        harness.write_json(path, update(harness.load_candidate(path), a.packet, a.xex))
    except (OSError, ValueError) as e:
        sys.exit(f"not changed: {e}")
    print("updated", path.name)

if __name__ == "__main__":
    main()
