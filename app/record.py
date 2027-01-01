#!/usr/bin/env python3
"""Fill a case file from real files, so you never type a hash.

  python3 record.py --new my/cases.json
  python3 record.py --cases my/cases.json --id my-console-1 --log run.txt --xex default.xex --packet release.zip
  python3 record.py --cases my/cases.json --id my-console-1 --log exit1.txt --xex default.xex --result ok

The first form makes a blank case file, the second attaches the main run log, the third
records one dashboard exit. Record failures too. Then: python3 harness.py --cases my/cases.json"""
import argparse, datetime, hashlib, pathlib, shutil, sys
import harness

def _case(cases, case_id):
    doc = harness.read_json(cases)
    found = [c for c in doc.get("cases", []) if isinstance(c, dict) and c.get("id") == case_id]
    if len(found) != 1:
        raise ValueError(f"need exactly one case with id {case_id!r}, found {len(found)}")
    return doc, found[0]

def _store(cases, log):
    p = pathlib.Path(log)
    if p.stat().st_size > harness.LIMIT:
        raise ValueError(f"log is too large (limit {harness.LIMIT} bytes)")
    data = p.read_bytes()
    if not data.strip():
        raise ValueError("log is empty")
    digest = hashlib.sha256(data).hexdigest()
    folder = pathlib.Path(cases).parent / "evidence"
    folder.mkdir(exist_ok=True)
    (folder / f"{digest}.log").write_bytes(data)
    return f"evidence/{digest}.log", digest

def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

def new(cases):
    cases = pathlib.Path(cases)
    if cases.exists():
        raise ValueError(f"{cases} already exists")
    cases.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(harness.HERE / "examples" / "console_case.template.json", cases)

def record(cases, case_id, log, xex, result, when=None):
    if result not in ("ok", "fail"):
        raise ValueError("result must be ok or fail")
    when = when or datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    if not harness.parse_time(when):
        raise ValueError("--time must look like 2026-12-29T14:30:00+01:00")
    doc, case = _case(cases, case_id)
    xex_sha = _sha(xex)
    ref, digest = _store(cases, log)
    exits = case["profile"].setdefault("dashboard_exits", [])
    if any(e.get("log_sha256") == digest for e in exits):
        raise ValueError("this exact log is already recorded; each exit needs its own log")
    exits.append({"time": when, "result": result, "log_ref": ref, "log_sha256": digest, "xex_sha256": xex_sha})
    harness.write_json(cases, doc)

def attach_run(cases, case_id, log, xex, packet):
    doc, case = _case(cases, case_id)
    xex_sha, packet_sha = _sha(xex), _sha(packet)
    ref, digest = _store(cases, log)
    case["evidence"].update(log_ref=ref, log_sha256=digest, xex_hash=xex_sha, zip_hash=packet_sha)
    harness.write_json(cases, doc)

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for n in ("new", "cases", "id", "log", "xex", "packet"):
        ap.add_argument("--" + n)
    ap.add_argument("--result", choices=["ok", "fail"])
    ap.add_argument("--time", help="when the exit happened (ISO); default now")
    a = ap.parse_args()
    try:
        if a.new:
            new(a.new)
            print("created", a.new, "- fill in the empty fields; _help lists the choices")
            return
        if not (a.cases and a.id and a.log and a.xex) or bool(a.result) == bool(a.packet):
            sys.exit(__doc__)
        if a.packet:
            attach_run(a.cases, a.id, a.log, a.xex, a.packet)
            print("run log attached")
        else:
            record(a.cases, a.id, a.log, a.xex, a.result, a.time)
            cand = harness.load_candidate()
            case = _case(a.cases, a.id)[1]
            _, counted, notes = harness.exit_gate(case["profile"], cand, pathlib.Path(a.cases).resolve().parent)
            print(f"recorded; {counted} of {cand['min_dashboard_exits']} exits now count")
            if not harness.is_current(cand) or cand["xex_sha256"] != _sha(a.xex):
                print("WARNING: this xex is not the current build (set_candidate.py), so it will not count")
    except (ValueError, OSError, KeyError, AttributeError) as e:
        sys.exit(f"not recorded: {e}")

if __name__ == "__main__":
    main()
