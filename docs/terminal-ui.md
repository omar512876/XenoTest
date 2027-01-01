# Terminal UI

```bash
python xenotest.py
```

One command opens the full UI: pick a plugin build, choose boards, run, read the results, export a report. On Windows you can double-click `xenotest.cmd` instead. If it cannot start, it falls back to the plain command line.

Plain command line:

```bash
python xenotest.py --plain --candidate build.xex --profiles all --json
python xenotest.py --plain --calibration
```

Everything shown is simulated, not console proof.
