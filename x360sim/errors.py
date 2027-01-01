"""Clean errors for the Xbox 360 board simulator. Bad input is exit 3, never a crash or PASS."""


class SimError(Exception):
    exit_code = 3


class ProfileError(SimError):
    pass


class QuirkError(SimError):
    pass


class ScenarioError(SimError):
    pass


class CandidateError(SimError):
    pass


class CalibrationError(SimError):
    pass
