#!/usr/bin/env python3
"""Xbox 360 board simulator CLI. Results are simulated."""
import argparse
import json
import pathlib
import sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from x360sim import (SimError, calibrate, calibration_to_json,
                     format_calibration, format_matrix, load_profiles, load_quirks,
                     profile_summary, report_to_json, run_matrix)

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _safe_line(value):
    return "".join("?" if ord(c) < 32 or 0x7f <= ord(c) <= 0x9f else c for c in str(value))


class SimArgumentParser(argparse.ArgumentParser):
    """Use exit code 3 for usage errors."""

    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(3, f"{self.prog}: error: {message}\n")


def build_parser():
    parser = SimArgumentParser(
        prog="xboxsim.py",
        description="Xbox 360 board simulator. Simulated results, not real console proof.",
        epilog="Full UI: python xenotest.py. Docs are in docs/.")
    sub = parser.add_subparsers(dest="command", required=True)

    profiles = sub.add_parser("profiles", help="inspect profile data")
    profiles_sub = profiles.add_subparsers(dest="profiles_command", required=True)
    profiles_list = profiles_sub.add_parser("list", help="list loaded board profiles")
    profiles_list.add_argument("--json", action="store_true", help="emit JSON")

    simulate = sub.add_parser("simulate", help="run scenarios against selected profiles")
    simulate.add_argument("--candidate", required=True, help="plugin build file to bind by SHA-256")
    simulate.add_argument("--profiles", metavar="all|BOARD[,BOARD...]",
                          help="profiles to run; 'all' or a comma-separated list (default: all)")
    simulate.add_argument("--profile", action="append", metavar="BOARD",
                          help="single profile to run; repeatable; cannot be combined with --profiles")
    simulate.add_argument("--kernel", help="kernel axis value (default is labelled in the report)")
    simulate.add_argument("--dashboard", help="dashboard axis value (default is labelled in the report)")
    simulate.add_argument("--mod", help="mod axis value (default is labelled in the report)")
    simulate.add_argument("--faults", choices=("none", "all"), default="none",
                          help="inject every fault declared by each scenario (default: none)")
    simulate.add_argument("--seed", type=int, default=42, help="deterministic seed printed in the report (default: 42)")
    simulate.add_argument("--json", action="store_true", help="emit the JSON report instead of the text matrix")

    calibrate_parser = sub.add_parser(
        "calibrate", help="compare a Falcon console case (or text summary) with the simulated profile")
    calibrate_parser.add_argument("--console-case", required=True,
                                  help="recorded console case JSON (single case or cases bundle), "
                                       "or a text summary JSON (labelled reported-summary)")
    calibrate_parser.add_argument("--case-id", help="case id when the bundle has several Falcon cases")
    calibrate_parser.add_argument("--candidate",
                                  help="optional local plugin file; its SHA-256 must equal evidence.xex_hash")
    calibrate_parser.add_argument("--seed", type=int, default=42,
                                  help="deterministic seed printed in the report (default: 42)")
    calibrate_parser.add_argument("--json", action="store_true",
                                  help="emit the JSON calibration report instead of text")
    return parser


def selected_profile_names(profiles_value, profile_values):
    if profiles_value is not None and profile_values:
        raise SimError("use either --profiles or --profile, not both")
    if profiles_value is not None:
        text = profiles_value.strip()
        if not text:
            raise SimError("--profiles must be 'all' or a comma-separated list of board names")
        if text.lower() == "all":
            return None
        names = [part.strip() for part in text.split(",") if part.strip()]
        if not names:
            raise SimError("--profiles must be 'all' or a comma-separated list of board names")
        return names
    if profile_values:
        names = [part.strip() for part in profile_values if part and part.strip()]
        if not names:
            raise SimError("--profile must not be empty")
        return names
    return None


def profiles_list(root=ROOT, as_json=False):
    registry = load_quirks(root)
    profile_set = load_profiles(root, registry)
    entries = []
    for board in sorted(profile_set["profiles"]):
        summary = profile_summary(profile_set["profiles"][board])
        entries.append(summary)
    payload = {
        "simulated": True,
        "console_verified": False,
        "profile_set_version": profile_set["version"],
        "quirk_registry_version": registry["version"],
        "profiles": entries,
    }
    if as_json:
        print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))
        return 0

    def yn(value):
        if value is True:
            return "yes"
        if value is False:
            return "no"
        return "UNKNOWN"

    print("Xbox 360 board profiles (data only; no console hardware tested)")
    print(f"Profile set: {profile_set['version']}")
    print(f"Quirk registry: {registry['version']}")
    name_w = max([len("board")] + [len(e["board"]) for e in entries])
    form_w = max([len("form")] + [len(e["form_factor"]) for e in entries])
    header = (f"{'board':<{name_w}}  {'form':<{form_w}}  {'USB':>3}  {'Wi-Fi':>5}  "
              f"{'MU slots':>8}  {'quirks'}")
    print(header)
    print("-" * len(header))
    for e in entries:
        print(f"{e['board']:<{name_w}}  {e['form_factor']:<{form_w}}  "
              f"{str(e['usb_ports']):>3}  {yn(e['wifi_builtin']):>5}  "
              f"{str(e['memory_card_slots']):>8}  "
              f"{', '.join(e['quirks']) if e['quirks'] else '-'}")
    print("")
    print("Storage and sourced facts:")
    for e in entries:
        print(f"  {e['board']}: {e['internal_storage']}")
    print("")
    print("Calibration:")
    for e in entries:
        print(f"  {e['board']}: {e['calibration']}")
    return 0


def simulate(args, root=ROOT):
    names = selected_profile_names(args.profiles, args.profile)
    report = run_matrix(root, args.candidate, names, kernel=args.kernel,
                        dashboard=args.dashboard, mod=args.mod,
                        faults=args.faults, seed=args.seed)
    if args.json:
        print(report_to_json(report))
    else:
        print(format_matrix(report), end="")
    return report["exit_code"]


def calibrate_command(args, root=ROOT):
    report = calibrate(root, args.console_case, case_id=args.case_id,
                       candidate_path=args.candidate, seed=args.seed)
    if args.json:
        print(calibration_to_json(report))
    else:
        print(format_calibration(report), end="")
    return report["exit_code"]


def main(argv=None, root=ROOT):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "profiles":
            if args.profiles_command == "list":
                return profiles_list(root, as_json=args.json)
            raise SimError(f"unknown profiles command {args.profiles_command!r}")
        if args.command == "simulate":
            return simulate(args, root)
        if args.command == "calibrate":
            return calibrate_command(args, root)
        raise SimError(f"unknown command {args.command!r}")
    except SimError as e:
        print(f"error: {_safe_line(e)}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
