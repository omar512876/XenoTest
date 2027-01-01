# XenoTest calibration kit

The importer only reads and checks report files on your PC; nothing is uploaded.

STOP / E71 warning: unplug your phone before switching dashboard. Leaving it plugged in can cause E71 / red-ring and require a reboot.

The kit does not load or unload plugins, patch the kernel, or tell you to exit the dashboard. Dashboard exits are only what you report. Results do not carry over between boards, kernels, or builds; missing evidence stays UNKNOWN.

Privacy: do not include console keys, serial numbers, IPs, passwords, usernames, or file paths. The importer redacts them, but review your logs before sharing.

On your PC, `importer.py` checks the report format, redacts private values, and returns UNKNOWN, PASS, or FAIL only when the supplied logs match hashes from a trusted source (`trusted_hashes`).
