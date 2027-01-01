# Simulator

Run a plugin build against the board profiles:

```bash
python app/xboxsim.py profiles list
python app/xboxsim.py simulate --candidate build.xex --profiles all
python app/xboxsim.py simulate --candidate build.xex --profile jasper --kernel 2.0.17559.0
```

Boards: Xenon, Zephyr, Falcon, Opus, Jasper, Trinity, Corona, Winchester.

Results are simulated. `PASS` means the simulated checks passed. `FAIL` means a check failed. `UNKNOWN` means there is not enough evidence for that board yet.

Only Falcon is calibrated from a real console. The other profiles come from documented board facts, so board-specific behaviour stays `UNKNOWN` until someone sends a calibration report.
