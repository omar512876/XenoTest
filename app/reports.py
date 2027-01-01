#!/usr/bin/env python3
"""Collect tester reports and build a board x phone matrix.

  pack   --board Jasper --dashboard 17559 --phone "Pixel 8" --build app.xex --log run.txt
         --result pass|fail [--descriptors phone.bin] -o report.zip
  matrix report1.zip report2.zip ... [--build app.xex]

Hashes detect altered or damaged files. They cannot prove a tester told the truth.
Logs can hold MAC or IP addresses: read them before sharing."""
import argparse, glob, hashlib, json, pathlib, re, sys, zipfile, zlib
_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
from t360 import usb
from t360.errors import ParseError

BOARDS = ["Xenon", "Zephyr", "Falcon", "Jasper", "Trinity", "Corona", "Winchester"]
LIMIT = 5_000_000
MAX_ARCHIVE = 2 * LIMIT + 1_000_000


def _safe_line(value):
    return "".join("?" if ord(c) < 32 or 0x7f <= ord(c) <= 0x9f else c for c in str(value))

def sha(b):
    return hashlib.sha256(b).hexdigest()

def _hash_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

def _pack_file(path, name):
    p = pathlib.Path(path)
    if p.stat().st_size > LIMIT:
        sys.exit(f"{name} is too large to pack")
    return p.read_bytes()


def pack(a):
    log = _pack_file(a.log, "log")
    if not log.strip():
        sys.exit("log is empty")
    files = {"log.txt": log}
    if a.descriptors:
        files["descriptors.bin"] = _pack_file(a.descriptors, "descriptors file")
    meta = {"board": a.board, "dashboard": a.dashboard, "phone": a.phone, "result": a.result,
            "build_sha256": _hash_file(a.build),
            "files": {k: sha(v) for k, v in files.items()}}
    with zipfile.ZipFile(a.out, "w") as z:
        z.writestr("report.json", json.dumps(meta, indent=2))
        for k, v in files.items():
            z.writestr(k, v)
    print("wrote", a.out)

def load(path):
    """Return report metadata, or raise ValueError. Nothing is extracted to disk."""
    try:
        if pathlib.Path(path).stat().st_size > MAX_ARCHIVE:
            raise ValueError("report archive is too large")
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            if len(names) > 10 or len(set(names)) != len(names):
                raise ValueError("unexpected zip entries")
            def read(name):
                if z.getinfo(name).file_size > LIMIT:
                    raise ValueError(f"{name} too large")
                return z.read(name)
            m = json.loads(read("report.json"))
            if m["board"] not in BOARDS or m["result"] not in ("pass", "fail"):
                raise ValueError("unknown board or result")
            if not all(isinstance(m[k], str) and m[k] for k in ("phone", "dashboard", "build_sha256")):
                raise ValueError("missing field")
            if any(len(m[k]) > 100 or any(ord(c) < 32 or 0x7f <= ord(c) <= 0x9f for c in m[k])
                   for k in ("phone", "dashboard")):
                raise ValueError("bad phone/dashboard text")
            if not isinstance(m.get("files"), dict):
                raise ValueError("missing field")
            if "log.txt" not in m["files"] or set(m["files"]) - {"log.txt", "descriptors.bin"}:
                raise ValueError("no log, or unexpected file")
            if not re.fullmatch(r"[0-9a-f]{64}", m["build_sha256"]):
                raise ValueError("bad build hash")
            data = {}
            for name, digest in m["files"].items():
                data[name] = read(name)
                if sha(data[name]) != digest:
                    raise ValueError(f"hash mismatch: {name}")
            m["usb"] = "-"
            if "descriptors.bin" in data:
                m["usb"] = usb.classify(usb.parse(data["descriptors.bin"]))[0]["function"] or "no network"
            return m
    except (KeyError, TypeError, AttributeError, OSError, EOFError, RuntimeError, NotImplementedError,
            RecursionError, zipfile.BadZipFile, zlib.error, ParseError, json.JSONDecodeError) as e:
        raise ValueError(f"invalid report: {e}") from e

def matrix(paths, build=None):
    cells, rejected, logs = {}, [], set()
    want = _hash_file(build) if build else None
    for p in paths:
        try:
            m = load(p)
        except ValueError as e:
            rejected.append((p, str(e)))
            continue
        if want and m["build_sha256"] != want:
            rejected.append((p, "different build"))
            continue
        if m["files"]["log.txt"] in logs:
            rejected.append((p, "same log as an earlier report"))
            continue
        logs.add(m["files"]["log.txt"])
        key = (m["build_sha256"][:8], m["phone"], m["usb"])
        cells.setdefault(key, {}).setdefault(m["board"], []).append(m["result"])
    lines = ["| build | phone | usb | " + " | ".join(BOARDS) + " |",
             "|" + "---|" * (3 + len(BOARDS))]
    for key, row in sorted(cells.items()):
        out = []
        for b in BOARDS:
            r = row.get(b, [])
            out.append(f"{r.count('pass')} pass / {r.count('fail')} fail" if r else "untested")
        lines.append("| " + " | ".join([k.replace("|", "/").replace("\n", " ").replace("\r", " ") for k in key] + out) + " |")
    return "\n".join(lines), rejected

def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pack")
    p.add_argument("--board", required=True, choices=BOARDS)
    for n in ("dashboard", "phone", "build", "log"):
        p.add_argument("--" + n, required=True)
    p.add_argument("--result", required=True, choices=["pass", "fail"])
    p.add_argument("--descriptors")
    p.add_argument("-o", "--out", required=True)
    m = sub.add_parser("matrix")
    m.add_argument("reports", nargs="+")
    m.add_argument("--build")
    a = ap.parse_args()
    if a.cmd == "pack":
        return pack(a)
    paths = [f for pattern in a.reports for f in (sorted(glob.glob(pattern)) or [pattern])]
    table, rejected = matrix(paths, a.build)
    print(table)
    for path, why in rejected:
        print(f"REJECTED {_safe_line(path)}: {_safe_line(why)}", file=sys.stderr)
    return 1 if rejected else 0

if __name__ == "__main__":
    sys.exit(main())
