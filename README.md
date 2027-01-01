<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/logo-light.png">
    <img src="assets/logo-light.png" alt="XenoTest" width="720">
  </picture>
</p>

XenoTest simulates Xbox 360 boards on your PC. I built it because I only have one Falcon console, but plugins need to work on Jasper, Trinity, Corona and the other boards too. Pick a plugin build, run it against the board profiles, and see where it passes, fails, or stays unknown before you release it.

The results are simulated. They are not proof from a real console. The one recorded Falcon case is kept in `calibration/` so the simulator has something real to compare against.

## Run it

You need Python 3.9 or newer. No extra packages are needed for the simulator.

Windows: double-click `xenotest.cmd`, or in a terminal run:

```bash
python xenotest.py
```

Linux or macOS:

```bash
python3 xenotest.py
```

One command opens the full UI. If it cannot start, it falls back to the plain command line.

```bash
python xenotest.py --plain --candidate build.xex --profiles all --json
python xenotest.py --plain --calibration
```

## Simulator only

```bash
python app/xboxsim.py profiles list
python app/xboxsim.py simulate --candidate build.xex --profiles all --json
```

## Reading the results

- `PASS` means the simulated checks passed for that board.
- `FAIL` means a simulated check failed.
- `UNKNOWN` means there is not enough evidence for that board yet. It does not mean the plugin works there.

## Folders

- `x360sim/` and `profiles/` - the simulator and board profiles
- `app/` - the terminal UI and helper tools (`xboxsim`, `probe`, `replay`, `reports`, `harness`, `record`, `set_candidate`)
- `t360/` - USB capture and phone-tethering parsers
- `calibration/` - the recorded Falcon console case and calibration kit
- `docs/` - short notes

## Docs

- [Simulator](docs/simulator.md)
- [Terminal UI](docs/terminal-ui.md)
- [Calibration](docs/calibration.md)

## License

PolyForm Noncommercial License 1.0.0. See [LICENSE](LICENSE).

## Help calibrate your board

Only Falcon is calibrated from a real console so far. The other boards are simulated, so some checks stay `UNKNOWN`.

If you have a Jasper, Trinity, Corona or another board, run the calibration kit in `calibration/kit/` and send the report back. Each real report helps calibrate that board.
