# XenoTest calibration kit

Thank you for helping. XenoTest simulates Xbox 360 boards on a PC, and a
board stays UNKNOWN until a real console report calibrates it. Only Falcon
is calibrated so far.

## Status

There is no console file to run yet. This kit is only the report format
(`template.json`, `schema.json`) and the importer that checks a report.
Do not copy anything to your console for this yet, and never try to
reproduce a crash or a red ring to test.

## What a report contains

- Board type, kernel version, softmod type, dashboard name
- The test plugin's hash (a fingerprint, not the file itself)
- Hashes of the run logs, and dashboard exits you recorded

## What it never collects

- No console keys, serial numbers, passwords, IPs or usernames
- No personal files

The importer redacts them if found. A report alone cannot become PASS:
supply the actual logs, and pass their hashes from a trusted source
(`trusted_hashes`) so the report's own hashes are not trusted.

## Limit

Until a real report calibrates a board, it stays UNKNOWN in XenoTest.
One report covers that board type, not every console of that type.
