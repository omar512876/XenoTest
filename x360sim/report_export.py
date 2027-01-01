"""Write a simulation report as HTML, JSON or text. Reports are simulated."""
import datetime
import html
import pathlib

from .engine import format_matrix, report_to_json

EXPORT_SUFFIXES = (".html", ".htm", ".json", ".txt", ".md", ".log")


def _esc(value):
    return html.escape(str(value), quote=True)


def build_html_report(report, text_report=None, calibration_text=None, generated_at=None):
    """Self-contained HTML report: metadata, coloured matrix, warnings, non-PASS details, log."""
    generated_at = generated_at or datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    text_report = text_report if text_report is not None else format_matrix(report)
    cand = report["candidate"]
    profiles = [p["board"] for p in report["profiles"]]
    summ = report["summary"]
    parts = [
        "<!DOCTYPE html>",
        "<html lang=\"en\"><head><meta charset=\"utf-8\">",
        "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'\">",
        f"<title>XenoTest report — {_esc(pathlib.Path(cand['file']).name)}</title>",
        "<style>",
        "body{font-family:'JetBrains Mono',Consolas,ui-monospace,monospace;margin:24px;background:#14181A;color:#E8ECEA;line-height:1.4}",
        "h1{font-size:22px;margin:0 0 6px;color:#56B4E9} h2{font-size:17px;margin:24px 0 8px;color:#56B4E9}",
        ".banner{border:2px solid #67D9E8;background:#1C2226;color:#67D9E8;padding:10px 14px;margin:12px 0;font-weight:600}",
        "table{border-collapse:collapse;margin-top:8px;font-size:13px}",
        "th,td{border:1px solid #3C484E;padding:4px 8px;text-align:left;vertical-align:top}",
        "th{background:#1C2226;color:#9AA7A0}",
        "td.status{font-weight:700;text-align:center;white-space:nowrap}",
        "td.PASS{background:#1C2226;color:#4CAF7D} td.FAIL{background:#1C2226;color:#E05A4E}",
        "td.UNKNOWN{background:#1C2226;color:#67D9E8}",
        "pre{background:#1C2226;border:1px solid #3C484E;padding:10px;overflow:auto;font-size:12px;color:#E8ECEA}",
        ".meta td:first-child{font-weight:600;width:220px;color:#9AA7A0}",
        ".small{color:#9AA7A0;font-size:12px}",
        "</style></head><body>",
        "<h1>XenoTest — Xbox 360 board simulator difference matrix</h1>",
        "<div class=\"banner\">SIMULATED results — not console evidence.</div>",
        "<h2>Report</h2>",
        "<table class=\"meta\">",
        f"<tr><td>Generated</td><td>{_esc(generated_at)}</td></tr>",
        f"<tr><td>Candidate file</td><td>{_esc(cand['file'])}</td></tr>",
        f"<tr><td>Candidate SHA-256</td><td><code>{_esc(cand['sha256'])}</code></td></tr>",
        f"<tr><td>Candidate bytes</td><td>{_esc(cand['bytes'])}</td></tr>",
        f"<tr><td>Profile set version</td><td><code>{_esc(report['profile_set_version'])}</code></td></tr>",
        f"<tr><td>Quirk registry version</td><td><code>{_esc(report['quirk_registry_version'])}</code></td></tr>",
        f"<tr><td>Scenario set version</td><td><code>{_esc(report['scenario_set_version'])}</code></td></tr>",
        f"<tr><td>Faults / seed</td><td>{_esc(report['faults'])} / {_esc(report['seed'])}</td></tr>",
        "<tr><td>Axes</td><td>" + "<br>".join(
            f"{_esc(name)} = {_esc(info['value'])} ({'default' if info['default'] else 'supplied'}) — "
            f"{_esc(info['basis'])}" for name, info in report["axes"].items()) + "</td></tr>",
        "<tr><td>Summary</td><td>"
        f"scenarios={_esc(summ['scenarios'])} profiles={_esc(summ['profiles'])} "
        f"PASS={_esc(summ['PASS'])} FAIL={_esc(summ['FAIL'])} UNKNOWN={_esc(summ['UNKNOWN'])} "
        f"exit={_esc(report['exit_code'])}</td></tr>",
        "</table>",
        "<h2>Profiles and calibration</h2>",
        "<ul>",
    ]
    parts += [f"<li><b>{_esc(p['board'])}</b>: {_esc(p.get('calibration', ''))}</li>"
              for p in report["profiles"]]
    parts += ["</ul>", "<h2>Difference matrix</h2>", "<table>", "<tr><th>Scenario</th>"
              + "".join(f"<th>{_esc(b)}</th>" for b in profiles) + "</tr>"]
    for s in report["scenarios"]:
        sid = s["id"]
        parts.append(f"<tr><td title=\"{_esc(s.get('title', ''))}\">{_esc(sid)}</td>")
        for b in profiles:
            cell = report["matrix"][sid][b]
            parts.append(f"<td class=\"status {_esc(cell['status'])}\">{_esc(cell['status'])}</td>")
        parts.append("</tr>")
    parts += ["</table>", "<p class=\"small\">Rows are scenarios; columns are board profiles. "
              "PASS/FAIL/UNKNOWN are simulated cells.</p>"]

    warned = [(s["id"], b, report["matrix"][s["id"]][b]) for s in report["scenarios"]
              for b in profiles if report["matrix"][s["id"]][b].get("warnings")]
    parts.append("<h2>Warnings (including PASS cells)</h2>")
    if warned:
        parts.append("<ul>")
        for sid, b, cell in warned:
            parts.append(f"<li><b>{_esc(sid)} / {_esc(b)}</b> ({_esc(cell['status'])}): "
                         + _esc("; ".join(cell["warnings"])) + "</li>")
        parts.append("</ul>")
    else:
        parts.append("<p>(none)</p>")

    parts.append("<h2>Non-PASS details</h2>")
    nonpass = [(s["id"], b, report["matrix"][s["id"]][b]) for s in report["scenarios"]
               for b in profiles if report["matrix"][s["id"]][b]["status"] != "PASS"]
    if nonpass:
        parts.append("<ul>")
        for sid, b, cell in nonpass:
            why = "; ".join(cell.get("reasons") or []) or "no reason recorded"
            extra = ""
            if cell.get("quirks"):
                extra += " quirks=" + ",".join(cell["quirks"])
            if cell.get("warnings"):
                extra += " warnings=" + "; ".join(cell["warnings"])
            parts.append(f"<li><b>{_esc(sid)} / {_esc(b)}</b>: {_esc(cell['status'])} — "
                         f"{_esc(why)}{_esc(extra)}</li>")
        parts.append("</ul>")
    else:
        parts.append("<p>(none)</p>")

    if calibration_text:
        parts += ["<h2>Falcon calibration (recorded console case)</h2>",
                  f"<pre>{_esc(calibration_text)}</pre>"]
    parts += ["<h2>Run log (text report)</h2>",
              f"<pre>{_esc(text_report)}</pre>", "</body></html>"]
    return "\n".join(parts) + "\n"


def export_report(report, dest, text_report=None, calibration_text=None, generated_at=None):
    """Write report as .html, .json or .txt/.md/.log. Returns the destination Path."""
    dest = pathlib.Path(dest).expanduser()
    if dest.resolve() == pathlib.Path(report["candidate"]["file"]).expanduser().resolve():
        raise ValueError("export destination is the candidate file itself")
    suffix = dest.suffix.lower()
    if suffix in EXPORT_SUFFIXES and str(dest.parent) not in ("", "."):
        dest.parent.mkdir(parents=True, exist_ok=True)
    text_report = text_report if text_report is not None else format_matrix(report)
    if suffix == ".json":
        dest.write_text(report_to_json(report) + "\n", encoding="utf-8", newline="\n")
    elif suffix in (".html", ".htm"):
        dest.write_text(build_html_report(report, text_report, calibration_text=calibration_text,
                                          generated_at=generated_at),
                        encoding="utf-8", newline="\n")
    elif suffix in (".txt", ".md", ".log"):
        body = text_report.rstrip("\n") + "\n"
        if calibration_text:
            body += "\n--- Falcon calibration (recorded console case) ---\n"
            body += calibration_text.rstrip("\n") + "\n"
        dest.write_text(body, encoding="utf-8", newline="\n")
    else:
        raise ValueError(f"unsupported export format {suffix!r}; use .html, .json or .txt")
    return dest
