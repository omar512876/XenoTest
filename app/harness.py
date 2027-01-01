#!/usr/bin/env python3
"""XenoTest host-only evidence gate. Anything less than full bound console evidence is UNKNOWN, FAIL or INVALID."""
import argparse, datetime, hashlib, itertools, json, math, pathlib, re, sys
HERE = pathlib.Path(__file__).resolve().parent.parent
DATA = HERE / "data"
LIMIT = 5_000_000

EVIDENCE_LEVELS = ["host", "sim", "synthetic", "user", "console"]
STAGES = ["install", "enumerate", "panel", "settings", "forwarding", "speed", "dashboard_exit"]
DESCRIPTORS = ["RNDIS", "NCM", "ECM", "composite", "MTP"]
INSTALL_TAXONOMY = ["clean", "missing_usbdsecpatch", "guide_injection_gated",
                    "wrong_path", "stale_files", "partial_copy", "unknown_step"]
REQUIRED_EVIDENCE = ["evidence_level", "zip_hash", "xex_hash", "stage", "guide", "phone_surface",
                     "console_surface", "dashboard_surface", "time", "log_ref"]
SURFACE_VALUES = ["observed", "not_touched", "not_observed"]
SURFACE_FIELDS = ["guide", "phone_surface", "console_surface", "dashboard_surface"]
# None means any non-empty text.
PROFILE_SCHEMA = {"board": ["xenon", "zephyr", "falcon", "jasper", "trinity", "corona", "winchester", "unknown"],
                  "exploit": ["badavatar", "badupdate", "rgh", "jtag", "devkit", "unknown"],
                  "kernel": ["exploitable", "retail_locked", "unknown"],
                  "dashboard": None,
                  "phone_descriptor": DESCRIPTORS,
                  "install": INSTALL_TAXONOMY,
                  "co_resident": ["none", "unknown"],
                  "source": ["reddit-user", "synthetic-fixture", "host-run"]}
TEXT_FIELDS = list(PROFILE_SCHEMA) + ["phone_enumeration", "forwarding", "event"]
INVALID = [("exploit", "badavatar", "kernel", "retail_locked", "BadAvatar needs exploitable kernel state"),
           ("phone_descriptor", "MTP", "install", "clean", "MTP-only descriptor cannot carry tethering cleanly"),
           ("board", "unknown", "exploit", "badavatar", "board must be known to claim exploit path")]

def _safe_line(value):
    """Keep terminal output free of control characters and line breaks."""
    return "".join("?" if ord(c) < 32 or 0x7f <= ord(c) <= 0x9f else c for c in str(value))


def read_json(path):
    """utf-8-sig: Windows Notepad adds a byte-order mark."""
    p = pathlib.Path(path)
    if p.stat().st_size > LIMIT:
        raise ValueError(f"{path} is too large")
    return json.loads(p.read_text(encoding="utf-8-sig"))

def write_json(path, doc):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(doc, indent=2) + "\n")

def load_candidate(path=DATA / "candidate.json"):
    c = read_json(path)
    floor, need = c.get("speed_floor_kbps"), c.get("min_dashboard_exits")
    if type(floor) not in (int, float) or type(need) is not int:
        raise ValueError(f"{path}: speed_floor_kbps and min_dashboard_exits must be numbers")
    c.setdefault("speed_floor_basis", "not stated")
    return c

def is_sha256(v):
    return isinstance(v, str) and re.fullmatch(r"[0-9a-f]{64}", v) is not None

def norm_hash(v):
    """PowerShell's Get-FileHash prints upper case."""
    return v.strip().lower() if isinstance(v, str) else v

def is_current(c):
    return c.get("current") is True and is_sha256(c.get("packet_sha256")) and is_sha256(c.get("xex_sha256"))

def log_problem(root, ref, digest):
    """None if ref is a non-empty file inside root with exactly this SHA-256."""
    digest = norm_hash(digest)
    if not isinstance(ref, str) or not ref:
        return "no log_ref"
    if not is_sha256(digest):
        return "log_sha256 is not a 64-character SHA-256"
    ref = ref.replace("\\", "/")
    if pathlib.PureWindowsPath(ref).anchor:      # /x, C:x, //server/share
        return "log_ref must be a path relative to the case folder"
    try:
        base = pathlib.Path(root).resolve()
        f = (base / ref).resolve()
        if base not in f.parents:
            return "log_ref points outside the case folder"
        if not f.is_file():
            return f"log file not found: {ref[:80]}"
        if f.stat().st_size > LIMIT:
            return "log file is too large"
        data = f.read_bytes()
    except (OSError, ValueError, RuntimeError):
        return "log_ref is not a usable path"
    if not data.strip():
        return "log file is empty"
    return None if hashlib.sha256(data).hexdigest() == digest else "log file changed: SHA-256 does not match"

def parse_time(v):
    if not isinstance(v, str):
        return None
    try:
        return datetime.datetime.fromisoformat(v.strip().replace("Z", "+00:00"))
    except ValueError:
        return None

def exit_gate(p, cand, root):
    """Return (state, counted, notes). Any failed exit of this build fails the gate."""
    exits, notes = p.get("dashboard_exits"), []
    if exits is None:
        exits = []
    if not isinstance(exits, list):
        return "UNKNOWN", 0, ["dashboard_exits must be a list; a yes/no value does not count"]
    logs, times, blocked = set(), set(), False
    for n, e in enumerate(exits, 1):
        if not isinstance(e, dict):
            blocked = True
            notes.append(f"exit #{n} is not a record")
            continue
        xex, result = norm_hash(e.get("xex_sha256")), e.get("result")
        result = result.strip().lower() if isinstance(result, str) else result
        same = is_current(cand) and xex == cand["xex_sha256"]
        if result == "fail" and same:
            return "FAIL", len(logs), [f"exit #{n} of this build failed"]
        if result == "fail" and is_sha256(xex) and is_current(cand):
            continue                    # a failure of some other build
        if result != "ok":
            blocked = True              # unreadable or unbound result: never ignore it
            notes.append(f"exit #{n} has no usable result or build hash")
            continue
        when = parse_time(e.get("time"))
        why = ("belongs to a different build" if not same else
               "time is not ISO format" if not when else
               log_problem(root, e.get("log_ref"), e.get("log_sha256")))
        if not why and (norm_hash(e["log_sha256"]) in logs or when in times):
            why = "repeats an earlier log or time"
        if why:
            notes.append(f"exit #{n} not counted: {why}")
            continue
        logs.add(norm_hash(e["log_sha256"]))
        times.add(when)
    need = max(2, cand["min_dashboard_exits"])
    if len(logs) >= need and not blocked:
        return "PASS", len(logs), notes
    return "UNKNOWN", len(logs), [f"{len(logs)} of {need} dashboard exits counted"] + notes

def shape_errors(case):
    """Wrong types are INVALID input, reported rather than crashing."""
    if not isinstance(case, dict):
        return ["case is not an object"]
    bad = [f"{k} must be text" for k in ("id", "title") if not isinstance(case.get(k), str) or not case.get(k)]
    for k in ("profile", "evidence"):
        if not isinstance(case.get(k), dict):
            bad.append(f"{k} must be an object")
    req = case.get("required_evidence", [])
    if not isinstance(req, list) or not all(isinstance(x, str) for x in req):
        bad.append("required_evidence must be a list of names")
    if bad:
        return bad
    bad += [f"profile.{k} must be text" for k in TEXT_FIELDS
            if not isinstance(case["profile"].get(k), (str, type(None)))]
    bad += [f"evidence.{k} must be text" for k in REQUIRED_EVIDENCE + ["log_sha256"]
            if not isinstance(case["evidence"].get(k), (str, type(None)))]
    return bad

def normalize(p, ev):
    """Forgive case and stray spaces in fixed-choice and hash fields."""
    p, ev = dict(p), dict(ev)
    def pick(d, key, allowed):
        v = d.get(key)
        if isinstance(v, str):
            d[key] = next((a for a in allowed if a.lower() == v.strip().lower()), v)
    for key, allowed in PROFILE_SCHEMA.items():
        if allowed:
            pick(p, key, allowed)
    pick(p, "phone_enumeration", ["enumerates", "stuck_starting", "no_panel", "after_boot"])
    pick(p, "forwarding", ["ok", "broken"])
    pick(ev, "evidence_level", EVIDENCE_LEVELS)
    pick(ev, "stage", STAGES)
    for f in SURFACE_FIELDS:
        pick(ev, f, SURFACE_VALUES)
    for f in ("zip_hash", "xex_hash", "log_sha256"):
        ev[f] = norm_hash(ev.get(f))
    return p, ev

def gates(p, cand, root):
    """Return ({gate: state}, [what is wrong])."""
    g, why = {}, []
    g["panel"] = {"enumerates": "PASS", "stuck_starting": "FAIL", "no_panel": "FAIL"}.get(
        p.get("phone_enumeration"), "UNKNOWN")
    if p.get("settings_entry") is False:
        g["panel"] = "FAIL"
    if g["panel"] != "PASS":
        why.append(f"panel {g['panel']}: phone_enumeration is {p.get('phone_enumeration')!r} (needs 'enumerates')"
                   + ("; settings_entry is false" if p.get("settings_entry") is False else ""))
    s, floor = p.get("throughput_kbps"), cand["speed_floor_kbps"]
    try:
        speed_ok = type(s) in (int, float) and math.isfinite(s) and s >= 0
    except OverflowError:
        speed_ok = False
    if not speed_ok:
        g["speed"] = "UNKNOWN"
        why.append("speed UNKNOWN: throughput_kbps must be a number without quotes")
    else:
        g["speed"] = "PASS" if s >= floor else "FAIL"
        if s < floor:
            why.append(f"speed FAIL: {s} kbps is below the {floor} kbps floor")
    g["forwarding"] = {"ok": "PASS", "broken": "FAIL"}.get(p.get("forwarding"), "UNKNOWN")
    if p.get("install") == "missing_usbdsecpatch":
        g["forwarding"] = "FAIL"
    if g["forwarding"] != "PASS":
        why.append(f"forwarding {g['forwarding']}: set forwarding to 'ok' or 'broken' from what you saw"
                   + ("; install is missing usbdsecpatch" if p.get("install") == "missing_usbdsecpatch" else ""))
    g["dashboard_exit"], _, notes = exit_gate(p, cand, root)
    if p.get("event") == "dashboard_exit_black_redring":
        repro = p.get("candidate_build") and p.get("repro_steps")
        g["dashboard_exit"] = "FAIL" if repro else "UNKNOWN"
        notes = notes + ["a black screen / red ring on dashboard exit was reported"]
    if g["dashboard_exit"] != "PASS":
        why += [f"dashboard_exit {g['dashboard_exit']}: {n}" for n in notes] or ["dashboard_exit not shown"]
    return g, why

def evaluate(case, candidate=None, root=HERE):
    cand = candidate or load_candidate()
    broken = shape_errors(case)
    if broken:
        name = case.get("id") if isinstance(case, dict) else None
        return {"id": str(name), "title": "", "status": "INVALID", "expected": None, "gates": {},
                "signals": [], "reasons": broken, "blockers": broken,
                "evidence": dict.fromkeys(REQUIRED_EVIDENCE), "profile": {},
                "dashboard_exits_counted": 0, "hardware_claim": False}
    p, ev = normalize(case["profile"], case["evidence"])
    inv = [w for f1, v1, f2, v2, w in INVALID if p.get(f1) == v1 and p.get(f2) == v2]
    missing, block = [], []

    def lack(name, advice):
        missing.append(name)
        block.append(advice)

    def choose(key, value, allowed):
        if value in (None, ""):
            lack(key, f"evidence.{key} is empty: one of {', '.join(allowed)}")
        elif value not in allowed:
            lack(key + "(valid)", f"evidence.{key} {value[:40]!r} is not one of {', '.join(allowed)}")

    choose("evidence_level", ev.get("evidence_level"), EVIDENCE_LEVELS)
    choose("stage", ev.get("stage"), STAGES)
    for f in SURFACE_FIELDS:
        choose(f, ev.get(f), SURFACE_VALUES)
    for field, key in (("zip_hash", "packet_sha256"), ("xex_hash", "xex_sha256")):
        if not ev.get(field):
            lack(field, f"evidence.{field} is empty: record.py fills it from your file")
        elif not is_sha256(ev[field]) or ev[field] != cand.get(key):
            lack(field + "(candidate mismatch)", f"evidence.{field} is not the current build"
                 + ("" if is_current(cand) else " (none is set: run set_candidate.py)"))
    if not parse_time(ev.get("time")):
        lack("time(valid ISO)", "evidence.time must look like 2026-12-29T14:30:00+01:00")
    if not ev.get("log_ref"):
        lack("log_ref", "evidence.log_ref is empty: record.py attaches your run log")
    for f, allowed in PROFILE_SCHEMA.items():
        v = p.get(f)
        if f in p and (v is None or (allowed and v not in allowed) or (not allowed and not v.strip())):
            lack(f + "(valid)", f"profile.{f} is {str(v)[:40]!r}" +
                 (f": one of {', '.join(allowed)}" if allowed else ": must not be empty"))
    for f in case.get("required_evidence", []):
        if not p.get(f):
            lack(f, f"profile.{f} is required by this case")
    g, why = gates(p, cand, root)
    synthetic = ev.get("evidence_level") == "synthetic" or p.get("source") == "synthetic-fixture"
    if synthetic:
        block.append("synthetic evidence never PASSes: use source 'host-run' for real runs")
    if not is_current(cand):
        block.append("no current build: run set_candidate.py")
    if ev.get("evidence_level") in EVIDENCE_LEVELS and ev["evidence_level"] != "console":
        block.append("release PASS needs evidence_level 'console'")
    unseen = [f for f in ("console_surface", "dashboard_surface") if ev.get(f) != "observed"]
    if unseen:
        block.append("must be 'observed': " + ", ".join(unseen))
    log = log_problem(root, ev.get("log_ref"), ev.get("log_sha256"))
    if ev.get("log_ref") and log:
        block.append("run log: " + log)

    if inv:
        status, reasons = "INVALID", inv
    elif missing:
        status, reasons = "UNKNOWN", ["missing evidence: " + ", ".join(sorted(set(missing)))]
    elif synthetic:
        status, reasons = "UNKNOWN", ["synthetic evidence never PASS"]
    elif not is_current(cand):
        status, reasons = "UNKNOWN", ["no current candidate: identity is superseded"]
    elif "FAIL" in g.values():
        status, reasons = "FAIL", []
    elif "UNKNOWN" in g.values():
        status, reasons = "UNKNOWN", ["open gate(s): " + ", ".join(k for k, v in g.items() if v == "UNKNOWN")]
    elif ev["evidence_level"] != "console":
        status, reasons = "UNKNOWN", ["release PASS needs console evidence"]
    elif unseen:
        status, reasons = "UNKNOWN", ["console and dashboard must be observed"]
    elif log:
        status, reasons = "UNKNOWN", ["run log: " + log]
    else:
        status, reasons = "PASS", []
    return {"id": case["id"], "title": case["title"], "status": status, "expected": case.get("expected"),
            "gates": g, "signals": [f"{k}={v}" for k, v in g.items() if v != "PASS"], "reasons": reasons,
            "blockers": [] if status == "PASS" else inv + block + why,
            "evidence": {f: ev.get(f) for f in REQUIRED_EVIDENCE}, "profile": p,
            "dashboard_exits_counted": exit_gate(p, cand, root)[1], "hardware_claim": False}

def pairwise_rows():
    """Pairwise coverage board x descriptor x install + mandatory rows."""
    boards, installs = ["corona", "unknown"], INSTALL_TAXONOMY[:3]
    rows = [{"board": b, "phone_descriptor": d, "install": i, "cell": "NOT_RUN"}
            for b, d, i in itertools.product(boards, DESCRIPTORS, installs)]
    mandatory = [{"board": "corona", "phone_descriptor": d, "install": "clean",
                  "cell": "NOT_RUN", "mandatory": True} for d in DESCRIPTORS]
    return {"pairwise_count": len(rows), "mandatory_rows": mandatory, "rows": rows}

def run(cases, candidate=None, root=HERE):
    cand = candidate or load_candidate()
    return {"candidate": cand, "host_only": True, "schema": "ori-v5+kai-gate+sha256-binding",
            "results": [evaluate(c, cand, root) for c in cases], "coverage": pairwise_rows()}

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cases", default=str(DATA / "cases.json"))
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    path = pathlib.Path(a.cases)
    try:
        doc = read_json(path)
        if not isinstance(doc, dict) or not isinstance(doc.get("cases"), list) or not doc["cases"]:
            raise ValueError('expected {"cases": [ ... ]} with at least one case')
        out = run(doc["cases"], root=path.resolve().parent)
    except (OSError, ValueError) as e:
        print(f"cannot load {_safe_line(path)}: {_safe_line(e)}", file=sys.stderr)
        return 2
    if a.json:
        print(json.dumps(out, indent=2))
    else:
        c = out["candidate"]
        ident = f"xex {c['xex_sha256'][:8]}" if is_current(c) else "NO CURRENT CANDIDATE"
        print(f"XenoTest harness v5 - {ident} (host-only check; no console hardware tested)")
        print(f"speed floor {c['speed_floor_kbps']} kbps: {_safe_line(c['speed_floor_basis'])}; "
              f"dashboard exits required: {c['min_dashboard_exits']}")
        shipped = path.resolve() == (DATA / "cases.json")
        for r in out["results"]:
            print(f"{r['status']:7} {_safe_line(r['id'])}" + (f"  {r['gates']}" if shipped else ""))
            if not shipped:
                print("".join(f"    - {_safe_line(b)}\n" for b in r["blockers"]), end="")
        if shipped:
            print("Sample cases. Use --json for details.")
    return 0 if all(r["status"] == (r["expected"] or "PASS") for r in out["results"]) else 1

if __name__ == "__main__":
    sys.exit(main())
