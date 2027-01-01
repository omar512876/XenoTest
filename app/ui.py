#!/usr/bin/env python3
"""XenoTest terminal UI. Simulator work runs through app/xboxsim.py; results are simulated."""
import hashlib
import html as html_mod
import json
import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
XBOXSIM = ROOT / "app" / "xboxsim.py"
CALIBRATION_CASE = ROOT / "calibration" / "console-case-20261230" / "case.json"

from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.markup import escape as escape_markup
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import Screen
from textual.widgets import (DataTable, Input, Label, ListItem, ListView,
                             LoadingIndicator, OptionList, RichLog, Static)
from textual.widgets.option_list import Option

ASCII_TITLE = [
    "██╗  ██╗███████╗███╗   ██╗ ██████╗ ████████╗███████╗███████╗████████╗",
    "╚██╗██╔╝██╔════╝████╗  ██║██╔═══██╗╚══██╔══╝██╔════╝██╔════╝╚══██╔══╝",
    " ╚███╔╝ █████╗  ██╔██╗ ██║██║   ██║   ██║   █████╗  ███████╗   ██║",
    " ██╔██╗ ██╔══╝  ██║╚██╗██║██║   ██║   ██║   ██╔══╝  ╚════██║   ██║",
    "██╔╝ ██╗███████╗██║ ╚████║╚██████╔╝   ██║   ███████╗███████║   ██║",
    "╚═╝  ╚═╝╚══════╝╚═╝  ╚═══╝ ╚═════╝    ╚═╝   ╚══════╝╚══════╝   ╚═╝",
]

AXIS_CHOICES = {
    "kernel": ["2.0.17559.0", "2.0.1888.0", "2.0.21076.11"],
    "dashboard": ["Aurora", "stock", "FSD"],
    "mod": ["PeerSlop", "RGH", "JTAG"],
}
AXIS_DEFAULTS = {"kernel": "2.0.17559.0", "dashboard": "stock", "mod": "none"}
AXIS_BASIS = {
    "kernel": "latest documented Xbox 360 system software release (Wikipedia Xbox system software, 2026-12-30)",
    "dashboard": "documented stock dashboard baseline; no mod dashboard behaviour sourced",
    "mod": "unmodified baseline; no RGH/JTAG/softmod behaviour sourced",
}
STATUS_LABEL = {"PASS": "✓ PASS", "FAIL": "✕ FAIL", "UNKNOWN": "? UNKNOWN"}
STATUS_COLOR = {"PASS": "#4CAF7D", "FAIL": "#E05A4E", "UNKNOWN": "#67D9E8"}

HELP_TEXT = """XenoTest - Xbox 360 Board Simulator

Results are simulated, not real console proof. Detailed reports say the same.

Screens
  Menu          Run simulation, Calibration, Results, Logs, Export, Help, Quit
  Setup         Candidate .xex, boards, kernel/dashboard/mod, faults and seed
  Board picker  Space toggles · a all · n none · Enter confirms · Esc backs
  Axis picker   Choose default, suggestion, or custom value
  Results       Matrix with ✓ PASS, ✕ FAIL and ? UNKNOWN. Click a cell for details.
  Logs          Text report and activity log
  Calibration   Falcon recorded-case check
  Export        HTML, JSON or text report

Keys
  Arrows move · Enter select · r run · s stop · l logs · c calibration · e export ·
  b boards · p choose .xex · m menu · ? help · q quit · Esc back · Ctrl+C exits.

Docs
  docs/terminal-ui.md, docs/simulator.md, docs/calibration.md."""

SETUP_HELP = {
    "candidate": "Plugin build (.xex). It is hashed, never run. Enter opens the file picker.",
    "profiles": "Boards to simulate, or all eight. * marks the calibrated profile (falcon).",
    "kernel": "Kernel value shown in the report. '(default)' uses the listed default.",
    "dashboard": "Dashboard value shown in the report. '(default)' uses the listed default.",
    "mod": "Mod value shown in the report. '(default)' uses the listed default.",
    "faults": "none = normal values. all = inject every scenario fault (device absent, slow enumeration, no DHCP, storage full/read-only, dashboard exit while busy, repeated load/unload).",
    "seed": "Number printed in the report. Same inputs and seed give the same report.",
    "run": "Run the simulator with these settings.",
    "back": "Return to the menu without running.",
}


def _env():
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    return env


def m(text):
    """Escape Textual markup in user/data text (a file named '[/].xex'
    must not crash or recolour the UI)."""
    return escape_markup(str(text))


def _sim_json(args):
    """Run xboxsim.py, return parsed JSON or raise RuntimeError."""
    proc = subprocess.run([sys.executable, str(XBOXSIM), *args], cwd=ROOT,
                          capture_output=True, text=True, env=_env())
    if proc.returncode not in (0, 1, 2) or not proc.stdout.strip().startswith("{"):
        raise RuntimeError(proc.stderr.strip() or proc.stdout.strip()
                           or f"xboxsim.py exited {proc.returncode}")
    return json.loads(proc.stdout)


def short_hash(h):
    return f"{h[:4]}…{h[-4:]}" if h and len(h) > 8 else (h or "—")


def truncate_middle(text, width):
    if len(text) <= width:
        return text
    head = (width - 1 + 1) // 2
    tail = (width - 1) // 2
    return text[:head] + "…" + text[len(text) - tail:]


# ------------------------------------------------------------------ export text
def report_to_text(report):
    cand = report["candidate"]
    profiles = [p["board"] for p in report["profiles"]]
    lines = [
        "XenoTest — Xbox 360 plugin simulator (SIMULATED; not console evidence)",
        f"Candidate: {cand['file']} sha256={cand['sha256']} bytes={cand['bytes']}",
        f"Profile set: {report['profile_set_version']}",
        f"Quirk registry: {report['quirk_registry_version']}",
        f"Scenario set: {report['scenario_set_version']}",
        f"Faults: {report['faults']}  Seed: {report['seed']}",
        "Axes: " + "  ".join(f"{k}={v['value']} ({'default' if v['default'] else 'supplied'})"
                              for k, v in report["axes"].items()),
        "Profiles: " + "; ".join(f"{p['board']} [{p['calibration']}]" for p in report["profiles"]),
        "",
    ]
    id_w = max([len("Scenario")] + [len(s["id"]) for s in report["scenarios"]])
    col_w = max([7] + [len(p) for p in profiles])
    header = "Scenario".ljust(id_w) + "  " + "  ".join(p.ljust(col_w) for p in profiles)
    lines += [header, "-" * len(header)]
    for s in report["scenarios"]:
        cells = [report["matrix"][s["id"]][p]["status"] for p in profiles]
        lines.append(s["id"].ljust(id_w) + "  " + "  ".join(c.ljust(col_w) for c in cells))
    sm = report["summary"]
    lines += ["", f"Summary: scenarios={sm['scenarios']} profiles={sm['profiles']} "
                  f"PASS={sm['PASS']} FAIL={sm['FAIL']} UNKNOWN={sm['UNKNOWN']} exit={report['exit_code']}",
              "Warnings (including PASS cells):"]
    any_warn = False
    for s in report["scenarios"]:
        for p in profiles:
            cell = report["matrix"][s["id"]][p]
            if cell["warnings"]:
                any_warn = True
                lines.append(f"  {s['id']} / {p}: {cell['status']} - warnings={'; '.join(cell['warnings'])}")
    if not any_warn:
        lines.append("  (none)")
    lines.append("Non-PASS details:")
    for s in report["scenarios"]:
        for p in profiles:
            cell = report["matrix"][s["id"]][p]
            if cell["status"] == "PASS":
                continue
            why = "; ".join(cell["reasons"]) or "no reason recorded"
            q = f"; quirks={','.join(cell['quirks'])}" if cell["quirks"] else ""
            w = f"; warnings={'; '.join(cell['warnings'])}" if cell["warnings"] else ""
            lines.append(f"  {s['id']} / {p}: {cell['status']} - {why}{q}{w}")
    return "\n".join(lines) + "\n"


def calibration_to_text(cal):
    sm = cal["summary"]
    lines = [
        "XenoTest — Falcon calibration check (SIMULATED profile vs recorded console case)",
        f"Status: {cal['status']}  exit={cal['exit_code']}",
        f"Recorded case: {cal['recorded_case']['id']} \"{cal['recorded_case']['title']}\"",
        f"  case file sha256={cal['recorded_case']['sha256']}",
        f"  xex_sha256={cal['recorded_case']['xex_hash']} zip_sha256={cal['recorded_case']['zip_hash']}",
        f"  run log: {cal['recorded_case']['log_ref']} sha256={cal['recorded_case']['log_sha256']}",
        f"Profile: {cal['simulation']['profile']} [{cal['simulation']['profile_calibration']}]",
        "", "Comparison (shared board scenarios with a recorded outcome):",
    ]
    for e in cal["comparison"]:
        lines.append(f"  {e['scenario']:<34}  {e['recorded']['status']:<8}  "
                     f"{e['simulated']['status']:<9}  {e['result'].upper()}")
    for e in cal["comparison"]:
        for w in e["simulated"]["warnings"]:
            lines.append(f"  warning / {e['scenario']} / {e['simulated']['status']}: {w}")
    if cal["unmodelled_observations"]:
        lines += ["", "Unmodelled recorded observations / axis gaps:"]
        lines += [f"  - {n}" for n in cal["unmodelled_observations"]]
    if cal["recorded_notes"]:
        lines += ["", "Recorded notes:"] + [f"  - {n}" for n in cal["recorded_notes"]]
    lines += ["", f"Summary: shared={sm['shared']} matched={sm['matched']} mismatches={sm['mismatches']} "
                  f"unexplained_mismatches={sm['unexplained_mismatches']} not_comparable={sm['not_comparable']} "
                  f"gate_satisfied={'yes' if sm['gate_satisfied'] else 'no'} exit={cal['exit_code']}",
              "Not recorded by this case: " + ", ".join(cal["not_recorded"])]
    return "\n".join(lines) + "\n"


def build_html_report(report, calibration=None):
    def esc(value):
        return html_mod.escape(str(value))
    cand, sm = report["candidate"], report["summary"]
    profiles = [p["board"] for p in report["profiles"]]
    rows = []
    for s in report["scenarios"]:
        tds = [f'<td class="sid" title="{esc(s["title"])}">{esc(s["id"])}</td>']
        for p in profiles:
            cell = report["matrix"][s["id"]][p]
            tip = esc(" | ".join(cell["reasons"] + cell["warnings"]))
            tds.append(f'<td class="status {esc(cell["status"])}" title="{tip}">'
                       f'{esc(STATUS_LABEL.get(cell["status"], cell["status"]))}</td>')
        rows.append("<tr>" + "".join(tds) + "</tr>")
    warnings, nonpass = [], []
    for s in report["scenarios"]:
        for p in profiles:
            cell = report["matrix"][s["id"]][p]
            if cell["warnings"]:
                warnings.append(f"<li><b>{esc(s['id'])} / {esc(p)}</b> ({esc(cell['status'])}): "
                                f"{esc('; '.join(cell['warnings']))}</li>")
            if cell["status"] != "PASS":
                why = "; ".join(cell["reasons"]) or "no reason recorded"
                extra = " ".join(x for x in [
                    f"quirks={','.join(cell['quirks'])}" if cell["quirks"] else "",
                    f"warnings={'; '.join(cell['warnings'])}" if cell["warnings"] else ""] if x)
                nonpass.append(f"<li><b>{esc(s['id'])} / {esc(p)}</b>: "
                               f'<span class="tag {esc(cell["status"])}">{esc(STATUS_LABEL.get(cell["status"], cell["status"]))}</span> '
                               f"{esc(why)}{' — ' + esc(extra) if extra else ''}</li>")
    cal_block = ""
    if calibration:
        cls = "ok" if calibration["status"] == "MATCH" else "warn"
        cal_block = (f'<h2>Falcon calibration check</h2><div class="cal {cls}">Status: {esc(calibration["status"])} '
                     f'· exit {esc(calibration["exit_code"])} · {calibration["summary"]["matched"]}/'
                     f'{calibration["summary"]["shared"]} shared scenarios match · case '
                     f'<code>{esc(calibration["recorded_case"]["id"])}</code></div>'
                     f'<pre>{esc(calibration_to_text(calibration))}</pre>')
    axes = "<br>".join(f"{esc(k)}={esc(v['value'])} ({'default' if v['default'] else 'supplied'})"
                       for k, v in report["axes"].items())
    profs = "<br>".join(f"<b>{esc(p['board'])}</b>: {esc(p['calibration'])}" for p in report["profiles"])
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>XenoTest report — {esc(pathlib.Path(cand['file']).name)}</title>
<style>
:root{{color-scheme:dark}}
body{{font-family:"JetBrains Mono","Cascadia Mono",Consolas,ui-monospace,monospace;margin:0;padding:28px 34px;background:#14181A;color:#E8ECEA;line-height:1.45}}
h1{{font-size:24px;margin:0 0 6px;color:#56B4E9}} h2{{font-size:17px;margin:26px 0 10px;color:#56B4E9}}
code{{font-size:12.5px;color:#67D9E8;word-break:break-all}}
.banner{{border:1px solid #67D9E8;background:#1C2226;color:#67D9E8;padding:10px 14px;border-radius:8px;margin:12px 0 18px;font-weight:600}}
.meta{{display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:10px;margin:14px 0}}
.card{{background:#1C2226;border:1px solid #3C484E;border-radius:10px;padding:12px 14px}}
.card h3{{margin:0 0 8px;font-size:12px;text-transform:uppercase;letter-spacing:.08em;color:#9AA7A0}}
.chips{{display:flex;flex-wrap:wrap;gap:8px;margin:10px 0}}
.chip{{padding:4px 10px;border-radius:999px;font-size:12.5px;font-weight:700;border:1px solid #3C484E;background:#1C2226}}
.chip.pass{{color:#4CAF7D;border-color:#4CAF7D}}.chip.fail{{color:#E05A4E;border-color:#E05A4E}}
.chip.unknown,.chip.sim{{color:#67D9E8;border-color:#67D9E8}}
table{{border-collapse:separate;border-spacing:4px;font-size:13px;margin-top:8px}}
th{{color:#9AA7A0;font-size:12px;text-transform:uppercase;letter-spacing:.05em;padding:4px 8px;text-align:center}}
th.scen{{text-align:left}} td.sid{{font-size:12px;padding:4px 10px 4px 4px;white-space:nowrap}}
td.status{{font-weight:800;text-align:center;border-radius:6px;padding:5px 9px;min-width:74px;font-size:12px}}
td.PASS,.tag.PASS{{background:#1C2226;color:#4CAF7D;border:1px solid #4CAF7D}}
td.FAIL,.tag.FAIL{{background:#1C2226;color:#E05A4E;border:1px solid #E05A4E}}
td.UNKNOWN,.tag.UNKNOWN{{background:#1C2226;color:#67D9E8;border:1px solid #67D9E8}}
.tag{{padding:1px 7px;border-radius:5px;font-weight:700;font-size:11.5px}}
ul{{margin:8px 0;padding-left:22px}} li{{margin:4px 0}}
pre{{background:#1C2226;border:1px solid #3C484E;border-radius:8px;padding:12px;overflow:auto;font-size:12px;white-space:pre-wrap}}
.cal{{padding:9px 12px;border-radius:8px;font-weight:600;margin-bottom:8px;border:1px solid #4CAF7D;background:#1C2226;color:#4CAF7D}}
.cal.warn{{border-color:#67D9E8;color:#67D9E8}} .muted{{color:#9AA7A0;font-size:12.5px}}
</style></head><body>
<h1>XenoTest — difference matrix</h1>
<div class="banner">SIMULATED results — not console evidence.</div>
<div class="chips"><span class="chip sim">SIMULATED</span><span class="chip pass">PASS {esc(sm['PASS'])}</span>
<span class="chip fail">FAIL {esc(sm['FAIL'])}</span><span class="chip unknown">UNKNOWN {esc(sm['UNKNOWN'])}</span>
<span class="chip">scenarios {esc(sm['scenarios'])} · profiles {esc(sm['profiles'])} · exit {esc(report['exit_code'])}</span></div>
<div class="meta">
<div class="card"><h3>Candidate</h3><div><code>{esc(cand['file'])}</code></div>
<div class="muted">bytes {esc(cand['bytes'])} · sha256 <code>{esc(cand['sha256'])}</code></div></div>
<div class="card"><h3>Run binding</h3><div class="muted">profile set <code>{esc(report['profile_set_version'])}</code><br>
quirk registry <code>{esc(report['quirk_registry_version'])}</code><br>
scenario set <code>{esc(report['scenario_set_version'])}</code></div></div>
<div class="card"><h3>Axes, faults, seed</h3><div class="muted">{axes}<br>faults {esc(report['faults'])} · seed {esc(report['seed'])}</div></div>
<div class="card"><h3>Profiles &amp; calibration</h3><div class="muted">{profs}</div></div></div>
<h2>Difference matrix</h2>
<table><thead><tr><th class="scen">Scenario</th>{''.join(f'<th>{esc(p)}</th>' for p in profiles)}</tr></thead>
<tbody>{''.join(rows)}</tbody></table>
<h2>Warnings (including PASS cells)</h2>{'<ul>' + ''.join(warnings) + '</ul>' if warnings else '<p class="muted">(none)</p>'}
<h2>Non-PASS details</h2>{'<ul>' + ''.join(nonpass) + '</ul>' if nonpass else '<p class="muted">(none)</p>'}
{cal_block}
<h2>Run log</h2><pre>{esc(report_to_text(report))}</pre>
</body></html>
"""


def export_report(report, dest, calibration=None):
    resolved = pathlib.Path(dest).expanduser()
    cand = pathlib.Path(report["candidate"]["file"]).expanduser()
    if resolved.resolve() == cand.resolve():
        raise ValueError("export destination is the candidate file itself")
    if not resolved.is_absolute():
        resolved = pathlib.Path.cwd() / resolved
    ext = resolved.suffix.lower()
    resolved.parent.mkdir(parents=True, exist_ok=True)
    if ext == ".json":
        resolved.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    elif ext in (".html", ".htm"):
        resolved.write_text(build_html_report(report, calibration), encoding="utf-8")
    elif ext in (".txt", ".md", ".log"):
        body = report_to_text(report).rstrip() + "\n"
        if calibration:
            body += "\n--- Falcon calibration check ---\n" + calibration_to_text(calibration)
        resolved.write_text(body, encoding="utf-8")
    else:
        raise ValueError(f"unsupported export format '{ext or '(none)'}'; use .html, .json or .txt")
    return str(resolved)


# ------------------------------------------------------------------ widgets
class Banner(Static):
    def on_mount(self):
        self.refresh_banner()

    def on_resize(self):
        self.refresh_banner()

    def refresh_banner(self):
        if self.size.width >= 100:
            self.update("\n".join(ASCII_TITLE) + "\n[#9AA7A0]360 BOARD SIMULATOR[/]")
        else:
            self.update("[bold #56B4E9]XenoTest[/]\n[#9AA7A0]360 BOARD SIMULATOR[/]")


def panel(title, *children, classes="", id=None):
    box = Vertical(*children, classes=f"panel {classes}", id=id)
    box.border_title = f"┐{title.upper()}┌"
    return box


class BaseScreen(Screen):
    HINTS = "↑↓ move   Enter select   r run   l logs   ? help   q quit"
    BINDINGS = [
        Binding("q", "quit_app", "Quit", show=False),
        Binding("m", "goto_menu", "Menu", show=False),
        Binding("question_mark", "goto_help", "Help", show=False),
        Binding("escape", "back", "Back", show=False),
    ]

    def compose(self) -> ComposeResult:
        yield Banner(classes="banner")
        yield from self.body()
        yield Static(self.HINTS, classes="hints")

    def body(self):
        yield Static("")

    @property
    def xt(self):
        return self.app

    def action_quit_app(self):
        self.app.exit()

    def action_goto_menu(self):
        self.app.switch_screen("menu")

    def action_goto_help(self):
        self.app.push_screen("help")

    def action_back(self):
        if len(self.app.screen_stack) > 1:
            self.app.pop_screen()
        else:
            self.app.switch_screen("menu")

    def flash_text(self):
        f = self.xt.flash
        if not f:
            return ""
        color = {"ok": "#4CAF7D", "err": "#E05A4E", "info": "#67D9E8"}[f[0]]
        return f"[{color}]{m(f[1])}[/]"



def rebuild_list(lv, rows):
    """rows: [(key, markup)] — update labels in place when shape is unchanged
    (ListView.clear() is async, so rebuilding with same ids collides)."""
    keys = [k for k, _ in rows]
    if getattr(lv, "_row_keys", None) == keys and len(lv.children) == len(rows):
        for item, (_, text) in zip(lv.children, rows):
            item.query_one(Label).update(text)
        return
    lv._row_keys = keys
    lv._gen = getattr(lv, "_gen", 0) + 1
    index = lv.index
    lv.clear()
    for i, (_, text) in enumerate(rows):
        lv.append(ListItem(Label(text), id=f"row-{lv._gen}-{i}"))
    if rows:
        lv.index = min(index or 0, len(rows) - 1)

# ------------------------------------------------------------------ menu
MENU_ITEMS = [("run", "Run simulation"), ("calibration", "Calibration"),
              ("results", "Results"), ("logs", "Logs"), ("export", "Export"),
              ("help", "Help"), ("quit", "Quit")]


class MenuScreen(BaseScreen):
    BINDINGS = BaseScreen.BINDINGS + [
        Binding("r", "menu_run", "", show=False),
        Binding("c", "menu_calibration", "", show=False),
        Binding("l", "menu_logs", "", show=False),
        Binding("e", "menu_export", "", show=False),
        Binding("h", "goto_help", "", show=False),
    ]

    def body(self):
        items = []
        for mid, label in MENU_ITEMS:
            disabled = mid in ("results", "logs", "export") and not self.xt.report
            text = f"[#9AA7A0]{label}[/]" if disabled else label
            items.append(ListItem(Label(text), id=f"menu-{mid}"))
        left = Vertical(panel("Menu", ListView(*items, id="menu-list")),
                        panel("Session", Static("", id="session")), classes="col-left")
        yield Horizontal(left, panel("Results", Static("", id="menu-results"), classes="grow"))

    def on_mount(self):
        self.refresh_panels()
        self.query_one("#menu-list", ListView).focus()

    def on_screen_resume(self):
        self.refresh_panels()

    def refresh_panels(self):
        xt = self.xt
        falcon = next((p for p in xt.catalog if p["board"] == "falcon"), None)
        cal_val = ("calibrated" if falcon and falcon["calibration"].startswith("calibrated")
                   else "not calibrated" if falcon else
                   "unavailable" if xt.calibration_error else "—")
        cand_hash = xt.candidate_hash()
        match = bool(cand_hash and xt.calibration
                     and cand_hash == xt.calibration["recorded_case"]["xex_hash"])
        cand_val = "= MATCH" if match else "selected" if xt.candidate else "—"
        kernel = (xt.axes["kernel"] or AXIS_DEFAULTS["kernel"]).strip()
        kernel_short = kernel.split(".")[2] if kernel.startswith("2.0.") and kernel.endswith(".0") else kernel
        names = [p["display_name"] for p in xt.catalog if p["board"] in xt.selected]
        board_val = (names[0] if len(names) == 1 else "Falcon" if "falcon" in xt.selected
                     else f"{len(names)} boards" if names else "—")
        last = (f"{xt.report['summary']['PASS']} PASS · {xt.report['summary']['FAIL']} FAIL · "
                f"{xt.report['summary']['UNKNOWN']} UNKNOWN") if xt.report else "—"
        rows = [("Board", board_val), ("Kernel", kernel_short), ("Candidate", cand_val),
                ("Build hash", short_hash(cand_hash)), ("Last run", last),
                ("Calibration", cal_val)]
        self.query_one("#session", Static).update(
            "\n".join(f"[#9AA7A0]{k:<12}[/] {m(v)}" for k, v in rows))
        if xt.load_error:
            text = f"[#E05A4E]Profiles failed to load: {m(xt.load_error)}[/]"
        elif xt.report:
            sm = xt.report["summary"]
            text = (f"[#67D9E8]SIMULATED[/] — not console proof\n\n"
                    f"[#4CAF7D]✓ PASS {esc(sm['PASS'])}[/]   [#E05A4E]✕ FAIL {esc(sm['FAIL'])}[/]   "
                    f"[#67D9E8]? UNKNOWN {esc(sm['UNKNOWN'])}[/]\n"
                    f"scenarios {esc(sm['scenarios'])} · profiles {esc(sm['profiles'])} · exit {xt.report['exit_code']}\n\n"
                    f"Candidate {m(truncate_middle(xt.report['candidate']['file'], 60))}\n"
                    f"sha256 {short_hash(xt.report['candidate']['sha256'])}")
        else:
            text = ("[#67D9E8]SIMULATED[/] results only — not console proof.\n\n"
                    "No run yet. Pick a plugin build (.xex), choose boards,\n"
                    "then run the matrix across all 8 Xbox 360 boards.\n"
                    "Only Falcon is calibrated from a real console;\n"
                    "other boards stay UNKNOWN where evidence is missing.")
        flash = self.flash_text()
        self.query_one("#menu-results", Static).update(text + (f"\n\n{flash}" if flash else ""))

    def activate(self, mid):
        xt = self.xt
        if mid in ("results", "logs", "export") and not xt.report:
            xt.flash = ("info", "No run yet — press r to run simulation.")
            self.refresh_panels()
            return
        xt.flash = None
        if mid == "run":
            self.app.switch_screen("setup")
        elif mid == "calibration":
            self.app.push_screen("calibration")
        elif mid == "results":
            self.app.switch_screen("results")
        elif mid == "logs":
            self.app.push_screen("logs")
        elif mid == "export":
            self.app.push_screen("export")
        elif mid == "help":
            self.app.push_screen("help")
        elif mid == "quit":
            self.app.exit()

    def on_list_view_selected(self, event):
        self.activate(event.item.id.removeprefix("menu-"))

    def action_menu_run(self):
        self.activate("run")

    def action_menu_calibration(self):
        self.activate("calibration")

    def action_menu_logs(self):
        self.activate("logs")

    def action_menu_export(self):
        self.activate("export")

    def action_back(self):
        pass


# ------------------------------------------------------------------ setup
class SetupScreen(BaseScreen):
    HINTS = "↑↓ field   Enter select   r run   p pick .xex   b boards   l logs   ? help   Esc back"
    BINDINGS = BaseScreen.BINDINGS + [
        Binding("r", "run_sim", "", show=False),
        Binding("p", "pick", "", show=False),
        Binding("b", "boards", "", show=False),
        Binding("l", "logs", "", show=False),
    ]
    FIELDS = ["candidate", "profiles", "kernel", "dashboard", "mod", "faults", "seed", "run", "back"]

    def body(self):
        left = panel("Setup", ListView(id="setup-list"), classes="col-left")
        right = Vertical(panel("Selected field", Static("", id="setup-help")),
                         panel("Command", Static("", id="setup-cmd")),
                         panel("Notes", Static("", id="setup-notes")), classes="grow")
        yield Horizontal(left, right)

    def field_rows(self):
        xt = self.xt
        cand = truncate_middle(xt.candidate, 52) if xt.candidate else "(not selected — press Enter to pick .xex)"
        n, total = len(xt.selected), len(xt.catalog)
        prof = (f"{n}/{total} selected" + (" · all boards" if n == total and total else
                " · none (pick at least one)" if n == 0 else "")) if total else "loading profiles…"
        def axis(f):
            return xt.axes[f] or f"(default: {AXIS_DEFAULTS[f]})"
        return [("candidate", "Candidate", cand), ("profiles", "Profiles", prof),
                ("kernel", "Kernel", axis("kernel")), ("dashboard", "Dashboard", axis("dashboard")),
                ("mod", "Mod", axis("mod")),
                ("faults", "Faults", "none (normal values)" if xt.faults == "none"
                 else "all (inject every declared fault)"),
                ("seed", "Seed", xt.seed), ("run", "Run simulation", "▶ start matrix run"),
                ("back", "Back", "return to main menu")]

    def refresh_setup(self):
        lv = self.query_one("#setup-list", ListView)
        rebuild_list(lv, [(fid, f"{label:<15} [#9AA7A0]{m(value)}[/]")
                          for fid, label, value in self.field_rows()])
        self.update_side(self.FIELDS[lv.index or 0])

    def update_side(self, fid):
        xt = self.xt
        self.query_one("#setup-help", Static).update(SETUP_HELP[fid])
        boards = [p["board"] for p in xt.catalog if p["board"] in xt.selected]
        prof = "all" if len(boards) == len(xt.catalog) and boards else ",".join(boards) or "<none>"
        parts = ["python", "app/xboxsim.py", "simulate", "--candidate",
                 f'"{xt.candidate}"' if xt.candidate else "<pick a .xex>", "--profiles", prof]
        for f in ("kernel", "dashboard", "mod"):
            if xt.axes[f].strip():
                parts += [f"--{f}", xt.axes[f].strip()]
        parts += ["--faults", xt.faults, "--seed", xt.seed or "42", "--json"]
        self.query_one("#setup-cmd", Static).update(m(" ".join(parts)))
        flash = self.flash_text()
        self.query_one("#setup-notes", Static).update(
            "[#67D9E8]SIMULATED[/] only. Candidate is hashed, never executed.\n"
            "Only Falcon is calibrated; missing evidence stays UNKNOWN."
            + (f"\n\n{flash}" if flash else ""))

    def on_mount(self):
        self.refresh_setup()
        self.query_one("#setup-list", ListView).focus()

    def on_screen_resume(self):
        self.refresh_setup()

    def on_list_view_highlighted(self, event):
        lv = self.query_one("#setup-list", ListView)
        if lv.index is not None:
            self.update_side(self.FIELDS[lv.index])

    def on_list_view_selected(self, event):
        lv = self.query_one("#setup-list", ListView)
        self.activate(self.FIELDS[lv.index or 0])

    def activate(self, fid):
        xt = self.xt
        xt.flash = None
        if fid == "candidate":
            self.app.push_screen(PickerScreen())
        elif fid == "profiles":
            self.app.push_screen(BoardsScreen())
        elif fid in ("kernel", "dashboard", "mod"):
            self.app.push_screen(AxisScreen(fid))
        elif fid == "faults":
            xt.faults = "all" if xt.faults == "none" else "none"
            self.refresh_setup()
        elif fid == "seed":
            self.app.push_screen(PromptScreen(
                "Seed", "Deterministic seed printed in the report (integer, for example 42).",
                xt.seed, "42", self._set_seed))
        elif fid == "run":
            self.action_run_sim()
        elif fid == "back":
            self.app.switch_screen("menu")

    def _set_seed(self, value):
        t = value.strip()
        if not t.lstrip("-").isdigit():
            return "Seed must be an integer, for example 42."
        self.xt.seed = t
        return None

    def action_run_sim(self):
        self.xt.start_run()

    def action_pick(self):
        self.app.push_screen(PickerScreen())

    def action_boards(self):
        self.app.push_screen(BoardsScreen())

    def action_logs(self):
        if self.xt.report:
            self.app.push_screen("logs")
        else:
            self.xt.flash = ("info", "No run yet — press r to run simulation.")
            self.refresh_setup()

    def action_back(self):
        self.app.switch_screen("menu")


# ------------------------------------------------------------------ boards
class BoardsScreen(BaseScreen):
    HINTS = "↑↓ move   Space toggle   a all   n none   Enter confirm   Esc back"
    BINDINGS = BaseScreen.BINDINGS + [
        Binding("space", "toggle", "", show=False),
        Binding("a", "all", "", show=False),
        Binding("n", "none", "", show=False),
        Binding("enter", "confirm", "", show=False),
    ]

    def body(self):
        yield Horizontal(panel("Profiles", ListView(id="boards-list"), classes="col-left"),
                         panel("Board detail", Static("", id="board-detail"), classes="grow"))

    def refresh_boards(self):
        lv = self.query_one("#boards-list", ListView)
        rows = []
        for p in self.xt.catalog:
            mark = "☑" if p["board"] in self.xt.selected else "☐"
            star = " *" if p["calibration"].startswith("calibrated") else ""
            rows.append((p["board"], f"{mark} {m(p['display_name'])}{star}  [#9AA7A0]{m(p['form_factor'])}[/]"))
        rebuild_list(lv, rows)
        if self.xt.catalog:
            self.show_detail(self.xt.catalog[lv.index or 0])

    def show_detail(self, p):
        yn = lambda v: "yes" if v is True else "no" if v is False else "UNKNOWN"
        self.query_one("#board-detail", Static).update(
            f"[bold #56B4E9]{m(p['display_name'])}[/] ({m(p['board'])})\n\n"
            f"Form factor   {m(p['form_factor'])}\nUSB ports     {m(p['usb_ports'])}\n"
            f"Built-in Wi-Fi {yn(p['wifi_builtin'])}\nMU slots      {m(p['memory_card_slots'])}\n"
            f"Storage       {m(p['internal_storage'])}\n"
            f"Quirks        {m(', '.join(p['quirks']) or '-')}\n"
            f"Kernels tested {m(', '.join(p['kernels_tested']) or '—')}\n"
            f"Dashboards    {m(', '.join(p['dashboards']) or '—')}\n\n"
            f"Calibration: {m(p['calibration'])}")

    def on_mount(self):
        self.refresh_boards()
        self.query_one("#boards-list", ListView).focus()

    def on_list_view_highlighted(self, event):
        lv = self.query_one("#boards-list", ListView)
        if lv.index is not None and self.xt.catalog:
            self.show_detail(self.xt.catalog[lv.index])

    def on_list_view_selected(self, event):
        self.action_confirm()

    def action_toggle(self):
        lv = self.query_one("#boards-list", ListView)
        if lv.index is None or not self.xt.catalog:
            return
        board = self.xt.catalog[lv.index]["board"]
        self.xt.selected.symmetric_difference_update({board})
        self.refresh_boards()

    def action_all(self):
        self.xt.selected = {p["board"] for p in self.xt.catalog}
        self.refresh_boards()

    def action_none(self):
        self.xt.selected = set()
        self.refresh_boards()

    def action_confirm(self):
        self.app.pop_screen()


# ------------------------------------------------------------------ axis
class AxisScreen(BaseScreen):
    HINTS = "↑↓ move   Enter select   Esc cancel"

    def __init__(self, field):
        super().__init__()
        self.field = field

    def options(self):
        f = self.field
        opts = [("", "(default)", f"Uses {AXIS_DEFAULTS[f]}; the report labels it as the default. Basis: {AXIS_BASIS[f]}")]
        for v in AXIS_CHOICES[f]:
            if f == "dashboard" and v == "Aurora":
                desc = "Recorded dashboard value (Omar's console); axes are recorded context, not a behaviour model"
            elif f == "mod" and v == "PeerSlop":
                desc = "Recorded softmod value (Omar's console); axes are recorded context, not a behaviour model"
            else:
                desc = "Explicit axis value recorded in the report (axes do not silently change board results)"
            opts.append((v, v, desc))
        opts.append(("__custom__", "Custom value…", "Type any custom value for this axis"))
        return opts

    def body(self):
        opts = self.options()
        yield Horizontal(
            panel(f"{self.field} axis",
                  OptionList(*[Option(label, id=f"axis-{i}") for i, (_, label, _) in enumerate(opts)],
                             id="axis-list"), classes="col-left"),
            panel("Axis detail", Static("", id="axis-detail"), classes="grow"))

    def on_mount(self):
        opts = self.options()
        current = self.xt.axes[self.field]
        idx = next((i for i, (v, _, _) in enumerate(opts) if v == current), len(opts) - 1)
        ol = self.query_one("#axis-list", OptionList)
        ol.highlighted = idx
        ol.focus()
        self.query_one("#axis-detail", Static).update(opts[idx][2])

    def on_option_list_option_highlighted(self, event):
        self.query_one("#axis-detail", Static).update(self.options()[event.option_index][2])

    def on_option_list_option_selected(self, event):
        value = self.options()[event.option_index][0]
        if value == "__custom__":
            field = self.field
            self.app.push_screen(PromptScreen(
                f"Custom {field}",
                f"Custom value for the {field} axis (recorded in the report; leave empty for default)",
                self.xt.axes[field], f"e.g. {AXIS_DEFAULTS[field]}",
                lambda v: self._set_custom(field, v)))
        else:
            self.xt.axes[self.field] = value
            self.app.pop_screen()

    def _set_custom(self, field, value):
        self.xt.axes[field] = value.strip()
        # pop prompt + this axis screen, back to setup
        self.app.pop_screen()
        return None


# ------------------------------------------------------------------ picker
class PickerScreen(BaseScreen):
    HINTS = "↑↓ move   Enter open/select   Backspace up   p type path   Esc cancel"
    BINDINGS = BaseScreen.BINDINGS + [
        Binding("backspace", "up", "", show=False),
        Binding("p", "type_path", "", show=False),
    ]

    def __init__(self, start=None):
        super().__init__()
        self.cwd = pathlib.Path(start) if start else ROOT
        self.entries = []

    def body(self):
        yield panel("Pick candidate (.xex)",
                    Static("", id="picker-cwd"), ListView(id="picker-list"),
                    Static("", id="picker-note"))

    def list_dir(self, directory):
        entries = []
        try:
            items = list(directory.iterdir())
        except OSError as exc:
            return entries, str(exc)
        if directory.parent != directory:
            entries.append(("../", directory.parent, True))
        for d in sorted((i for i in items if i.is_dir()), key=lambda i: i.name.lower()):
            entries.append((d.name + "/", d, True))
        for f in sorted((i for i in items if i.is_file() and i.name.lower().endswith(".xex")),
                        key=lambda i: i.name.lower()):
            entries.append((f.name, f, False))
        return entries, None

    def refresh_picker(self):
        self.entries, error = self.list_dir(self.cwd)
        self.query_one("#picker-cwd", Static).update(f"[#9AA7A0]{m(self.cwd)}[/]")
        lv = self.query_one("#picker-list", ListView)
        rebuild_list(lv, [(str(path), f"{'📁' if is_dir else '▦'} {m(name)}")
                          for name, path, is_dir in self.entries])
        if self.entries:
            lv.index = 0
        note = error or ("" if any(not d for _, _, d in self.entries)
                         else "No .xex files in this folder — open a subfolder or press p to type a path.")
        self.query_one("#picker-note", Static).update(f"[#67D9E8]{m(note)}[/]" if note else "")

    def on_mount(self):
        cand = self.xt.candidate
        if cand and pathlib.Path(cand).parent.is_dir():
            self.cwd = pathlib.Path(cand).resolve().parent
        elif not self.cwd.is_dir():
            self.cwd = ROOT
        self.refresh_picker()
        self.query_one("#picker-list", ListView).focus()

    def on_list_view_selected(self, event):
        lv = self.query_one("#picker-list", ListView)
        name, path, is_dir = self.entries[lv.index or 0]
        if is_dir:
            self.cwd = path
            self.refresh_picker()
        else:
            self.xt.candidate = str(path)
            self.xt.flash = ("ok", f"Candidate selected: {path}")
            self.app.pop_screen()

    def action_up(self):
        if self.cwd.parent != self.cwd:
            self.cwd = self.cwd.parent
            self.refresh_picker()

    def action_type_path(self):
        self.app.push_screen(PromptScreen(
            "Candidate path", "Type the full path to the plugin build (.xex). It is hashed, never executed.",
            self.xt.candidate or "", "/path/to/build.xex", self._set_path))

    def _set_path(self, value):
        resolved = pathlib.Path(value.strip()).expanduser()
        if not resolved.is_file():
            return f"Candidate file not found: {value.strip()}"
        self.xt.candidate = str(resolved.resolve())
        self.xt.flash = ("ok", f"Candidate selected: {resolved}")
        self.app.pop_screen()  # also leave picker, back to setup
        return None


# ------------------------------------------------------------------ prompt
class PromptScreen(BaseScreen):
    HINTS = "Enter select   Esc cancel"
    BINDINGS = [Binding("escape", "back", "", show=False)]

    def __init__(self, title, description, value, placeholder, on_submit):
        super().__init__()
        self.title_text, self.description = title, description
        self.value, self.placeholder, self.on_submit = value, placeholder, on_submit

    def body(self):
        yield Vertical(panel(self.title_text,
                             Static(m(self.description)), Input(value=self.value,
                             placeholder=self.placeholder, id="prompt-input"),
                             Static("", id="prompt-error")), classes="prompt-box")

    def on_mount(self):
        inp = self.query_one("#prompt-input", Input)
        inp.focus()
        inp.select_all()

    def on_input_submitted(self, event):
        error = self.on_submit(event.value)
        if error:
            self.query_one("#prompt-error", Static).update(f"[#E05A4E]{m(error)}[/]")
        else:
            self.app.pop_screen()

    def action_back(self):
        self.app.pop_screen()


# ------------------------------------------------------------------ running
class RunningScreen(BaseScreen):
    HINTS = "s stop   Esc stop"
    BINDINGS = [Binding("s", "stop", "", show=False),
                Binding("escape", "stop", "", show=False)]

    def body(self):
        yield panel("Running", LoadingIndicator(id="spinner"),
                    Static("Running simulator…", id="running-status"))
        yield panel("Live log", RichLog(id="live-log", wrap=True), classes="grow")

    def on_mount(self):
        self.query_one("#live-log", RichLog).focus()
        self.run_simulation()

    @work(thread=True, exclusive=True)
    def run_simulation(self):
        xt = self.xt
        opts = xt.run_opts
        log = self.query_one("#live-log", RichLog)
        for line in xt.activity:
            self.app.call_from_thread(log.write, line)
        boards = opts["profiles"]
        args = [sys.executable, str(XBOXSIM), "simulate", f"--candidate={opts['candidate']}",
                "--profiles=" + ("all" if boards == "all" else ",".join(boards)),
                f"--faults={opts['faults']}", f"--seed={opts['seed']}", "--json"]
        for f in ("kernel", "dashboard", "mod"):
            if opts.get(f):
                args.append(f"--{f}={opts[f]}")
        shown = " ".join(f'"{a}"' if " " in a else a for a in
                         ["python", "app/xboxsim.py"] + args[2:])
        self._log(f"$ {shown}")
        try:
            proc = subprocess.Popen(args, cwd=ROOT, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, text=True, env=_env())
        except OSError as exc:
            self.app.call_from_thread(xt.finish_run_error, str(exc))
            return
        xt.run_proc = proc
        self._log(f"› simulator process started (pid {proc.pid}) — hashing candidate, "
                  "loading profiles and scenarios")
        stdout, stderr = proc.communicate()
        if xt.run_stopped:
            self._log("■ simulation stopped by user")
            self.app.call_from_thread(xt.finish_run_stopped)
            return
        for line in stderr.strip().splitlines():
            if line.strip():
                self._log(f"! {line}")
        if proc.returncode in (0, 1, 2) and stdout.strip().startswith("{"):
            report = json.loads(stdout)
            self._log(f"✓ candidate sha256={report['candidate']['sha256']} "
                      f"bytes={report['candidate']['bytes']}")
            sm = report["summary"]
            self._log(f"✓ report received: scenarios={sm['scenarios']} profiles={sm['profiles']} "
                      f"PASS={sm['PASS']} FAIL={sm['FAIL']} UNKNOWN={sm['UNKNOWN']} "
                      f"exit={report['exit_code']}")
            self.app.call_from_thread(xt.finish_run_ok, report)
        else:
            msg = stderr.strip() or stdout.strip() or f"simulator exited {proc.returncode}"
            self._log(f"✗ {msg}")
            self.app.call_from_thread(xt.finish_run_error, msg)

    def _log(self, line):
        self.xt.activity.append(line)
        self.app.call_from_thread(self.query_one("#live-log", RichLog).write, line)

    def action_stop(self):
        self.xt.stop_run()


class RunErrorScreen(BaseScreen):
    HINTS = "Enter back to setup   Esc back to setup"
    BINDINGS = [Binding("enter", "back", "", show=False),
                Binding("escape", "back", "", show=False)]

    def body(self):
        yield panel("Error", Static(f"[#E05A4E]{m(self.xt.run_error or 'Run failed')}[/]"))
        yield panel("Activity log", RichLog(id="error-log", wrap=True), classes="grow")

    def on_mount(self):
        log = self.query_one("#error-log", RichLog)
        for line in self.xt.activity:
            log.write(line)
        log.focus()

    def action_back(self):
        self.app.switch_screen("setup")


# ------------------------------------------------------------------ results
class ResultsScreen(BaseScreen):
    HINTS = "↑↓←→ cell   Enter logs   c calibration   e export   r run   Esc setup   m menu   q quit"
    BINDINGS = BaseScreen.BINDINGS + [
        Binding("c", "calibration", "", show=False),
        Binding("e", "export", "", show=False),
        Binding("r", "rerun", "", show=False),
        Binding("enter", "logs", "", show=False),
    ]

    def body(self):
        yield panel("Results — SIMULATED matrix", DataTable(id="matrix"), classes="grow")
        yield panel("Detail", Static("", id="cell-detail"), classes="detail")

    def on_mount(self):
        self.build_matrix()
        self.query_one("#matrix", DataTable).focus()

    def on_screen_resume(self):
        self.build_matrix()

    def build_matrix(self):
        report = self.xt.report
        table = self.query_one("#matrix", DataTable)
        table.clear(columns=True)
        if not report:
            self.query_one("#cell-detail", Static).update("No run yet — press r to run simulation.")
            return
        table.cursor_type = "cell"
        table.add_column("Scenario", width=38)
        for p in report["profiles"]:
            star = "*" if p["calibration"].startswith("calibrated") else ""
            table.add_column(f"{m(p['board'])}{star}", width=11)
        for s in report["scenarios"]:
            row = [m(s["id"])]
            for p in report["profiles"]:
                status = report["matrix"][s["id"]][p["board"]]["status"]
                row.append(f"[{STATUS_COLOR[status]}]{STATUS_LABEL[status]}[/]")
            table.add_row(*row)
        self.show_detail(0, 0)

    def show_detail(self, row, col):
        report = self.xt.report
        if not report or row >= len(report["scenarios"]) or col >= len(report["profiles"]):
            return
        s, p = report["scenarios"][row], report["profiles"][col]
        cell = report["matrix"][s["id"]][p["board"]]
        color = STATUS_COLOR[cell["status"]]
        lines = [f"[bold #56B4E9]{m(s['id'])}  ·  {m(p['board'])}[/]",
                 f"[#9AA7A0]{m(s['title'])}[/]",
                 f"[{color}]status {m(cell['status'])}[/]   evidence_level {m(cell['evidence_level'])}   "
                 f"console_verified {str(cell['console_verified']).lower()}"]
        if cell["warnings"]:
            lines.append(f"[#67D9E8]warnings: {m('; '.join(cell['warnings']))}[/]")
        lines.append(f"reasons: {m('; '.join(cell['reasons']) or '(none)')}")
        if cell["quirks"]:
            lines.append(f"[#9AA7A0]quirks: {m(', '.join(cell['quirks']))}[/]")
        lines.append(f"[#9AA7A0]profile calibration: {m(p['calibration'])}[/]")
        lines.append(f"[#9AA7A0]boundary: {m(s['boundary'])}   origin: {m(s['origin'])}"
                     f"{'   seeded' if s['seeded'] else ''}[/]")
        self.query_one("#cell-detail", Static).update("\n".join(lines))

    def on_data_table_cell_highlighted(self, event):
        row, col = event.coordinate
        if col > 0:
            self.show_detail(row, col - 1)

    def on_data_table_cell_selected(self, event):
        self.action_logs()

    def action_logs(self):
        if self.xt.report:
            self.app.push_screen("logs")

    def action_calibration(self):
        self.app.push_screen("calibration")

    def action_export(self):
        if self.xt.report:
            self.app.push_screen("export")

    def action_rerun(self):
        self.xt.start_run()

    def action_back(self):
        self.app.switch_screen("setup")


# ------------------------------------------------------------------ text screens
class LogsScreen(BaseScreen):
    HINTS = "↑↓ PgUp/PgDn scroll   c calibration   e export   Esc results   m menu"
    BINDINGS = BaseScreen.BINDINGS + [
        Binding("c", "calibration", "", show=False),
        Binding("e", "export", "", show=False),
    ]

    def body(self):
        yield panel("Logs", RichLog(id="logs", wrap=True), classes="grow")

    def on_mount(self):
        log = self.query_one("#logs", RichLog)
        if self.xt.report:
            text = (report_to_text(self.xt.report) + "\n----- ACTIVITY LOG -----\n"
                    + ("\n".join(self.xt.activity) or "(no activity recorded)") + "\n")
            for line in text.splitlines():
                log.write(line)
        log.focus()

    def action_calibration(self):
        self.app.push_screen("calibration")

    def action_export(self):
        if self.xt.report:
            self.app.push_screen("export")

    def action_back(self):
        self.app.pop_screen()


class CalibrationScreen(BaseScreen):
    HINTS = "↑↓ PgUp/PgDn scroll   r refresh   Esc back"
    BINDINGS = BaseScreen.BINDINGS + [
        Binding("r", "refresh", "", show=False),
    ]

    def body(self):
        yield panel("Calibration", Static("", id="cal-summary"))
        yield panel("Calibration report", RichLog(id="cal-log", wrap=True), classes="grow")

    def on_mount(self):
        self.refresh_cal()
        self.query_one("#cal-log", RichLog).focus()

    def refresh_cal(self):
        xt = self.xt
        if xt.calibration:
            cal = xt.calibration
            ok = cal["status"] == "MATCH"
            color = "#4CAF7D" if ok else "#67D9E8"
            self.query_one("#cal-summary", Static).update(
                f"[{color}]Status: {m(cal['status'])}[/]  exit={cal['exit_code']}  "
                f"{cal['summary']['matched']}/{cal['summary']['shared']} shared scenarios match\n"
                "[#9AA7A0]SIMULATED profile vs recorded Falcon console case — "
                "not console evidence.[/]")
            text = (calibration_to_text(cal)
                    + "\nRecorded case: calibration/console-case-20261230/case.json (evidence logs in evidence/)\n")
        else:
            self.query_one("#cal-summary", Static).update(
                f"[#E05A4E]Falcon calibration check failed[/]")
            text = f"Falcon calibration check failed:\n{xt.calibration_error}\n"
        log = self.query_one("#cal-log", RichLog)
        log.clear()
        for line in text.splitlines():
            log.write(line)

    def action_refresh(self):
        self.xt.load_calibration()
        self.refresh_cal()
        if self.xt.calibration:
            self.xt.flash = ("ok", f"Calibration refreshed: {self.xt.calibration['status']} "
                                   f"(exit {self.xt.calibration['exit_code']})")

class HelpScreen(BaseScreen):
    HINTS = "↑↓ PgUp/PgDn scroll   Esc back"

    def body(self):
        yield panel("Help", RichLog(id="help-log", wrap=True), classes="grow")

    def on_mount(self):
        log = self.query_one("#help-log", RichLog)
        for line in HELP_TEXT.splitlines():
            log.write(line)
        log.focus()


# ------------------------------------------------------------------ export
EXPORT_FORMATS = [
    ("html", "HTML report", ".html",
     "Self-contained styled report: metadata, coloured matrix, warnings, non-PASS details, calibration, log"),
    ("json", "JSON report", ".json", "Exact hash-bound simulator report (x360sim-matrix-v1)"),
    ("txt", "Text report", ".txt", "Plain matrix + non-PASS details + Falcon calibration summary"),
]


class ExportScreen(BaseScreen):
    HINTS = "↑↓ move   Enter select   Esc back"

    def body(self):
        yield Horizontal(
            panel("Export", OptionList(*[Option(label, id=f"export-{fid}")
                                         for fid, label, _, _ in EXPORT_FORMATS],
                                       id="export-list"), classes="col-left"),
            Vertical(panel("Selected format", Static(EXPORT_FORMATS[0][3], id="export-desc")),
                     Static("", id="export-flash")), classes="grow")

    def on_mount(self):
        self.query_one("#export-list", OptionList).focus()
        self.query_one("#export-flash", Static).update(self.flash_text())

    def on_screen_resume(self):
        self.query_one("#export-flash", Static).update(self.flash_text())

    def on_option_list_option_highlighted(self, event):
        self.query_one("#export-desc", Static).update(EXPORT_FORMATS[event.option_index][3])

    def on_option_list_option_selected(self, event):
        fid, label, ext, _ = EXPORT_FORMATS[event.option_index]
        self.app.push_screen(PromptScreen(
            f"Export {label}",
            f"Destination path ({ext} appended if no extension). Relative paths resolve from {pathlib.Path.cwd()}.",
            f"xenotest-report{ext}", f"xenotest-report{ext}",
            lambda v, ext=ext: self._do_export(v, ext)))

    def _do_export(self, value, ext):
        target = value.strip()
        if not target:
            return "Enter a destination path."
        if pathlib.Path(target).suffix.lower() not in (".html", ".htm", ".json", ".txt", ".md", ".log"):
            target += ext
        try:
            dest = export_report(self.xt.report, target, self.xt.calibration)
        except (OSError, ValueError) as exc:
            return str(exc)
        self.xt.flash = ("ok", f"Report exported: {dest}")
        return None


# ------------------------------------------------------------------ app
class XenoTest(App):
    CSS = """
    Screen { background: #14181A; color: #E8ECEA; }
    .banner { color: #56B4E9; padding: 0 1; height: auto; }
    .hints { color: #9AA7A0; padding: 0 1; height: 1; border-top: solid #3C484E; }
    .panel { background: #1C2226; border: round #3C484E; border-title-color: #9AA7A0;
             padding: 0 1; height: auto; }
    .grow { height: 1fr; }
    .detail { height: 11; }
    .col-left { width: 46; height: 1fr; }
    Horizontal { height: 1fr; }
    Vertical { height: auto; }
    .prompt-box { align: center middle; height: 1fr; }
    .prompt-box .panel { width: 72; }
    ListView, OptionList { background: #1C2226; height: auto; max-height: 1fr; }
    ListItem { background: #1C2226; padding: 0 1; }
    ListView:focus > ListItem.-highlight, OptionList:focus > .option-list--option-highlighted {
        background: #2E3A40; color: #56B4E9; }
    DataTable { background: #1C2226; height: 1fr; }
    DataTable > .datatable--cursor { background: #2E3A40; }
    RichLog { background: #1C2226; height: 1fr; }
    Input { background: #14181A; border: round #3C484E; }
    Input:focus { border: round #56B4E9; }
    LoadingIndicator { height: 3; color: #56B4E9; }
    """
    SCREENS = {"menu": MenuScreen, "setup": SetupScreen, "results": ResultsScreen,
               "logs": LogsScreen, "calibration": CalibrationScreen,
               "help": HelpScreen, "export": ExportScreen,
               "running": RunningScreen, "run_error": RunErrorScreen}
    BINDINGS = [Binding("ctrl+c", "quit", "Quit", show=False)]

    def __init__(self, initial_candidate=None):
        super().__init__()
        self.candidate = initial_candidate
        self.catalog = []
        self.load_error = None
        self.calibration = None
        self.calibration_error = None
        self.selected = set()
        self.axes = {"kernel": "", "dashboard": "", "mod": ""}
        self.faults = "none"
        self.seed = "42"
        self.report = None
        self.activity = []
        self.flash = None
        self.run_opts = None
        self.run_proc = None
        self.run_stopped = False
        self.run_error = None
        self._candidate_hash_cache = (None, None)

    def on_mount(self):
        try:
            payload = _sim_json(["profiles", "list", "--json"])
            self.catalog = payload["profiles"]
            self.selected = {p["board"] for p in self.catalog}
        except Exception as exc:  # noqa: BLE001 - shown in UI
            self.load_error = str(exc)
        self.load_calibration()
        self.push_screen("setup" if self.candidate else "menu")

    def load_calibration(self):
        try:
            self.calibration = _sim_json(
                ["calibrate", "--console-case", str(CALIBRATION_CASE), "--json"])
            self.calibration_error = None
        except Exception as exc:  # noqa: BLE001
            self.calibration = None
            self.calibration_error = str(exc)

    def candidate_hash(self):
        if not self.candidate:
            return None
        if self._candidate_hash_cache[0] == self.candidate:
            return self._candidate_hash_cache[1]
        try:
            h = hashlib.sha256()
            with open(self.candidate, "rb") as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
            digest = h.hexdigest()
        except OSError:
            digest = None
        self._candidate_hash_cache = (self.candidate, digest)
        return digest

    # -------------------------------------------------------------- running
    def validate_run(self):
        if not self.candidate or not str(self.candidate).strip():
            return "Choose a candidate plugin build (.xex) first (Candidate → Browse)."
        path = pathlib.Path(self.candidate).expanduser()
        if not path.is_absolute():
            path = pathlib.Path.cwd() / path
        if not path.exists():
            return f"Candidate file not found: {self.candidate}"
        if not path.is_file():
            return f"Candidate is not a regular file: {self.candidate}"
        boards = [p["board"] for p in self.catalog if p["board"] in self.selected]
        if not self.catalog:
            return "Profiles are not loaded yet (check that python + app/xboxsim.py work)."
        if not boards:
            return "Select at least one board profile."
        if not self.seed.strip().lstrip("-").isdigit():
            return f"Seed must be an integer (for example 42), got '{self.seed}'."
        return None

    def start_run(self):
        error = self.validate_run()
        if error:
            self.flash = ("err", error)
            self.switch_screen("setup")
            return
        boards = [p["board"] for p in self.catalog if p["board"] in self.selected]
        self.run_opts = {
            "candidate": str(pathlib.Path(self.candidate).expanduser().resolve()),
            "profiles": "all" if len(boards) == len(self.catalog) else boards,
            "kernel": self.axes["kernel"].strip() or None,
            "dashboard": self.axes["dashboard"].strip() or None,
            "mod": self.axes["mod"].strip() or None,
            "faults": self.faults,
            "seed": int(self.seed.strip()),
        }
        self.flash = None
        self.run_error = None
        self.run_stopped = False
        label = "all boards" if boards and len(boards) == len(self.catalog) else ", ".join(boards)
        self.activity = [f"› preparing simulation ({label}) …"]
        self.switch_screen("running")

    def stop_run(self):
        self.run_stopped = True
        if self.run_proc and self.run_proc.poll() is None:
            self.run_proc.kill()

    def finish_run_ok(self, report):
        self.report = report
        self.switch_screen("results")

    def finish_run_error(self, msg):
        self.run_error = msg
        self.switch_screen("run_error")

    def finish_run_stopped(self):
        self.flash = ("info", "Simulation stopped.")
        self.switch_screen("setup")


if __name__ == "__main__":
    XenoTest(sys.argv[1] if len(sys.argv) > 1 else None).run()
