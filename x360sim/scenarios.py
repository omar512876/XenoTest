"""Scenario set loader: board-differential scenarios + adapters for shipped cases.json."""
import json
import pathlib
import re

from .environment import CHECK_TYPES, FAULT_CATALOGUE
from .errors import ScenarioError
from .profiles import canonical_digest

ROOT = pathlib.Path(__file__).resolve().parent.parent
ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")
INT_CHECKS = ("min_usb_ports", "min_memory_card_slots", "require_dashboard_exits",
              "min_onboard_user_storage_mb", "enumeration_within_ms", "min_storage_free_mb")
BOOL_CHECKS = ("require_builtin_wifi", "require_wired_ethernet", "require_wifi_interface",
               "usb_device_present", "usb_device_remains_present", "dhcp_lease_acquired",
               "storage_accepts_writes", "dashboard_exit_during_activity_clean",
               "repeated_load_unload_stable")


def _json(path, label):
    try:
        raw = pathlib.Path(path).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as e:
        raise ScenarioError(f"cannot read {label} {path}: {e}") from e
    try:
        return json.loads(raw)
    except ValueError as e:
        raise ScenarioError(f"{label} {path}: invalid JSON: {e}") from e


def _validate_check(check, where, errors):
    if not isinstance(check, dict):
        errors.append(f"{where}: check must be an object")
        return
    kind = check.get("type")
    if kind not in CHECK_TYPES:
        errors.append(f"{where}: unknown check type {kind!r}")
        return
    value = check.get("value")
    if kind in INT_CHECKS:
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            errors.append(f"{where}: {kind} needs a non-negative integer value")
    elif kind in BOOL_CHECKS:
        if not isinstance(value, bool):
            errors.append(f"{where}: {kind} needs a boolean value")
    elif kind == "check_internal_wifi_disabled_by_usb":
        if "value" in check and check["value"] is not None:
            errors.append(f"{where}: {kind} takes no value")


def validate_base_scenarios(doc):
    errors = []
    if not isinstance(doc, dict) or not isinstance(doc.get("scenarios"), list):
        raise ScenarioError("sim_scenarios.json: expected an object with a scenarios list")
    if doc.get("schema") != 1:
        errors.append("sim_scenarios.json: schema must be 1")
    seen = set()
    if not doc["scenarios"]:
        errors.append("sim_scenarios.json: at least one scenario is required")
    for i, s in enumerate(doc["scenarios"]):
        where = f"sim_scenarios.json: scenarios[{i}]"
        if not isinstance(s, dict):
            errors.append(f"{where}: must be an object")
            continue
        sid = s.get("id")
        if not isinstance(sid, str) or not ID_RE.fullmatch(sid):
            errors.append(f"{where}: id must match {ID_RE.pattern}")
        elif sid in seen:
            errors.append(f"{where}: duplicate id {sid!r}")
        else:
            seen.add(sid)
            where = f"sim_scenarios.json: scenario {sid!r}"
        for key in ("title", "origin", "boundary"):
            if not isinstance(s.get(key), str) or not s[key].strip():
                errors.append(f"{where}: {key} must be non-empty text")
        checks = s.get("checks")
        if not isinstance(checks, list) or not checks:
            errors.append(f"{where}: checks must be a non-empty list")
        else:
            for j, check in enumerate(checks):
                _validate_check(check, f"{where} checks[{j}]", errors)
        faults = s.get("faults")
        if not isinstance(faults, list) or not all(isinstance(f, str) and f in FAULT_CATALOGUE for f in faults):
            errors.append(f"{where}: faults must list ids from {', '.join(FAULT_CATALOGUE)}")
        if len(faults) != len(set(faults)) if isinstance(faults, list) else False:
            errors.append(f"{where}: duplicate faults")
        provision = s.get("provision", {})
        if not isinstance(provision, dict) or set(provision) - {"usb_wifi_adapter"}:
            errors.append(f"{where}: provision may only contain usb_wifi_adapter")
        elif "usb_wifi_adapter" in provision and not isinstance(provision["usb_wifi_adapter"], bool):
            errors.append(f"{where}: provision.usb_wifi_adapter must be boolean")
        if "seeded" in s and not isinstance(s["seeded"], bool):
            errors.append(f"{where}: seeded must be boolean")
    if errors:
        raise ScenarioError("; ".join(errors))
    return doc


def _data(root,name):
    p=pathlib.Path(root)/"data"/name
    return p if p.exists() else pathlib.Path(root)/name
def _legacy_scenarios(root, base_ids):
    doc = _json(_data(root,"cases.json"), "cases file")
    if not isinstance(doc, dict) or not isinstance(doc.get("cases"), list):
        raise ScenarioError("cases.json: expected an object with a cases list")
    legacy = []
    for i, c in enumerate(doc["cases"]):
        if not isinstance(c, dict) or not isinstance(c.get("id"), str) or not c["id"]:
            raise ScenarioError(f"cases.json: cases[{i}] needs a non-empty id")
        cid = c["id"]
        sid = "legacy_" + re.sub(r"[^a-z0-9_]", "_", cid.lower())
        if sid in base_ids or any(x["id"] == sid for x in legacy):
            raise ScenarioError(f"cases.json: scenario id collision for {cid!r}")
        profile = c.get("profile") if isinstance(c.get("profile"), dict) else {}
        legacy.append({
            "id": sid,
            "title": c.get("title") if isinstance(c.get("title"), str) else cid,
            "origin": "cases.json:" + cid,
            "boundary": "legacy-fixture",
            "kind": "legacy",
            "checks": [],
            "faults": [],
            "seeded": False,
            "legacy": {
                "case_id": cid,
                "expected": c.get("expected"),
                "install": profile.get("install"),
                "phone_enumeration": profile.get("phone_enumeration"),
                "throughput_kbps": profile.get("throughput_kbps"),
                "event": profile.get("event"),
            },
        })
    return legacy


def load_scenarios(root=ROOT):
    root = pathlib.Path(root)
    base_doc = validate_base_scenarios(_json(_data(root,"sim_scenarios.json"), "scenario file"))
    base_ids = {s["id"] for s in base_doc["scenarios"]}
    legacy = _legacy_scenarios(root, base_ids)
    scenarios = list(base_doc["scenarios"]) + legacy
    version = canonical_digest({"schema": 1, "base": base_doc, "legacy": legacy})
    return {"scenarios": scenarios, "base": base_doc["scenarios"], "legacy": legacy,
            "version": version, "seeded_ids": [s["id"] for s in base_doc["scenarios"] if s.get("seeded")]}
