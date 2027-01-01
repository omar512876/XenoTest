"""Profile loader and schema validation. Profiles are data (one JSON file per board)."""
import hashlib
import json
import pathlib
import re

from .errors import ProfileError

ROOT = pathlib.Path(__file__).resolve().parent.parent
CONFIDENCE = ("verified", "documented", "reported", "unknown")
TRUSTED_CONFIDENCE = ("verified", "documented")
FORM_FACTORS = ("phat", "slim", "e")
REQUIRED_FACTS = ("internal_storage", "usb_ports", "network", "memory_mb",
                  "wifi_builtin", "ethernet", "memory_card_slots")
CALIBRATION_HEADER = "uncalibrated — simulated from documented facts only"
BOARD_RE = re.compile(r"^[a-z][a-z0-9_]*$")
TOP_KEYS = ("board", "display_name", "form_factor", "facts", "quirks",
            "kernels_tested", "dashboards", "notes")


def _read_json(path):
    try:
        raw = pathlib.Path(path).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as e:
        raise ProfileError(f"cannot read {path}: {e}") from e
    try:
        return json.loads(raw)
    except ValueError as e:
        raise ProfileError(f"{path}: invalid JSON: {e}") from e


def _nonempty_text(v):
    return isinstance(v, str) and bool(v.strip())


def _fact_value_ok(name, value):
    if name in ("usb_ports", "memory_card_slots"):
        return isinstance(value, int) and not isinstance(value, bool) and value >= 0
    if name in ("memory_mb", "power_supply_w"):
        return isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0
    if name in ("wifi_builtin", "ethernet", "hdmi", "dashboard_exit_clean"):
        return isinstance(value, bool)
    if name in ("internal_storage", "network"):
        return _nonempty_text(value)
    return True


def calibration_header(profile):
    """Header shown for a board: recorded note when calibrated, else the uncalibrated label."""
    cal = profile.get("calibration")
    if isinstance(cal, dict) and cal.get("status") == "calibrated":
        return cal["note"]
    return CALIBRATION_HEADER


def validate_profile(data, where="<profile>"):
    """Validate one profile dict. Raises ProfileError with a readable reason."""
    if not isinstance(data, dict):
        raise ProfileError(f"{where}: profile must be a JSON object")
    for key in TOP_KEYS:
        if key not in data:
            raise ProfileError(f"{where}: missing required field {key!r}")
    board = data["board"]
    if not _nonempty_text(board) or not BOARD_RE.fullmatch(board):
        raise ProfileError(f"{where}: board must match {BOARD_RE.pattern}")
    if not _nonempty_text(data["display_name"]):
        raise ProfileError(f"{where}: display_name must be non-empty text")
    if data["form_factor"] not in FORM_FACTORS:
        raise ProfileError(f"{where}: form_factor must be one of {', '.join(FORM_FACTORS)}")
    facts = data["facts"]
    if not isinstance(facts, dict) or not facts:
        raise ProfileError(f"{where}: facts must be a non-empty object")
    for name, fact in facts.items():
        if not isinstance(name, str) or not name:
            raise ProfileError(f"{where}: fact names must be non-empty text")
        if not isinstance(fact, dict):
            raise ProfileError(f"{where}: fact {name!r} must be an object")
        for key in ("value", "source", "confidence"):
            if key not in fact:
                raise ProfileError(f"{where}: fact {name!r} missing {key!r}")
        conf = fact["confidence"]
        if conf not in CONFIDENCE:
            raise ProfileError(f"{where}: fact {name!r} confidence must be one of {', '.join(CONFIDENCE)}")
        source = fact["source"]
        if source is not None and not isinstance(source, str):
            raise ProfileError(f"{where}: fact {name!r} source must be text or null")
        if conf != "unknown" and not _nonempty_text(source):
            raise ProfileError(f"{where}: fact {name!r} claims {conf!r} without a source")
        value = fact["value"]
        if conf in TRUSTED_CONFIDENCE:
            if value is None:
                raise ProfileError(f"{where}: fact {name!r} claims {conf!r} with no value")
            if not _fact_value_ok(name, value):
                raise ProfileError(f"{where}: fact {name!r} has invalid value {value!r}")
        elif value is not None and not _fact_value_ok(name, value):
            raise ProfileError(f"{where}: fact {name!r} has invalid value {value!r}")
    for name in REQUIRED_FACTS:
        if name not in facts:
            raise ProfileError(f"{where}: missing required fact {name!r}")
    for key in ("quirks", "kernels_tested", "dashboards"):
        val = data[key]
        if not isinstance(val, list) or not all(_nonempty_text(x) for x in val):
            raise ProfileError(f"{where}: {key} must be a list of non-empty strings")
    if len(set(data["quirks"])) != len(data["quirks"]):
        raise ProfileError(f"{where}: duplicate quirk id")
    if not isinstance(data["notes"], str):
        raise ProfileError(f"{where}: notes must be text")
    if "calibration" in data:
        cal = data["calibration"]
        if not isinstance(cal, dict):
            raise ProfileError(f"{where}: calibration must be an object when present")
        if cal.get("status") not in ("calibrated", "uncalibrated"):
            raise ProfileError(f"{where}: calibration.status must be 'calibrated' or 'uncalibrated'")
        if cal["status"] == "calibrated":
            for key in ("note", "evidence"):
                if not _nonempty_text(cal.get(key)):
                    raise ProfileError(
                        f"{where}: a calibrated profile needs non-empty calibration.{key}")
            if not data["kernels_tested"] or not data["dashboards"]:
                raise ProfileError(
                    f"{where}: a calibrated profile must name kernels_tested and dashboards")
    return data


def validate_profile_quirks(profile, registry, where="<profile>"):
    """Ensure quirk references exist and affect this board. Registry is loaded first."""
    by_id = registry["by_id"]
    for qid in profile["quirks"]:
        if qid not in by_id:
            raise ProfileError(f"{where}: unknown quirk {qid!r}")
        if profile["board"] not in by_id[qid]["affected_boards"]:
            raise ProfileError(f"{where}: quirk {qid!r} does not affect board {profile['board']!r}")


def canonical_digest(obj):
    data = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return "sha256:" + hashlib.sha256(data).hexdigest()


def load_profiles(root=ROOT, registry=None):
    """Load all profiles/*.json, validate, and return a versioned profile set."""
    root = pathlib.Path(root)
    folder = root / "profiles"
    if not folder.is_dir():
        raise ProfileError(f"profiles folder not found: {folder}")
    files = sorted(folder.glob("*.json"))
    if not files:
        raise ProfileError(f"no profile JSON files in {folder}")
    profiles = {}
    for path in files:
        data = _read_json(path)
        where = str(path)
        validate_profile(data, where)
        if path.stem != data["board"]:
            raise ProfileError(f"{where}: filename must match board {data['board']!r}")
        if data["board"] in profiles:
            raise ProfileError(f"{where}: duplicate board {data['board']!r}")
        if registry is not None:
            validate_profile_quirks(data, registry, where)
        profiles[data["board"]] = data
    version = canonical_digest({"schema": 1, "profiles": profiles})
    return {"profiles": profiles, "version": version, "root": root}


def profile_summary(profile):
    f = profile["facts"]
    def show(name):
        fact = f.get(name)
        return fact.get("value") if fact else None
    return {
        "board": profile["board"],
        "display_name": profile["display_name"],
        "form_factor": profile["form_factor"],
        "usb_ports": show("usb_ports"),
        "wifi_builtin": show("wifi_builtin"),
        "memory_card_slots": show("memory_card_slots"),
        "internal_storage": show("internal_storage"),
        "quirks": list(profile["quirks"]),
        "kernels_tested": list(profile["kernels_tested"]),
        "dashboards": list(profile["dashboards"]),
        "calibration": calibration_header(profile),
    }
