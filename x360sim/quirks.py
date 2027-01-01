"""Quirk registry loader and handlers. Board differences are data plus one handler per quirk."""
import json
import pathlib
import re

from .errors import QuirkError
from .profiles import CONFIDENCE, canonical_digest

ROOT = pathlib.Path(__file__).resolve().parent.parent
ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")
ENTRY_KEYS = ("id", "description", "affected_boards", "boundary", "behaviour",
              "handler", "source", "confidence", "evidence")


def _handler_usb_wifi_disables_internal(env, quirk):
    """On S/E, attaching a USB Wi-Fi adapter disables the internal adapter."""
    env.internal_wifi_disabled_by_usb = bool(env.usb_wifi_adapter)


HANDLERS = {
    "usb_wifi_disables_internal": _handler_usb_wifi_disables_internal,
}


def load_quirks(root=ROOT):
    path = pathlib.Path(root) / "data" / "quirks.json"
    if not path.exists(): path = pathlib.Path(root) / "quirks.json"
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as e:
        raise QuirkError(f"cannot read {path}: {e}") from e
    try:
        doc = json.loads(raw)
    except ValueError as e:
        raise QuirkError(f"{path}: invalid JSON: {e}") from e
    if not isinstance(doc, dict) or not isinstance(doc.get("quirks"), list):
        raise QuirkError(f"{path}: expected an object with a quirks list")
    by_id, errors = {}, []
    for i, q in enumerate(doc["quirks"]):
        where = f"{path}: quirks[{i}]"
        if not isinstance(q, dict):
            errors.append(f"{where}: entry must be an object")
            continue
        for key in ENTRY_KEYS:
            if key not in q:
                errors.append(f"{where}: missing {key!r}")
        if errors:
            continue
        qid = q["id"]
        if not isinstance(qid, str) or not ID_RE.fullmatch(qid):
            errors.append(f"{where}: invalid id {qid!r}")
            continue
        if qid in by_id:
            errors.append(f"{where}: duplicate id {qid!r}")
            continue
        if not isinstance(q["description"], str) or not q["description"].strip():
            errors.append(f"{where}: description must be non-empty text")
        if not isinstance(q["boundary"], str) or not q["boundary"].strip():
            errors.append(f"{where}: boundary must be non-empty text")
        if not isinstance(q["behaviour"], str) or not q["behaviour"].strip():
            errors.append(f"{where}: behaviour must be non-empty text")
        boards = q["affected_boards"]
        if not isinstance(boards, list) or not boards or not all(
                isinstance(b, str) and ID_RE.fullmatch(b) for b in boards):
            errors.append(f"{where}: affected_boards must be a non-empty list of board ids")
        if len(boards) != len(set(boards)):
            errors.append(f"{where}: duplicate affected_boards entry")
        if q["confidence"] not in CONFIDENCE:
            errors.append(f"{where}: confidence must be one of {', '.join(CONFIDENCE)}")
        if not isinstance(q["source"], str) or (q["confidence"] != "unknown" and not q["source"].strip()):
            errors.append(f"{where}: non-unknown confidence needs a non-empty source")
        if q["handler"] not in HANDLERS:
            errors.append(f"{where}: unknown handler {q['handler']!r}")
        by_id[qid] = q
    if errors:
        raise QuirkError("; ".join(errors))
    return {"quirks": doc["quirks"], "by_id": by_id, "version": canonical_digest(doc), "raw": doc}


def apply_quirks(env, profile, registry):
    """Apply the profile's declared quirks in order. Only verified/documented quirks take effect."""
    for qid in profile["quirks"]:
        q = registry["by_id"].get(qid)
        if q is None:
            continue
        env.quirk_records.append({"id": qid, "confidence": q["confidence"], "handler": q["handler"]})
        if q["confidence"] not in ("verified", "documented"):
            env.quirk_warnings.append(qid)
            env.skipped_quirks.append({"id": qid, "handler": q["handler"],
                                       "confidence": q["confidence"]})
            continue
        HANDLERS[q["handler"]](env, q)
        env.applied_quirks.append(qid)
