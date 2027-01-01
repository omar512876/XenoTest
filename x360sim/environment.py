"""Simulated plugin-boundary environment driven by profile data + applied quirks."""
from .errors import ScenarioError
from .profiles import TRUSTED_CONFIDENCE

FAULT_CATALOGUE = (
    "device_absent",
    "device_removed_mid_run",
    "slow_enumeration",
    "no_dhcp_offer",
    "storage_full",
    "storage_read_only",
    "dashboard_exit_during_activity",
    "repeated_load_unload",
)
CHECK_TYPES = (
    "require_builtin_wifi", "min_usb_ports", "require_wired_ethernet",
    "require_wifi_interface", "check_internal_wifi_disabled_by_usb",
    "min_memory_card_slots", "min_onboard_user_storage_mb",
    "require_dashboard_exits", "usb_device_present",
    "usb_device_remains_present", "enumeration_within_ms", "dhcp_lease_acquired",
    "storage_accepts_writes", "min_storage_free_mb",
    "dashboard_exit_during_activity_clean", "repeated_load_unload_stable",
)
WIFI_USB_QUIRK_HANDLER = "usb_wifi_disables_internal"

NOMINAL_ENUMERATION_MS = 150
SLOW_ENUMERATION_MS = 2000
NOMINAL_STORAGE_FREE_MB = 1024
NOMINAL_WARNING = "simulated nominal baseline for fault injection; not a measured console value"


class SimEnvironment:
    """A deterministic model of the boundaries a plugin touches for one profile + scenario."""

    def __init__(self, profile, registry, provision=None, active_faults=(), seed=0):
        self.profile = profile
        self.registry = registry
        self.seed = seed
        self.active_faults = set(active_faults or ())
        provision = provision or {}
        self.quirk_records = []
        self.applied_quirks = []
        self.skipped_quirks = []
        self.quirk_warnings = []
        self.internal_wifi_disabled_by_usb = False

        self.usb_ports = self._trusted_fact("usb_ports")
        self.memory_card_slots = self._trusted_fact("memory_card_slots")
        self.wifi_builtin = self._trusted_fact("wifi_builtin")
        self.ethernet = self._trusted_fact("ethernet")
        self.internal_storage = self._trusted_fact("internal_storage")

        self.onboard_user_storage_mb = None
        self.dashboard_exit_reliable = self._trusted_fact("dashboard_exit_clean")

        self.usb_wifi_adapter = bool(provision.get("usb_wifi_adapter", False))
        if "device_absent" in self.active_faults:
            self.usb_wifi_adapter = False

        from .quirks import apply_quirks
        apply_quirks(self, profile, registry)

        if "device_absent" in self.active_faults:
            self.usb_device_present = False
        elif self.usb_ports is None:
            self.usb_device_present = None
        else:
            self.usb_device_present = self.usb_ports >= 1

        if "device_absent" in self.active_faults or "device_removed_mid_run" in self.active_faults:
            self.usb_device_remains_present = False
        elif self.usb_ports is None:
            self.usb_device_remains_present = None
        else:
            self.usb_device_remains_present = self.usb_ports >= 1

        self.usb_enumeration_ms = (
            SLOW_ENUMERATION_MS if "slow_enumeration" in self.active_faults else NOMINAL_ENUMERATION_MS)
        self.dhcp_offer_available = "no_dhcp_offer" not in self.active_faults
        self.storage_read_only = "storage_read_only" in self.active_faults
        self.storage_free_mb = (
            0 if "storage_full" in self.active_faults else NOMINAL_STORAGE_FREE_MB)

        self.wifi_interfaces = []
        if self.wifi_builtin is True and not self.internal_wifi_disabled_by_usb:
            self.wifi_interfaces.append("wlan_internal")
        if self.usb_wifi_adapter:
            self.wifi_interfaces.append("wlan_usb")

    def _trusted_fact(self, name):
        fact = self.profile.get("facts", {}).get(name)
        if not isinstance(fact, dict):
            return None
        if fact.get("confidence") not in TRUSTED_CONFIDENCE:
            return None
        value = fact.get("value")
        if value is None:
            return None
        return value

    def _result(self, status, reasons, handlers=(), warnings=()):
        quirks = []
        if status != "PASS":
            for qid in self.applied_quirks:
                entry = self.registry["by_id"].get(qid, {})
                if entry.get("handler") in handlers and qid not in quirks:
                    quirks.append(qid)
        return {"status": status, "reasons": list(reasons), "quirks": quirks,
                "warnings": list(warnings)}

    def _skipped_for(self, handler):
        return [q for q in self.skipped_quirks if q["handler"] == handler]

    def evaluate_check(self, check):
        kind = check["type"]
        value = check.get("value")
        if kind == "min_memory_card_slots":
            actual = self.memory_card_slots
            if actual is None:
                return self._result("UNKNOWN", ["fact memory_card_slots is unknown or low-confidence"])
            if actual < value:
                return self._result("FAIL", [f"memory_card_slots={actual} is below required {value}"])
            return self._result("PASS", [])
        if kind == "require_builtin_wifi":
            actual = self.wifi_builtin
            if actual is None:
                return self._result("UNKNOWN", ["fact wifi_builtin is unknown or low-confidence"])
            if bool(value) and actual is not True:
                return self._result("FAIL", ["built-in Wi-Fi absent (wifi_builtin=false)"])
            if not value and actual is not False:
                return self._result("FAIL", ["built-in Wi-Fi present when scenario requires none"])
            return self._result("PASS", [])
        if kind == "min_usb_ports":
            actual = self.usb_ports
            if actual is None:
                return self._result("UNKNOWN", ["fact usb_ports is unknown or low-confidence"])
            if actual < value:
                return self._result("FAIL", [f"usb_ports={actual} is below required {value}"])
            return self._result("PASS", [])
        if kind == "require_wired_ethernet":
            actual = self.ethernet
            if actual is None:
                return self._result("UNKNOWN", ["fact ethernet is unknown or low-confidence"])
            if actual is not True:
                return self._result("FAIL", ["wired Ethernet absent (ethernet=false)"])
            return self._result("PASS", [])
        if kind == "require_wifi_interface":
            if not self.wifi_interfaces:
                if self.wifi_builtin is None and not self.usb_wifi_adapter:
                    return self._result("UNKNOWN", ["fact wifi_builtin is unknown and no adapter provisioned"])
                return self._result("FAIL", ["no Wi-Fi interface present"])
            return self._result("PASS", [])
        if kind == "check_internal_wifi_disabled_by_usb":
            if self.wifi_builtin is None:
                return self._result("UNKNOWN", ["fact wifi_builtin is unknown or low-confidence"])
            if self.wifi_builtin is not True:
                return self._result("UNKNOWN", ["not applicable: profile has no built-in Wi-Fi"])
            if not self.usb_wifi_adapter:
                return self._result("UNKNOWN", ["not applicable: no USB Wi-Fi adapter provisioned"])
            if self.internal_wifi_disabled_by_usb:
                return self._result("PASS", [])
            skipped = self._skipped_for(WIFI_USB_QUIRK_HANDLER)
            if skipped:
                ids = ", ".join(f"{q['id']} ({q['confidence']})" for q in skipped)
                return self._result(
                    "UNKNOWN",
                    [f"low-confidence quirk {ids} was not applied; internal Wi-Fi behaviour is UNKNOWN"],
                    handlers=(WIFI_USB_QUIRK_HANDLER,),
                    warnings=[f"quirk {q['id']} has confidence {q['confidence']}; only verified/documented quirks take effect" for q in skipped],
                )
            return self._result(
                "FAIL",
                ["internal Wi-Fi interface remains alongside the USB Wi-Fi adapter"],
                handlers=(WIFI_USB_QUIRK_HANDLER,))
        if kind == "min_onboard_user_storage_mb":
            return self._result("UNKNOWN", [
                "plugin-visible onboard user storage is not documented for this profile "
                "(hardware NAND/eMMC size does not establish how the kernel exposes it)"])
        if kind == "require_dashboard_exits":
            if self.dashboard_exit_reliable is None:
                return self._result("UNKNOWN", [
                    "board-specific dashboard-exit/plugin-unload behaviour is not documented "
                    "and no console-verified calibration fact exists for this profile"])
            if self.dashboard_exit_reliable is not True:
                return self._result("FAIL", [
                    "profile fact dashboard_exit_clean=false: recorded console evidence says "
                    "clean dashboard exits are not reliable on this board"])
            fact = self.profile.get("facts", {}).get("dashboard_exit_clean", {})
            return self._result(
                "PASS",
                [f"profile fact dashboard_exit_clean=true (3 recorded clean dashboard exits); "
                 f"source: {fact.get('source')}"],
                warnings=["single-console calibration data point: "
                          f"{fact.get('scope') or fact.get('source')}; physical controller input "
                          "was not observable in the remote console session"])
        if kind == "usb_device_present":
            if "device_absent" in self.active_faults:
                return self._result("FAIL", ["injected fault device_absent: USB device absent"])
            if self.usb_ports is None:
                return self._result("UNKNOWN", ["fact usb_ports is unknown or low-confidence"])
            if not self.usb_device_present:
                return self._result("FAIL", ["no USB host port available"])
            return self._result("PASS", [], warnings=[NOMINAL_WARNING])
        if kind == "usb_device_remains_present":
            if "device_absent" in self.active_faults:
                return self._result("FAIL", ["injected fault device_absent: USB device absent"])
            if "device_removed_mid_run" in self.active_faults:
                return self._result("FAIL", ["injected fault device_removed_mid_run: USB device removed mid-run"])
            if self.usb_ports is None:
                return self._result("UNKNOWN", ["fact usb_ports is unknown or low-confidence"])
            if not self.usb_device_remains_present:
                return self._result("FAIL", ["no USB host port available"])
            return self._result("PASS", [], warnings=[NOMINAL_WARNING])
        if kind == "enumeration_within_ms":
            if "slow_enumeration" in self.active_faults:
                return self._result("FAIL", [
                    f"injected fault slow_enumeration: enumeration took {self.usb_enumeration_ms} ms, "
                    f"budget {value} ms"])
            return self._result("UNKNOWN", [
                "USB enumeration timing is not documented for this profile; the nominal simulator "
                "baseline is not console evidence"])
        if kind == "dhcp_lease_acquired":
            if "no_dhcp_offer" in self.active_faults:
                return self._result("FAIL", ["injected fault no_dhcp_offer: no DHCP offer received on Ethernet"])
            if self.ethernet is None:
                return self._result("UNKNOWN", ["fact ethernet is unknown or low-confidence"])
            if self.ethernet is not True:
                return self._result("FAIL", ["no wired Ethernet"])
            if not self.dhcp_offer_available:
                return self._result("FAIL", ["no DHCP offer received on Ethernet"])
            return self._result("PASS", [], warnings=[NOMINAL_WARNING])
        if kind == "storage_accepts_writes":
            if "storage_read_only" in self.active_faults:
                return self._result("FAIL", ["injected fault storage_read_only: storage device is read-only"])
            if "storage_full" in self.active_faults:
                return self._result("FAIL", ["injected fault storage_full: storage device has no free space"])
            if self.internal_storage is None:
                return self._result("UNKNOWN", ["fact internal_storage is unknown or low-confidence"])
            return self._result("PASS", [], warnings=[NOMINAL_WARNING])
        if kind == "min_storage_free_mb":
            if "storage_full" in self.active_faults:
                return self._result("FAIL", [
                    f"injected fault storage_full: free space {self.storage_free_mb} MB is below "
                    f"required {value} MB"])
            if self.internal_storage is None:
                return self._result("UNKNOWN", ["fact internal_storage is unknown or low-confidence"])
            if self.storage_free_mb < value:
                return self._result("FAIL", [
                    f"storage free space {self.storage_free_mb} MB is below required {value} MB"])
            return self._result("PASS", [], warnings=[NOMINAL_WARNING])
        if kind == "dashboard_exit_during_activity_clean":
            if "dashboard_exit_during_activity" in self.active_faults:
                return self._result("FAIL", [
                    "injected fault dashboard_exit_during_activity: plugin failed when the dashboard "
                    "exited while the plugin was busy"])
            return self._result("UNKNOWN", [
                "dashboard exit during plugin activity is not documented; safe lifecycle handling is not assumed"])
        if kind == "repeated_load_unload_stable":
            if "repeated_load_unload" in self.active_faults:
                return self._result("FAIL", [
                    "injected fault repeated_load_unload: simulated failure during repeated plugin load/unload"])
            return self._result("UNKNOWN", [
                "repeated plugin load/unload stability is not documented; stable behaviour is not assumed"])
        raise ScenarioError(f"unknown check type {kind!r}")


def _unique(items):
    out = []
    for item in items:
        if item not in out:
            out.append(item)
    return out


def evaluate_scenario(env, scenario):
    """Evaluate one base or legacy scenario against one environment."""
    if scenario.get("kind") == "legacy":
        return _evaluate_legacy(env, scenario)
    results = [env.evaluate_check(c) for c in scenario["checks"]]
    statuses = [r["status"] for r in results]
    status = "FAIL" if "FAIL" in statuses else "UNKNOWN" if "UNKNOWN" in statuses else "PASS"
    reasons = []
    for r in results:
        reasons.extend(r["reasons"])
    quirks = _unique(q for r in results if r["status"] != "PASS" for q in r["quirks"])
    warnings = _unique(list(env.quirk_warnings) +
                       [w for r in results for w in r.get("warnings", [])])
    return {"status": status, "reasons": reasons, "quirks": quirks, "warnings": warnings}


def _evaluate_legacy(env, scenario):
    """Adapter for shipped cases.json fixtures: phone-tethering evidence, not board scenarios."""
    case = scenario["legacy"]
    rules = [
        ("expected INVALID in v5; invalid evidence combination has no simulated plugin-boundary behaviour",
         case.get("expected") == "INVALID"),
        ("install=missing_usbdsecpatch: v5 forwarding prerequisite is missing (not board-specific)",
         case.get("install") == "missing_usbdsecpatch"),
        ("legacy dashboard-exit event is not modelled from documented board facts",
         bool(case.get("event"))),
        ("phone-side enumeration state is outside board-profile facts",
         case.get("phone_enumeration") in ("stuck_starting", "no_panel", "after_boot")),
        ("declared throughput is below the v5 assumption; no throughput model exists",
         isinstance(case.get("throughput_kbps"), (int, float)) and case["throughput_kbps"] < 1000),
    ]
    warnings = _unique(env.quirk_warnings)
    for reason, matches in rules:
        if matches:
            status = "FAIL" if case.get("install") == "missing_usbdsecpatch" else "UNKNOWN"
            return {"status": status, "reasons": [reason], "quirks": [], "warnings": warnings}
    return {"status": "UNKNOWN", "reasons": [
        "legacy phone-tethering evidence fixture; board-profile facts do not establish "
        "the phone, install or dashboard-exit state"], "quirks": [], "warnings": warnings}
