"""Simulated environment, matrix runner, candidate binding, deterministic reporter."""
import hashlib
import json
import pathlib
import re

from .environment import SimEnvironment, evaluate_scenario
from .errors import CandidateError, ProfileError, SimError
from .profiles import CALIBRATION_HEADER, ROOT, calibration_header, load_profiles
from .quirks import load_quirks
from .scenarios import load_scenarios

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
VERSION_RE = re.compile(r"^sha256:[0-9a-f]{64}$")


def exit_code_for(fail_count, unknown_count):
    """Simulator exit codes: 1 any FAIL, 2 no FAIL but some UNKNOWN, 0 all PASS."""
    if fail_count:
        return 1
    if unknown_count:
        return 2
    return 0

DEFAULT_AXES = {
    "kernel": ("2.0.17559.0", "latest documented Xbox 360 system software release (Wikipedia, accessed 2026-12-30)"),
    "dashboard": ("stock", "documented stock dashboard baseline; no mod dashboard behaviour sourced"),
    "mod": ("none", "unmodified baseline; no RGH/JTAG/softmod behaviour sourced"),
}


def build_axes(kernel=None, dashboard=None, mod=None):
    provided = {"kernel": kernel, "dashboard": dashboard, "mod": mod}
    axes = {}
    for name, (default, basis) in DEFAULT_AXES.items():
        val = provided[name]
        if val is None:
            axes[name] = {"value": default, "default": True, "basis": "default: " + basis}
        else:
            axes[name] = {"value": val, "default": False, "basis": "supplied on command line"}
    return axes


def bind_candidate(path):
    """Hash a plugin build file. Missing/unreadable/empty candidate is a binding error (exit 3)."""
    if path is None or str(path).strip() == "":
        raise CandidateError("no candidate file given")
    p = pathlib.Path(path)
    try:
        if not p.is_file():
            raise CandidateError(f"candidate file not found or not a regular file: {p}")
        h = hashlib.sha256()
        size = 0
        with p.open("rb") as f:
            while True:
                chunk = f.read(1 << 20)
                if not chunk:
                    break
                h.update(chunk)
                size += len(chunk)
    except OSError as e:
        raise CandidateError(f"cannot read candidate {p}: {e}") from e
    if size == 0:
        raise CandidateError(f"candidate file is empty: {p}")
    return {"file": str(p), "sha256": h.hexdigest(), "bytes": size}


def binding_errors(report):
    """Return why a simulator report is not a valid hash-bound release result, if anything."""
    bad = []
    if not isinstance(report, dict):
        return ["report is not an object"]
    cand = report.get("candidate")
    if not isinstance(cand, dict) or not isinstance(cand.get("file"), str) or not cand["file"]:
        bad.append("candidate file missing")
    if not isinstance(cand, dict) or not isinstance(cand.get("sha256"), str) or not SHA256_RE.fullmatch(cand["sha256"]):
        bad.append("candidate SHA-256 missing or malformed")
    for key in ("profile_set_version", "quirk_registry_version", "scenario_set_version"):
        v = report.get(key)
        if not isinstance(v, str) or not VERSION_RE.fullmatch(v):
            bad.append(f"{key} missing or malformed")
    return bad


def _select_profiles(profile_set, profile_names):
    available = sorted(profile_set["profiles"])
    if profile_names is None:
        selected = available
    else:
        if isinstance(profile_names, str):
            profile_names = [profile_names]
        names = [n.strip() for n in profile_names if isinstance(n, str) and n.strip()]
        unknown = [n for n in names if n not in available]
        if unknown:
            raise ProfileError("unknown profile(s): " + ", ".join(unknown) +
                               f" (available: {', '.join(available)})")
        selected = sorted(set(names))
    if not selected:
        raise ProfileError("no profiles selected")
    return selected


def evaluate_matrix(profile_set, registry, scenario_set, selected, faults="none", seed=42):
    """Evaluate the scenario set for selected board ids. Returns (matrix, totals)."""
    matrix, total = {}, {"PASS": 0, "FAIL": 0, "UNKNOWN": 0}
    for scenario in scenario_set["scenarios"]:
        row = {}
        active_faults = scenario.get("faults", []) if faults == "all" else []
        provision = scenario.get("provision", {})
        for board in selected:
            env = SimEnvironment(profile_set["profiles"][board], registry,
                                 provision=provision, active_faults=active_faults, seed=seed)
            result = evaluate_scenario(env, scenario)
            row[board] = {
                "status": result["status"],
                "reasons": result["reasons"],
                "quirks": result.get("quirks", []),
                "warnings": result.get("warnings", []),
                "evidence_level": "sim",
                "console_verified": False,
            }
            total[result["status"]] += 1
        matrix[scenario["id"]] = row
    return matrix, total


def run_matrix(root=ROOT, candidate_path=None, profile_names=None, kernel=None,
               dashboard=None, mod=None, faults="none", seed=42):
    """Run the scenario set against selected profiles. Returns a deterministic report."""
    if faults not in ("none", "all"):
        raise SimError("faults must be 'none' or 'all'")
    if not isinstance(seed, int) or isinstance(seed, bool):
        raise SimError("seed must be an integer")
    root = pathlib.Path(root)
    registry = load_quirks(root)
    profile_set = load_profiles(root, registry)
    scenario_set = load_scenarios(root)
    selected = _select_profiles(profile_set, profile_names)
    candidate = bind_candidate(candidate_path)
    axes = build_axes(kernel, dashboard, mod)

    matrix, total = evaluate_matrix(profile_set, registry, scenario_set, selected,
                                    faults=faults, seed=seed)
    exit_code = exit_code_for(total["FAIL"], total["UNKNOWN"])

    report = {
        "schema": "x360sim-matrix-v1",
        "simulated": True,
        "console_verified": False,
        "candidate": candidate,
        "profile_set_version": profile_set["version"],
        "quirk_registry_version": registry["version"],
        "scenario_set_version": scenario_set["version"],
        "faults": faults,
        "seed": seed,
        "axes": axes,
        "profiles": [{
            "board": board,
            "display_name": profile_set["profiles"][board]["display_name"],
            "calibration": calibration_header(profile_set["profiles"][board]),
        } for board in selected],
        "scenarios": [{
            "id": s["id"],
            "title": s["title"],
            "origin": s["origin"],
            "boundary": s["boundary"],
            "seeded": bool(s.get("seeded", False)),
        } for s in scenario_set["scenarios"]],
        "matrix": matrix,
        "summary": {
            "scenarios": len(scenario_set["scenarios"]),
            "profiles": len(selected),
            "PASS": total["PASS"],
            "FAIL": total["FAIL"],
            "UNKNOWN": total["UNKNOWN"],
            "exit_code": exit_code,
        },
        "exit_code": exit_code,
    }
    bad = binding_errors(report)
    if bad:
        raise SimError("internal binding error: " + "; ".join(bad))
    return report


def report_to_json(report):
    bad = binding_errors(report)
    if bad:
        raise SimError("cannot render report: " + "; ".join(bad))
    return json.dumps(report, indent=2, sort_keys=True, ensure_ascii=True)


def _terminal_field(value):
    """Single-line display text without control characters."""
    return "".join("?" if ord(c) < 32 or 0x7f <= ord(c) <= 0x9f else c for c in str(value))


def format_matrix(report):
    """Plain-text difference matrix. Rows are scenarios, columns are profiles."""
    bad = binding_errors(report)
    if bad:
        raise SimError("cannot render report: " + "; ".join(bad))
    cand = report["candidate"]
    profiles = [p["board"] for p in report["profiles"]]
    lines = [
        "Xbox 360 plugin simulator (SIMULATED; not console evidence)",
        f"Candidate: {_terminal_field(cand['file'])} sha256={cand['sha256']} bytes={cand['bytes']}",
        f"Profile set: {report['profile_set_version']}",
        f"Quirk registry: {report['quirk_registry_version']}",
        f"Scenario set: {report['scenario_set_version']}",
        f"Faults: {report['faults']}  Seed: {report['seed']}",
        "Axes: " + "  ".join(
            f"{k}={v['value']} ({'default' if v['default'] else 'cli'})" for k, v in report["axes"].items()),
        "Profiles: " + "; ".join(f"{p['board']} [{p['calibration']}]" for p in report["profiles"]),
        "",
    ]
    id_width = max([len("Scenario")] + [len(s["id"]) for s in report["scenarios"]])
    col_width = max([7] + [len(p) for p in profiles])
    header = "Scenario".ljust(id_width) + "  " + "  ".join(p.ljust(col_width) for p in profiles)
    lines.append(header)
    lines.append("-" * len(header))
    for s in report["scenarios"]:
        cells = [report["matrix"][s["id"]][p]["status"] for p in profiles]
        lines.append(s["id"].ljust(id_width) + "  " + "  ".join(c.ljust(col_width) for c in cells))
    summ = report["summary"]
    lines.extend([
        "",
        f"Summary: scenarios={summ['scenarios']} profiles={summ['profiles']} "
        f"PASS={summ['PASS']} FAIL={summ['FAIL']} UNKNOWN={summ['UNKNOWN']} exit={report['exit_code']}",
        "Non-PASS details:",
    ])
    for s in report["scenarios"]:
        for p in profiles:
            cell = report["matrix"][s["id"]][p]
            if cell["status"] == "PASS":
                continue
            why = "; ".join(cell["reasons"]) or "no reason recorded"
            q = ("; quirks=" + ",".join(cell["quirks"])) if cell.get("quirks") else ""
            w = ("; warnings=" + "; ".join(cell["warnings"])) if cell.get("warnings") else ""
            lines.append(f"  {s['id']} / {p}: {cell['status']} - {why}{q}{w}")
    return "\n".join(lines) + "\n"
