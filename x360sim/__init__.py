"""Xbox 360 board simulator. Results are simulated, not console evidence."""
from .calibration import (CALIBRATION_SCHEMA, calibrate, calibration_binding_errors,
                          calibration_to_json, format_calibration)
from .engine import (CALIBRATION_HEADER, bind_candidate, binding_errors, build_axes,
                     exit_code_for, format_matrix, report_to_json, run_matrix)
from .environment import SimEnvironment, evaluate_scenario
from .errors import (CalibrationError, CandidateError, ProfileError, QuirkError,
                     ScenarioError, SimError)
from .profiles import load_profiles, profile_summary
from .quirks import load_quirks
from .scenarios import load_scenarios

__all__ = [
    "CALIBRATION_HEADER", "CALIBRATION_SCHEMA", "bind_candidate", "binding_errors",
    "build_axes", "calibrate", "calibration_binding_errors", "calibration_to_json",
    "format_calibration", "exit_code_for", "format_matrix", "report_to_json",
    "run_matrix", "SimEnvironment", "evaluate_scenario", "CalibrationError",
    "CandidateError", "ProfileError", "QuirkError", "ScenarioError", "SimError",
    "load_profiles", "profile_summary", "load_quirks", "load_scenarios",
]
