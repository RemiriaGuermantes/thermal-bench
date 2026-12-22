# Contributing

Thanks for helping improve the thermal bench. The project is a Windows and Linux
Python/Tk application. Contributions to the measurement code, UI,
documentation, tests, generic power adapters, and generic temperature-device
adapters are welcome. Maintainer contact:
[DeGuermantesCSQ@outlook.com](mailto:DeGuermantesCSQ@outlook.com).

## Before you start

- Open an issue for a substantial change so the design can be discussed first.
- Do not include credentials, private IP addresses, personal paths, or lab data
  in issues, commits, screenshots, or power profiles.
- For a suspected vulnerability, follow [SECURITY.md](SECURITY.md) instead of
  opening a public issue.

## Development setup

```powershell
# Windows
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe thermal_gui.py
```

```bash
# Linux (Debian/Ubuntu; install python3-venv, python3-tk and xdg-utils first)
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m unittest discover -s tests -v
xvfb-run -a -s "-screen 0 1600x1200x24" .venv/bin/python tools/smoke_gui.py
./run_gui.sh
```

`xvfb-run` is only for the headless smoke test; use a real X11/XWayland desktop
for interactive testing. The VISA SCPI transport is optional. Install
`requirements-optional.txt` and a VISA backend only if you need it.

## Tests

- Run the full suite with `python -m unittest discover -s tests -v`.
- Add tests for new power-profile fields, protocol handling, validation, and
  session behavior. Hardware-independent power tests belong in
  `tests/test_power.py`.
- Add tests for generic temperature profiles, role mapping, and device handling
  in `tests/test_core.py`. Display-text or catalog changes belong in
  `tests/test_i18n.py`.
- Do not require a real instrument for the default test suite. Use a fake
  transport/client and state the assumptions in the test.
- If you test real hardware, say so in the pull request. Never assume a
  successful simulator run proves a particular instrument is safe.

## Power adapters and profiles

- Keep the generic layer free of vendor-specific sequences. Vendor command
  maps belong in user-editable profiles, not in the core controller.
- The hardware adapters currently generate the square wave or relay toggling
  in software. Do not advertise sine-wave support unless a real implementation
  and tests exist.
- Do not copy proprietary manuals, firmware listings, or vendor driver code
  into the repository.
- Temperature-device profiles describe Modbus RTU register layouts. Keep
  vendor-specific register maps in user-editable JSON profiles, not in the core
  acquisition code; the built-in PT1000 profile and examples are templates.
- Validate new register maps and SCPI commands against the instrument's
  documentation. Prefer conservative current/compliance limits and fail safe
  when communication is lost.

## Code style

- Keep changes focused and preserve existing behavior unless the pull request
  explains why it should change.
- Follow the surrounding style (PEP 8-oriented, Chinese source strings for UI
  and report display, concise comments that explain constraints rather than
  restating code).
- Preserve the convention that raw data is written before derived results.
- Keep the user-facing terminology: **加热端 / 冷端 / 环境 / 自定义** roles,
  assigned by the global device role map. The built-in PT1000 profile is an
  optional mapping, not a fixed CH1/CH2/CH3/CH4 requirement.
- Add new display strings to the Simplified Chinese source and update the
  Traditional Chinese, English and German catalogs. English/German use Cardo
  Bold; Chinese interfaces use Source Han Serif.

## Pull requests

Use the pull request template. Include:

- the problem and the proposed behavior;
- tests and commands run;
- screenshots for UI changes at a normal size and at the minimum supported
  window size (currently 1320 × 680), including affected languages/fonts if
  display text changed;
- any hardware safety impact of output-enable, current-limit, or shutdown
  behavior.

## Licensing

Software contributions are accepted under GNU GPL v3.0 only
(`GPL-3.0-only`), and documentation contributions under CC BY-SA 4.0
(`CC-BY-SA-4.0`). By contributing, you confirm that you have the right to
license your contribution on those terms. See
[LICENSING.md](LICENSING.md) for the detailed scope. Third-party components
remain under their own licenses.
