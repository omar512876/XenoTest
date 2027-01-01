"""XenoTest calibration kit importer: validate and redact reports."""
import hashlib, re
SENSITIVE = re.compile(r'(?i)(key|secret|serial|password|passwd|passphrase|username|login|token|bearer|authorization|mac|console|ip|path|address)')
IP = re.compile(r'\b\d{1,3}(?:\.\d{1,3}){3}\b')
IPV6 = re.compile(r'(?i)(?:\b(?:[0-9a-f]{1,4}:){3,7}[0-9a-f]{1,4}\b|\b(?:[0-9a-f]{1,4}:){1,7}:(?:[0-9a-f]{1,4}(?::[0-9a-f]{1,4}){0,6})?\b)')
WINPATH = re.compile(r'[A-Za-z]:\\[^\s"\']+')
UNIXPATH = re.compile(r'(?:/(?:home|Users|root|var|etc|tmp|opt|srv|mnt|media|private))/[^\s"\']+')
KV = re.compile(r'''(?i)\b(serial|console[_-]?id|consoleid|cpu[_-]?key|cpukey|dvd[_-]?key|dvdkey|username|user|login|password|passwd|passphrase|api[_-]?key|access[_-]?key|secret|token|mac|key)\b["']?\s*[:=]\s*(?:"[^"]*"|'[^']*'|[^\s"',}]+)''')
AUTH = re.compile(r'''(?i)\b(?:authorization|bearer)\b\s*[:=]?\s*(?:bearer\s+)?[^\s"',}]+''')
MAC = re.compile(r'\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b')
BOARDS={"xenon","zephyr","falcon","opus","jasper","trinity","corona","winchester"}

def _redact_text(obj):
    s = WINPATH.sub("[redacted-path]", obj)
    s = UNIXPATH.sub("[redacted-path]", s)
    s = KV.sub(r"\1=[redacted]", s)
    s = AUTH.sub("[redacted]", s)
    s = MAC.sub("[redacted-mac]", s)
    s = IP.sub("[redacted-ip]", s)
    return IPV6.sub("[redacted-ip]", s)

def redact(obj):
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            sensitive_key = bool(SENSITIVE.search(str(k)))
            key = _redact_text(str(k))
            if sensitive_key or SENSITIVE.search(key):
                key = "[redacted]"
            out[key] = "[redacted]" if sensitive_key else redact(v)
        return out
    if isinstance(obj, list): return [redact(x) for x in obj]
    if isinstance(obj, str): return _redact_text(obj)
    return obj

def validate(report):
    if not isinstance(report, dict): return ["report must be an object"]
    errors=[]
    if report.get("schema_version") != 1: errors.append("schema_version must be 1")
    for f in ["board","kernel","softmod","dashboard","evidence_level","timestamps","log_hashes","missing"]:
        if f not in report: errors.append(f"missing field {f}")
    if report.get("board") not in BOARDS: errors.append("board must be a known Xbox 360 board")
    if not re.fullmatch(r'2\.0\.\d+\.0', str(report.get("kernel",""))): errors.append("kernel must look like 2.0.17559.0")
    sha=report.get("candidate_sha256")
    if sha is not None and not isinstance(sha, str) or (isinstance(sha, str) and not re.fullmatch(r'[0-9a-f]{64}', sha)):
        errors.append("candidate_sha256 must be full SHA-256 or null")
    hashes = report.get("log_hashes")
    if not isinstance(hashes, list):
        errors.append("log_hashes must be a list")
    else:
        for h in hashes:
            if not isinstance(h, str) or not re.fullmatch(r'[0-9a-f]{64}', h):
                errors.append("log_hashes must be full SHA-256 values")
    if not isinstance(report.get("missing"), list):
        errors.append("missing must be a list")
    return errors

def calibrate(report, logs=None, trusted_hashes=None):
    """PASS only with console-log evidence for exact board/kernel/candidate.

    The caller must also pass the log hashes from a trusted channel in
    trusted_hashes; hashes declared by the contributor alone are not proof.
    """
    errors=validate(report)
    if errors: return {"status":"UNKNOWN","errors":errors,"report":redact(report)}
    if report.get("missing") or not report.get("candidate_sha256") or not report.get("log_hashes") or report.get("evidence_level")!="console-log":
        return {"status":"UNKNOWN","errors":[],"report":redact(report)}
    if not logs or sorted(hash_log(b) for b in logs) != sorted(report["log_hashes"]):
        return {"status":"UNKNOWN","errors":["log bytes not supplied or hash mismatch"],"report":redact(report)}
    if isinstance(trusted_hashes, str):
        trusted_hashes = [trusted_hashes]
    trusted = {h.lower() for h in (trusted_hashes or []) if isinstance(h, str)}
    if not trusted or not all(h in trusted for h in report["log_hashes"]):
        return {"status":"UNKNOWN","errors":["log hashes are not anchored in trusted_hashes"],
                "report":redact(report)}
    status=report.get("status","UNKNOWN")
    return {"status":status if status in ("PASS","FAIL") else "UNKNOWN","errors":[],"report":redact(report)}
def hash_log(data: bytes): return hashlib.sha256(data).hexdigest()
