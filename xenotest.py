#!/usr/bin/env python3
"""Run XenoTest.

    python xenotest.py              open the UI
    python xenotest.py --plain ...  plain command line

Results are simulated, not proof from a real console.
"""
import argparse
import os
import pathlib
import re
import subprocess
import sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent / "app"))

ROOT = pathlib.Path(__file__).resolve().parent
CALIBRATION_CASE = ROOT / "calibration" / "console-case-20261230" / "case.json"
FALLBACK_FLAGS = ("--profiles", "--profile", "--kernel", "--dashboard", "--mod", "--faults",
                  "--seed", "--export", "--calibration", "--json", "--no-color",
                  "--candidate", "-c")

ASCII_BANNER = r"""
  __  __  ____  _   _  ____   ____  ____  ____  _____
  \ \/ / | __ )| \ | |/ ___| |  _ \|  __||  ___||_   _|
   \  /  |  _ \|  \| | |  _  | |_) | |__ | |__    | |
   /  \  | |_) | |\  | |_| | |  _ <|  __||  __|   | |
  /_/\_\ |____/|_| \_|\____| |_| \_\____||_|      |_|
"""


def _use_color(no_color=False):
    return (not no_color) and sys.stdout.isatty() and not os.environ.get("NO_COLOR")


def _clean(text):
    """Strip terminal control sequences from user-supplied names/values."""
    return "".join(c if c in "\n\t" or (ord(c) >= 32 and not 0x7f <= ord(c) <= 0x9f) else "?"
                   for c in text)


def _clean_line(text):
    """Like _clean, but for single-line output such as error messages."""
    return "".join(c if ord(c) >= 32 and not 0x7f <= ord(c) <= 0x9f else "?" for c in str(text))


def paint(text, code, enabled=True):
    return f"\x1b[{code}m{text}\x1b[0m" if enabled else text


def _loader_line(label, pct, tick, width=24):
    if pct is None:
        cells = ["."] * width
        start = tick % (width + 6) - 3
        for i in range(start, start + 6):
            if 0 <= i < width:
                cells[i] = "#"
        bar = "".join(cells)
        return f"  {label:<11} [{bar}]"
    filled = int(width * max(0.0, min(1.0, pct)))
    bar = "#" * filled + "." * (width - filled)
    return f"  {label:<11} [{bar}] {int(pct * 100):3d}%"


def _install_ui(libs):
    """Install the pinned UI library with a small progress display."""
    import queue
    import threading
    cmd = [sys.executable, "-m", "pip", "install", "--disable-pip-version-check",
           "--progress-bar", "raw", "--target", str(libs), "textual==8.2.8"]
    env = dict(os.environ, PIP_ROOT_USER_ACTION="ignore")
    out = sys.stderr
    out.write("XenoTest\nPlease wait...\n\n")
    out.flush()
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace", bufsize=1, env=env)
    lines = queue.Queue()

    def read_output():
        for line in proc.stdout:
            lines.put(line.rstrip("\r\n"))
        lines.put(None)

    threading.Thread(target=read_output, daemon=True).start()
    label, pct, tick = "Preparing", None, 0
    width, errors = 0, []
    try:
        while True:
            try:
                line = lines.get(timeout=0.1)
            except queue.Empty:
                line = ""
            else:
                if line is None:
                    break
                if line.startswith("Progress "):
                    m = re.match(r"Progress (\d+) of (\d+)", line)
                    if m:
                        cur, total = int(m.group(1)), int(m.group(2))
                        pct = cur / total if total > 0 else None
                elif line.startswith("Downloading ") and ".metadata" not in line:
                    label, pct = "Downloading", 0.0
                elif line.startswith("Collecting "):
                    label, pct = "Resolving", None
                elif line.startswith("Installing collected packages"):
                    label, pct = "Installing", None
                elif line.startswith("Successfully installed"):
                    label, pct = "Finishing", 1.0
                elif line:
                    errors.append(line)
            text = _loader_line(label, pct, tick)
            out.write("\r" + text.ljust(width))
            out.flush()
            width = max(width, len(text))
            tick += 1
        rc = proc.wait()
        if rc != 0:
            raise RuntimeError(errors[-1] if errors else f"pip exited {rc}")
    finally:
        if proc.poll() is None:
            proc.kill()
        out.write("\r" + " " * width + "\r")
        out.flush()


def colorize_report_text(text, enabled=True):
    """Colour PASS green, FAIL red, UNKNOWN yellow (and headings) in plain text output."""
    if not enabled:
        return text
    lines = []
    for line in text.splitlines():
        out = line
        out = re.sub(r"\bPASS\b", paint("PASS", "1;92"), out)
        out = re.sub(r"\bFAIL\b", paint("FAIL", "1;91"), out)
        out = re.sub(r"\bUNKNOWN\b", paint("UNKNOWN", "1;96"), out)
        if line.startswith("Xbox 360 plugin harness simulator"):
            out = paint(line, "1;96")
        elif line.startswith(("Candidate:", "Profile set:", "Quirk registry:", "Scenario set:",
                              "Faults:", "Axes:", "Profiles:")):
            out = paint(line, "2")
        elif line.startswith("Non-PASS details:"):
            out = paint(line, "1;95")
        lines.append(out)
    return "\n".join(lines) + "\n"



def build_fallback_parser():
    parser = argparse.ArgumentParser(
        prog="xenotest", add_help=False,
        description="XenoTest plain command line.")
    parser.add_argument("-h", "--help", action="store_true", help="show this help and exit")
    parser.add_argument("--plain", action="store_true", help="use the plain command line")
    parser.add_argument("candidate_pos", nargs="?", help="candidate plugin build (.xex)")
    parser.add_argument("--candidate", "-c", help="candidate plugin build (.xex)")
    parser.add_argument("--profiles", help="'all' or comma-separated board ids (default: all)")
    parser.add_argument("--profile", action="append", help="board id; repeatable")
    parser.add_argument("--kernel", help="kernel axis value (default: labelled default)")
    parser.add_argument("--dashboard", help="dashboard axis value (default: labelled default)")
    parser.add_argument("--mod", help="mod axis value (default: labelled default)")
    parser.add_argument("--faults", choices=("none", "all"), default="none",
                        help="inject every fault declared by scenarios (default: none)")
    parser.add_argument("--seed", type=int, default=42, help="deterministic seed (default: 42)")
    parser.add_argument("--export", metavar="FILE",
                        help="write report to FILE (.html, .json or .txt)")
    parser.add_argument("--calibration", action="store_true",
                        help="run the Falcon recorded-console-case calibration check")
    parser.add_argument("--json", action="store_true", help="print JSON instead of text")
    parser.add_argument("--no-color", action="store_true", help="disable ANSI colours")
    return parser


def help_text():
    return (
        "XenoTest — Xbox 360 board simulator (SIMULATED, not console proof)\n\n"
        "    python xenotest.py [candidate.xex]        open the UI\n"
        "    xenotest.cmd [candidate.xex]              Windows\n\n"
        "Plain command line:\n"
        "    python xenotest.py --plain --candidate build.xex --profiles all\n"
        "    python xenotest.py --plain --calibration\n"
        "    python xenotest.py --plain --candidate build.xex --export report.html\n\n"
        "Flags: --candidate/-c, --profiles all|a,b, --profile ID, --kernel, --dashboard, --mod,\n"
        "       --faults none|all, --seed N, --export FILE(.html/.json/.txt), --calibration,\n"
        "       --json, --no-color, --plain\n"
        "Exit codes: 0 pass / calibration MATCH, 1 fail, 2 unknown, 3 error.\n"
    )


def _resolve_profiles(args):
    names = None
    if args.profiles is not None:
        text = args.profiles.strip()
        if not text:
            raise ValueError("--profiles must be 'all' or a comma-separated list of board ids")
        names = None if text.lower() == "all" else [p.strip() for p in text.split(",") if p.strip()]
    if args.profile:
        if args.profiles is not None:
            raise ValueError("use either --profiles or --profile, not both")
        names = [p.strip() for p in args.profile if p and p.strip()] or None
    return names


def fallback_main(argv, project_root=ROOT):
    from x360sim import SimError
    from x360sim.calibration import calibrate, calibration_to_json, format_calibration
    from x360sim.engine import format_matrix, report_to_json, run_matrix
    from x360sim.report_export import export_report

    parser = build_fallback_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:  # argparse errors use its own exit code; keep 3 for usage errors
        return 3 if exc.code not in (0, None) else 0
    if args.help:
        print(help_text(), end="")
        return 0
    color = _use_color(args.no_color)
    root = pathlib.Path(project_root)
    case_path = root / "calibration" / "console-case-20261230" / "case.json"
    try:
        if args.calibration and not (args.candidate or args.candidate_pos):
            report = calibrate(root, case_path)
            if args.json:
                print(calibration_to_json(report))
            else:
                text = format_calibration(report)
                if color:
                    text = re.sub(r"Status:\s+(\w+)", lambda m: paint(
                        m.group(0), "1;92" if m.group(1) == "MATCH" else "1;91"), text)
                print(_clean(text), end="")
            return report["exit_code"]

        candidate = args.candidate or args.candidate_pos
        if args.candidate is not None and not args.candidate.strip():
            print("error: candidate file not found or not a regular file: (empty)", file=sys.stderr)
            return 3
        if not candidate:
            print(help_text(), end="")
            return 0
        names = _resolve_profiles(args)
        report = run_matrix(root, candidate, names, kernel=args.kernel, dashboard=args.dashboard,
                            mod=args.mod, faults=args.faults, seed=args.seed)
        text_report = format_matrix(report)
        if args.export:
            cal_text = None
            try:
                cal_text = format_calibration(calibrate(root, case_path))
            except SimError:
                cal_text = None
            dest = export_report(report, args.export, text_report=text_report,
                                 calibration_text=cal_text)
            print(f"Report exported: {pathlib.Path(dest).resolve()}", file=sys.stderr)
        if args.json:
            print(report_to_json(report))
        else:
            print(colorize_report_text(_clean(text_report), color), end="")
        if args.calibration:
            cal_report = calibrate(root, case_path)
            print()
            print(paint("Falcon calibration check", "1;96", color))
            print(_clean(format_calibration(cal_report)), end="")
        return report["exit_code"]
    except SimError as exc:
        print(f"error: {_clean_line(exc)}", file=sys.stderr)
        return 3
    except (ValueError, OSError) as exc:
        print(f"error: {_clean_line(exc)}", file=sys.stderr)
        return 3


def main(argv=None, project_root=ROOT):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    argv = list(sys.argv[1:] if argv is None else argv)
    root = pathlib.Path(project_root)
    if any(a in ("-h", "--help") for a in argv):
        print(help_text(), end="")
        return 0
    force_plain = ("--plain" in argv) or bool(os.environ.get("XENOTEST_PLAIN"))
    fallback_flag = any(a in FALLBACK_FLAGS or any(a.startswith(f + "=") for f in FALLBACK_FLAGS) for a in argv)
    if not force_plain and not fallback_flag and (len(argv) > 1 or (argv and argv[0].startswith("-"))):
        return fallback_main(argv, project_root=root)
    if force_plain or fallback_flag or not sys.stdout.isatty():
        return fallback_main(argv, project_root=root)
    try:
        libs = root / ".runtime" / "pylibs"
        sys.path.insert(0, str(libs)); sys.path.insert(0, str(root / "app"))
        from importlib import metadata
        try:
            have = metadata.version("textual")
        except metadata.PackageNotFoundError:
            have = None
        if have != "8.2.8":
            _install_ui(libs)
            import importlib; importlib.invalidate_caches()
        from ui import XenoTest
        XenoTest(argv[0] if argv else None).run(); return 0
    except Exception as exc:
        print(f"XenoTest: could not open the UI ({_clean_line(exc)}).", file=sys.stderr)
        return fallback_main(argv, project_root=root)

if __name__ == "__main__":
    sys.exit(main())
