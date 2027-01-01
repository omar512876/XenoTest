"""Compare the recorded Falcon console case with the simulated Falcon profile."""
import hashlib
import json
import math
import pathlib
import re

import harness

from .engine import CALIBRATION_HEADER, DEFAULT_AXES, bind_candidate, evaluate_matrix
from .errors import CalibrationError, CandidateError, SimError
from .profiles import ROOT, calibration_header, load_profiles
from .quirks import load_quirks
from .scenarios import load_scenarios

CALIBRATION_SCHEMA = "x360sim-calibration-v1"
SUMMARY_SCHEMA = "x360sim-console-summary-v1"
CALIBRATION_BOARD = "falcon"
RECORDED_STATUSES = ("PASS", "FAIL", "UNKNOWN")
VERSION_RE = re.compile(r"^sha256:[0-9a-f]{64}$")

# Exit codes: 0 MATCH, 1 MISMATCH, 2 INCOMPLETE, 3 error.


MAX_FILE_BYTES = 5_000_000


def _read_json(path, label="console case file"):
    try:
        p = pathlib.Path(path)
        if p.stat().st_size > MAX_FILE_BYTES:
            raise CalibrationError(f"{label} {path} is too large")
        raw = p.read_text(encoding="utf-8-sig")
    except CalibrationError:
        raise
    except (OSError, UnicodeError) as e:
        raise CalibrationError(f"cannot read {label} {path}: {e}") from e
    try:
        return json.loads(raw)
    except ValueError as e:
        raise CalibrationError(f"{label} {path}: invalid JSON: {e}") from e


def _nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def _file_sha256(path):
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError as e:
        raise CalibrationError(f"cannot read {path}: {e}") from e


def _validate_transfer(transfer, where="profile.transfer"):
    if not isinstance(transfer, dict):
        raise CalibrationError(f"{where} must be an object when present")
    method, medium, kbps = transfer.get("method"), transfer.get("medium"), transfer.get("throughput_kbps")
    if not _nonempty(method) or not _nonempty(medium):
        raise CalibrationError(f"{where} needs non-empty text method and medium")
    if (not isinstance(kbps, (int, float)) or isinstance(kbps, bool)
            or not math.isfinite(kbps) or kbps <= 0):
        raise CalibrationError(f"{where}.throughput_kbps must be a positive number")
    return {"method": method.strip(), "medium": medium.strip(), "throughput_kbps": kbps}


def load_recorded_case(path, board=CALIBRATION_BOARD, case_id=None, doc=None):
    """Load and hash-check one recorded console case. Returns normalized profile/evidence."""
    path = pathlib.Path(path)
    doc = _read_json(path) if doc is None else doc
    if isinstance(doc, dict) and isinstance(doc.get("cases"), list):
        cases = doc["cases"]
    elif isinstance(doc, dict) and ("profile" in doc or "evidence" in doc):
        cases = [doc]
    else:
        raise CalibrationError(
            f"{path}: expected a console case object or an object with a cases list")
    if not cases:
        raise CalibrationError(f"{path}: cases list is empty")

    if case_id is not None:
        chosen = [c for c in cases if isinstance(c, dict) and c.get("id") == case_id]
        if not chosen:
            raise CalibrationError(f"{path}: no case with id {case_id!r}")
        if len(chosen) > 1:
            raise CalibrationError(f"{path}: duplicate case id {case_id!r}")
        selected = chosen[0]
    else:
        matches = []
        for c in cases:
            if not isinstance(c, dict):
                continue
            profile = c.get("profile") if isinstance(c.get("profile"), dict) else {}
            value = profile.get("board")
            if isinstance(value, str) and value.strip().lower() == board:
                matches.append(c)
        if not matches:
            raise CalibrationError(f"{path}: no recorded case for board {board!r}")
        if len(matches) > 1:
            ids = ", ".join(str(c.get("id")) for c in matches)
            raise CalibrationError(
                f"{path}: multiple recorded cases for board {board!r} ({ids}); use --case-id")
        selected = matches[0]

    broken = harness.shape_errors(selected)
    if broken:
        raise CalibrationError(
            f"{path}: case {selected.get('id')!r} is malformed: " + "; ".join(broken))
    profile, evidence = harness.normalize(selected["profile"], selected["evidence"])
    where = f"{path}: case {selected.get('id')!r}"

    if evidence.get("evidence_level") != "console":
        raise CalibrationError(
            f"{where}: evidence_level is {evidence.get('evidence_level')!r}; calibration requires "
            "a real recorded console case (evidence_level 'console')")
    if profile.get("source") == "synthetic-fixture":
        raise CalibrationError(f"{where}: synthetic-fixture is never calibration evidence")
    if not _nonempty(profile.get("board")):
        raise CalibrationError(f"{where}: profile.board is missing")
    if profile.get("board") != board:
        raise CalibrationError(
            f"{where}: board is {profile.get('board')!r}; calibration expects {board!r}")
    for field in ("xex_hash", "zip_hash"):
        if not harness.is_sha256(evidence.get(field)):
            raise CalibrationError(
                f"{where}: evidence.{field} must be a full 64-character SHA-256 bound to the "
                "recorded build")
    if not harness.parse_time(evidence.get("time")):
        raise CalibrationError(f"{where}: evidence.time must be an ISO time")
    for field in ("console_surface", "dashboard_surface"):
        if evidence.get(field) != "observed":
            raise CalibrationError(
                f"{where}: evidence.{field} is {evidence.get(field)!r}; a recorded console case "
                "needs console_surface and dashboard_surface 'observed'")
    for field in ("guide", "phone_surface"):
        if evidence.get(field) not in harness.SURFACE_VALUES:
            raise CalibrationError(
                f"{where}: evidence.{field} is {evidence.get(field)!r}; expected one of "
                f"{', '.join(harness.SURFACE_VALUES)}")
    log_problem = harness.log_problem(path.parent, evidence.get("log_ref"), evidence.get("log_sha256"))
    if log_problem:
        raise CalibrationError(f"{where}: run log is not valid recorded evidence: {log_problem}")
    return {
        "provenance": "console-case",
        "source": None,
        "provenance_note": None,
        "file": str(path),
        "sha256": _file_sha256(path),
        "dir": path.parent,
        "case": selected,
        "profile": profile,
        "evidence": evidence,
        "summary_exits": None,
    }


def load_console_summary(path, board=CALIBRATION_BOARD, case_id=None, doc=None):
    """Load a text-only Falcon case summary (no logs or hashes)."""
    path = pathlib.Path(path)
    doc = _read_json(path) if doc is None else doc
    where = f"{path}: console summary"
    if not isinstance(doc, dict) or doc.get("schema") != SUMMARY_SCHEMA:
        raise CalibrationError(f"{where}: schema must be {SUMMARY_SCHEMA!r}")
    for key in ("provenance", "source"):
        if not _nonempty(doc.get(key)):
            raise CalibrationError(f"{where}: {key} must be non-empty text")
    case = doc.get("case")
    if not isinstance(case, dict):
        raise CalibrationError(f"{where}: case must be an object")
    for key in ("id", "title"):
        if not _nonempty(case.get(key)):
            raise CalibrationError(f"{where}: case.{key} must be non-empty text")
    if case_id is not None and case["id"] != case_id:
        raise CalibrationError(f"{where}: no case with id {case_id!r}")
    board_value = case.get("board")
    if not isinstance(board_value, str) or board_value.strip().lower() != board:
        raise CalibrationError(
            f"{where}: case.board is {board_value!r}; calibration expects {board!r}")
    for key in ("kernel_version", "mod", "dashboard"):
        if not _nonempty(case.get(key)):
            raise CalibrationError(f"{where}: case.{key} must be non-empty text")
    exits = case.get("dashboard_exits")
    if exits is not None:
        if not isinstance(exits, dict):
            raise CalibrationError(f"{where}: case.dashboard_exits must be an object with ok/total")
        ok, total = exits.get("ok"), exits.get("total")
        for name, val in (("ok", ok), ("total", total)):
            if not isinstance(val, int) or isinstance(val, bool) or val < 0:
                raise CalibrationError(f"{where}: case.dashboard_exits.{name} must be a non-negative integer")
        if ok > total:
            raise CalibrationError(f"{where}: case.dashboard_exits.ok cannot exceed total")
        exits = {"ok": ok, "total": total}
    transfer = case.get("transfer")
    if transfer is not None:
        transfer = _validate_transfer(transfer, f"{where}: case.transfer")
    observed = case.get("observed_scenarios", {})
    if not isinstance(observed, dict):
        raise CalibrationError(f"{where}: case.observed_scenarios must be an object")
    profile = {
        "board": board,
        "dashboard": case["dashboard"].strip(),
        "kernel_version": case["kernel_version"].strip(),
        "mod": case["mod"].strip(),
        "observed_scenarios": observed,
        "transfer": transfer,
    }
    return {
        "provenance": "prose-summary",
        "source": doc["source"].strip(),
        "provenance_note": doc["provenance"].strip(),
        "file": str(path),
        "sha256": _file_sha256(path),
        "dir": None,
        "case": {"id": case["id"], "title": case["title"]},
        "profile": profile,
        "evidence": {"evidence_level": "reported-summary"},
        "summary_exits": exits,
    }


def extract_additive_fields(profile, allowed_scenario_ids):
    """Read the optional calibration fields v5 does not have slots for."""
    kernel_version = profile.get("kernel_version")
    if kernel_version is not None and not _nonempty(kernel_version):
        raise CalibrationError("profile.kernel_version must be non-empty text when present")
    mod = profile.get("mod")
    if mod is not None and not _nonempty(mod):
        raise CalibrationError("profile.mod must be non-empty text when present")

    observed = profile.get("observed_scenarios", {})
    if not isinstance(observed, dict):
        raise CalibrationError(
            "profile.observed_scenarios must be an object mapping scenario id to PASS/FAIL/UNKNOWN")
    outcomes = {}
    for scenario_id, status in observed.items():
        if scenario_id not in allowed_scenario_ids:
            raise CalibrationError(
                f"profile.observed_scenarios references unknown board scenario {scenario_id!r}")
        if not isinstance(status, str) or status.strip().upper() not in RECORDED_STATUSES:
            raise CalibrationError(
                f"profile.observed_scenarios[{scenario_id!r}] must be PASS, FAIL or UNKNOWN")
        outcomes[scenario_id] = status.strip().upper()

    transfer = profile.get("transfer")
    if transfer is not None:
        transfer = _validate_transfer(transfer, "profile.transfer")

    dashboard = profile.get("dashboard")
    dashboard = dashboard.strip() if _nonempty(dashboard) and dashboard.strip().lower() != "unknown" else None
    return {
        "kernel_version": kernel_version.strip() if kernel_version else None,
        "mod": mod.strip() if mod else None,
        "dashboard": dashboard,
        "observed_scenarios": outcomes,
        "transfer": transfer,
    }


def _record_outcome(outcomes, scenario_id, status, basis, extra_notes=()):
    prior = outcomes.get(scenario_id)
    if prior and prior["status"] != status:
        raise CalibrationError(
            f"conflicting recorded outcomes for scenario {scenario_id!r}: "
            f"{prior['basis']} says {prior['status']} but {basis} says {status}")
    outcomes[scenario_id] = {"status": status, "basis": basis, "notes": list(extra_notes)}


def _record_transfer_and_observed(outcomes, additive):
    transfer = additive["transfer"]
    if transfer is not None:
        method, medium = transfer["method"].lower(), transfer["medium"].lower()
        if method == "ftp" and medium == "ethernet":
            _record_outcome(outcomes, "wired_ethernet_baseline", "PASS",
                            f"recorded {transfer['method']} transfer over {transfer['medium']}")
    for scenario_id, status in additive["observed_scenarios"].items():
        _record_outcome(outcomes, scenario_id, status, "profile.observed_scenarios")


def recorded_outcomes(profile, evidence, additive, case_dir):
    """Map recorded console evidence to shared simulator scenario ids."""
    outcomes = {}
    exits = profile.get("dashboard_exits")
    if exits is not None:
        if not isinstance(exits, list):
            raise CalibrationError("profile.dashboard_exits must be a list")
        exit_candidate = {
            "current": True,
            "packet_sha256": evidence["zip_hash"],
            "xex_sha256": evidence["xex_hash"],
            "min_dashboard_exits": 3,
        }
        state, counted, exit_notes = harness.exit_gate(profile, exit_candidate, case_dir)
        _record_outcome(outcomes, "dashboard_exit_clean_x3", state,
                        f"v5 exit_gate over {len(exits)} recorded dashboard exit(s), {counted} counted",
                        exit_notes)
    _record_transfer_and_observed(outcomes, additive)
    return outcomes


def summary_outcomes(recorded, additive):
    """Map the text-only case summary to shared scenario ids (no logs or hashes claimed)."""
    outcomes = {}
    exits = recorded.get("summary_exits")
    if exits is not None:
        ok, total = exits["ok"], exits["total"]
        if total >= 3 and ok == total:
            status = "PASS"
        elif ok < total:
            status = "FAIL"
        else:
            status = "UNKNOWN"
        _record_outcome(
            outcomes, "dashboard_exit_clean_x3", status,
            f"recorded summary: {ok}/{total} dashboard exits ok",
            [recorded["provenance_note"]])
    _record_transfer_and_observed(outcomes, additive)
    return outcomes


def load_limitations(root):
    """Load written mismatch explanations (known simulator limitations) if present."""
    path = pathlib.Path(root) / "calibration" / "limitations.json"
    if not path.is_file():
        return {}
    doc = _read_json(path, "limitations file")
    if not isinstance(doc, dict) or doc.get("schema") != 1 or not isinstance(doc.get("limitations"), list):
        raise CalibrationError(f"{path}: expected an object with schema 1 and a limitations list")
    found = {}
    for i, entry in enumerate(doc["limitations"]):
        where = f"{path}: limitations[{i}]"
        if not isinstance(entry, dict):
            raise CalibrationError(f"{where}: entry must be an object")
        for key in ("scenario", "board", "status", "explanation", "source"):
            if not _nonempty(entry.get(key)):
                raise CalibrationError(f"{where}: {key} must be non-empty text")
        key = (entry["board"], entry["scenario"])
        if key in found:
            raise CalibrationError(f"{where}: duplicate limitation for {key[0]}/{key[1]}")
        found[key] = {
            "status": entry["status"], "explanation": entry["explanation"], "source": entry["source"],
        }
    return found


def calibration_axes(kernel_version=None, dashboard=None, mod=None):
    supplied = {
        "kernel": (kernel_version, "recorded console case: profile.kernel_version"),
        "dashboard": (dashboard, "recorded console case: profile.dashboard"),
        "mod": (mod, "recorded console case: profile.mod"),
    }
    axes = {}
    for name, (default, basis) in DEFAULT_AXES.items():
        value, source = supplied[name]
        if value is None:
            axes[name] = {"value": default, "default": True, "basis": "default: " + basis}
        else:
            axes[name] = {"value": value, "default": False, "basis": source}
    return axes


def _unmodelled(profile, additive, transfer):
    notes = []
    if transfer is not None:
        notes.append(
            f"recorded transfer: {transfer['method']} {transfer['throughput_kbps']} kbps over "
            f"{transfer['medium']}; the simulator has no throughput/FTP model, so transfer speed "
            "is not compared")
    if additive["kernel_version"] is None:
        notes.append(
            "recorded case has no profile.kernel_version (v5 profile.kernel only allows "
            "exploitable/retail_locked/unknown); simulation used the default kernel axis")
    if additive["mod"] is None:
        notes.append(
            "recorded case has no profile.mod (v5 profile.exploit has no softmod value); "
            "simulation used the default mod axis")
    if additive["dashboard"] is None:
        notes.append("recorded case has no profile.dashboard value; simulation used the default dashboard axis")
    tp = profile.get("throughput_kbps")
    if isinstance(tp, (int, float)) and not isinstance(tp, bool):
        notes.append(
            f"recorded profile.throughput_kbps={tp} (v5 phone-tethering speed field) has no shared "
            "board scenario; transfer speed is not modelled")
    if profile.get("phone_enumeration") is not None:
        notes.append(
            f"recorded profile.phone_enumeration={profile.get('phone_enumeration')} is a phone-side "
            "state outside board-profile scenarios")
    if profile.get("forwarding") is not None:
        notes.append(f"recorded profile.forwarding={profile.get('forwarding')} has no shared board scenario")
    return notes


def calibration_binding_errors(report):
    """Return why a calibration report is not properly hash/version bound, if anything."""
    bad = []
    if not isinstance(report, dict):
        return ["report is not an object"]
    rc = report.get("recorded_case")
    cand = report.get("candidate")
    if not isinstance(rc, dict):
        bad.append("recorded_case missing")
    elif rc.get("provenance") == "prose-summary":
        if not isinstance(rc.get("sha256"), str) or not harness.is_sha256(rc["sha256"]):
            bad.append("recorded_case.sha256 missing or malformed")
        for key in ("xex_hash", "zip_hash", "log_sha256"):
            if rc.get(key) is not None:
                bad.append(f"recorded_case.{key} must be null for a prose summary")
        if not isinstance(cand, dict) or cand.get("source") != "prose-summary-no-build-hash":
            bad.append("candidate source must be prose-summary-no-build-hash")
    else:
        for key in ("sha256", "xex_hash", "zip_hash", "log_sha256"):
            if not isinstance(rc.get(key), str) or not harness.is_sha256(rc[key]):
                bad.append(f"recorded_case.{key} missing or malformed")
        if not isinstance(cand, dict):
            bad.append("candidate missing")
        else:
            for key in ("xex_sha256", "zip_sha256"):
                if not isinstance(cand.get(key), str) or not harness.is_sha256(cand[key]):
                    bad.append(f"candidate.{key} missing or malformed")
            if cand.get("source") == "local-file+recorded-case":
                if not isinstance(cand.get("file"), str) or not cand["file"]:
                    bad.append("candidate file missing")
                if not isinstance(cand.get("sha256"), str) or not harness.is_sha256(cand["sha256"]):
                    bad.append("candidate sha256 missing or malformed")
    for key in ("profile_set_version", "quirk_registry_version", "scenario_set_version"):
        value = report.get(key)
        if not isinstance(value, str) or not VERSION_RE.fullmatch(value):
            bad.append(f"{key} missing or malformed")
    return bad


def calibrate(root=ROOT, console_case=None, case_id=None, candidate_path=None, seed=42):
    """Compare a recorded Falcon console case with the simulated Falcon profile."""
    if not isinstance(seed, int) or isinstance(seed, bool):
        raise SimError("seed must be an integer")
    if console_case is None or str(console_case).strip() == "":
        raise CalibrationError("no console case file given")
    root = pathlib.Path(root)
    registry = load_quirks(root)
    profile_set = load_profiles(root, registry)
    scenario_set = load_scenarios(root)
    if CALIBRATION_BOARD not in profile_set["profiles"]:
        raise CalibrationError(f"no {CALIBRATION_BOARD} profile loaded")
    case_path = pathlib.Path(console_case)
    doc = _read_json(case_path)
    if isinstance(doc, dict) and doc.get("schema") == SUMMARY_SCHEMA:
        recorded = load_console_summary(case_path, case_id=case_id, doc=doc)
    else:
        recorded = load_recorded_case(case_path, case_id=case_id, doc=doc)
    profile, evidence = recorded["profile"], recorded["evidence"]
    is_summary = recorded["provenance"] == "prose-summary"

    base_ids = {s["id"] for s in scenario_set["base"]}
    additive = extract_additive_fields(profile, base_ids)
    surfaces = None
    if is_summary:
        recorded_notes = [recorded["provenance_note"]]
        outcomes = summary_outcomes(recorded, additive)
    else:
        recorded_notes = []
        outcomes = recorded_outcomes(profile, evidence, additive, recorded["dir"])
        surfaces = {f: evidence.get(f) for f in
                    ("guide", "phone_surface", "console_surface", "dashboard_surface")}
        unobserved = [f for f in ("guide", "phone_surface") if surfaces[f] != "observed"]
        if unobserved:
            recorded_notes.append(
                "surfaces not observed in this recorded case: " + ", ".join(unobserved) +
                " (calibration only compares recorded outcomes)")

    local_candidate = None
    if candidate_path is not None:
        if is_summary:
            raise CalibrationError(
                "--candidate cannot be bound to a prose-only case summary (no recorded build hash)")
        local_candidate = bind_candidate(candidate_path)
        if local_candidate["sha256"] != evidence["xex_hash"]:
            raise CandidateError(
                f"--candidate SHA-256 {local_candidate['sha256']} does not match the recorded case "
                f"evidence.xex_hash {evidence['xex_hash']}")
    if is_summary:
        candidate = {"source": "prose-summary-no-build-hash", "xex_sha256": None, "zip_sha256": None}
    else:
        candidate = {
            "source": "local-file+recorded-case" if local_candidate else "recorded-console-case",
            "xex_sha256": evidence["xex_hash"],
            "zip_sha256": evidence["zip_hash"],
        }
        if local_candidate:
            candidate.update(local_candidate)

    axes = calibration_axes(additive["kernel_version"], additive["dashboard"], additive["mod"])
    matrix, _ = evaluate_matrix(profile_set, registry, scenario_set, [CALIBRATION_BOARD], seed=seed)

    limitations = load_limitations(root)
    for (lim_board, lim_scenario) in limitations:
        if lim_board not in profile_set["profiles"] or lim_scenario not in base_ids:
            raise CalibrationError(
                f"limitations file references unknown board/scenario {lim_board}/{lim_scenario}")

    comparison, matches, mismatches, not_comparable = [], [], [], []
    for scenario in scenario_set["base"]:
        scenario_id = scenario["id"]
        if scenario_id not in outcomes:
            continue
        recorded_outcome = outcomes[scenario_id]
        cell = matrix[scenario_id][CALIBRATION_BOARD]
        if recorded_outcome["status"] == "UNKNOWN":
            result = "not_comparable"
        elif cell["status"] == recorded_outcome["status"]:
            result = "match"
        else:
            result = "mismatch"
        explanation = limitations.get((CALIBRATION_BOARD, scenario_id)) if result == "mismatch" else None
        comparison.append({
            "scenario": scenario_id,
            "boundary": scenario["boundary"],
            "recorded": {
                "status": recorded_outcome["status"],
                "basis": recorded_outcome["basis"],
                "notes": recorded_outcome["notes"],
                "evidence_level": "console" if not is_summary else "reported-summary",
            },
            "simulated": {
                "status": cell["status"],
                "reasons": cell["reasons"],
                "quirks": cell["quirks"],
                "warnings": cell["warnings"],
                "evidence_level": "sim",
                "console_verified": False,
            },
            "result": result,
            "explained": explanation is not None,
            "explanation": explanation,
        })
        {"match": matches, "mismatch": mismatches, "not_comparable": not_comparable}[result].append(scenario_id)

    unexplained = [e["scenario"] for e in comparison
                   if e["result"] == "mismatch" and not e["explained"]]
    gate_satisfied = bool(matches or mismatches) and not not_comparable and not unexplained
    not_recorded = [s["id"] for s in scenario_set["base"] if s["id"] not in outcomes]
    transfer = additive["transfer"]
    unmodelled = _unmodelled(profile, additive, transfer)

    if mismatches:
        exit_code, status = 1, "MISMATCH"
    elif matches and not not_comparable:
        exit_code, status = 0, "MATCH"
    else:
        exit_code, status = 2, "INCOMPLETE"

    report = {
        "schema": CALIBRATION_SCHEMA,
        "status": status,
        "simulated": True,
        "does_not_satisfy_v5_gate": True,
        "recorded_case": {
            "file": recorded["file"],
            "sha256": recorded["sha256"],
            "id": recorded["case"].get("id"),
            "title": recorded["case"].get("title"),
            "board": profile["board"],
            "provenance": recorded["provenance"],
            "evidence_level": evidence["evidence_level"],
            "source": recorded["source"],
            "provenance_note": recorded["provenance_note"],
            "xex_hash": evidence.get("xex_hash"),
            "zip_hash": evidence.get("zip_hash"),
            "time": evidence.get("time"),
            "log_ref": evidence.get("log_ref"),
            "log_sha256": evidence.get("log_sha256"),
            "surfaces": surfaces,
            "recorded_axes": {
                "kernel_version": additive["kernel_version"],
                "dashboard": additive["dashboard"],
                "mod": additive["mod"],
            },
            "transfer": transfer,
        },
        "candidate": candidate,
        "profile_set_version": profile_set["version"],
        "quirk_registry_version": registry["version"],
        "scenario_set_version": scenario_set["version"],
        "simulation": {
            "profile": CALIBRATION_BOARD,
            "profile_calibration": calibration_header(profile_set["profiles"][CALIBRATION_BOARD]),
            "faults": "none",
            "seed": seed,
            "axes": axes,
        },
        "comparison": comparison,
        "matches": matches,
        "mismatches": mismatches,
        "not_comparable": not_comparable,
        "unexplained_mismatches": unexplained,
        "not_recorded": not_recorded,
        "recorded_notes": recorded_notes,
        "unmodelled_observations": unmodelled,
        "summary": {
            "shared": len(comparison),
            "matched": len(matches),
            "mismatches": len(mismatches),
            "unexplained_mismatches": len(unexplained),
            "not_comparable": len(not_comparable),
            "not_recorded": len(not_recorded),
            "gate_satisfied": gate_satisfied,
            "exit_code": exit_code,
        },
        "exit_code": exit_code,
    }
    bad = calibration_binding_errors(report)
    if bad:
        raise SimError("internal calibration binding error: " + "; ".join(bad))
    return report


def calibration_to_json(report):
    bad = calibration_binding_errors(report)
    if bad:
        raise SimError("cannot render calibration report: " + "; ".join(bad))
    return json.dumps(report, indent=2, sort_keys=True, ensure_ascii=True)


def _clean_field(value):
    return "".join(c if ord(c) >= 32 and not 0x7f <= ord(c) <= 0x9f else "?" for c in str(value))


def format_calibration(report):
    bad = calibration_binding_errors(report)
    if bad:
        raise SimError("cannot render calibration report: " + "; ".join(bad))
    rc = report["recorded_case"]
    sim = report["simulation"]
    cand = report["candidate"]
    lines = [
        "Xbox 360 simulator calibration (SIMULATED profile vs recorded console case; "
        "not console evidence)",
        f"Status: {report['status']}  exit={report['exit_code']}",
        f"Recorded case: {_clean_field(rc['id'])} \"{_clean_field(rc['title'])}\" board={rc['board']} "
        f"provenance={rc['provenance']} evidence_level={rc['evidence_level']}",
        f"  case file sha256={rc['sha256']}",
    ]
    if rc["provenance"] == "prose-summary":
        lines.extend([
            f"  source: {_clean_field(rc['source'])}",
            f"  note: {_clean_field(rc['provenance_note'])}",
            "  no run log, dashboard-exit logs or build hashes were supplied; none are invented",
        ])
    else:
        lines.extend([
            f"  xex_sha256={rc['xex_hash']} zip_sha256={rc['zip_hash']}",
            f"  run log: {_clean_field(rc['log_ref'])} sha256={rc['log_sha256']}",
            "  surfaces: " + " ".join(f"{k}={v}" for k, v in (rc.get("surfaces") or {}).items()),
        ])
        for note in report.get("recorded_notes", []):
            lines.append(f"  note: {_clean_field(note)}")
    lines.extend([
        f"  recorded axes: kernel_version={rc['recorded_axes']['kernel_version']} "
        f"dashboard={rc['recorded_axes']['dashboard']} mod={rc['recorded_axes']['mod']}",
        f"Candidate binding: {cand['source']} xex_sha256={cand['xex_sha256']} "
        f"zip_sha256={cand['zip_sha256']}",
    ])
    if "file" in cand:
        lines.append(f"  local candidate file: {_clean_field(cand['file'])} "
                     f"sha256={cand['sha256']} bytes={cand['bytes']}")
    lines.extend([
        f"Profile: {sim['profile']} [{sim['profile_calibration']}]",
        f"Profile set: {report['profile_set_version']}",
        f"Quirk registry: {report['quirk_registry_version']}",
        f"Scenario set: {report['scenario_set_version']}",
        "Simulation axes: " + "  ".join(
            f"{k}={v['value']} ({'default' if v['default'] else v['basis']})"
            for k, v in sim["axes"].items()),
        f"Seed: {sim['seed']}",
        "",
        "Comparison (shared board scenarios with a recorded outcome):",
    ])
    if report["comparison"]:
        head = f"  {'Scenario'.ljust(34)}  {'Recorded':<8}  {'Simulated':<9}  Result"
        lines.append(head)
        lines.append("  " + "-" * (len(head) - 2))
        for entry in report["comparison"]:
            lines.append(
                f"  {entry['scenario'].ljust(34)}  {entry['recorded']['status']:<8}  "
                f"{entry['simulated']['status']:<9}  {entry['result'].upper()}")
    else:
        lines.append("  (none: the recorded case has no outcome for any shared board scenario)")
    if report["mismatches"]:
        lines.append("")
        lines.append("Mismatches:")
        for entry in report["comparison"]:
            if entry["result"] != "mismatch":
                continue
            why = "; ".join(entry["simulated"]["reasons"]) or "no reason recorded"
            lines.append(
                f"  {entry['scenario']}: recorded {entry['recorded']['status']} "
                f"({entry['recorded']['basis']}) vs simulated {entry['simulated']['status']}: {why}")
            explanation = entry.get("explanation")
            if explanation:
                lines.append(
                    f"    explained limitation ({explanation['status']}): {explanation['explanation']} "
                    f"[{explanation['source']}]")
            else:
                lines.append("    UNEXPLAINED: no written limitation in calibration/limitations.json")
    if report["not_comparable"]:
        lines.append("")
        lines.append("Not comparable (recorded outcome is UNKNOWN/insufficient):")
        for entry in report["comparison"]:
            if entry["result"] != "not_comparable":
                continue
            notes = "; ".join(entry["recorded"]["notes"])
            lines.append(
                f"  {entry['scenario']}: recorded UNKNOWN ({entry['recorded']['basis']}"
                + (f"; {notes}" if notes else "") + ")")
    if report["unmodelled_observations"]:
        lines.append("")
        lines.append("Unmodelled recorded observations / axis gaps:")
        for note in report["unmodelled_observations"]:
            lines.append(f"  - {note}")
    lines.extend([
        "",
        f"Scenarios not recorded by the console case (not shared): {len(report['not_recorded'])} "
        f"({', '.join(report['not_recorded'])})",
        f"Summary: shared={report['summary']['shared']} matched={report['summary']['matched']} "
        f"mismatches={report['summary']['mismatches']} "
        f"unexplained_mismatches={report['summary']['unexplained_mismatches']} "
        f"not_comparable={report['summary']['not_comparable']} "
        f"gate_satisfied={'yes' if report['summary']['gate_satisfied'] else 'no'} "
        f"exit={report['exit_code']}",
    ])
    return "\n".join(_clean_field(line) for line in lines) + "\n"
