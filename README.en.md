# Thermal Bench · thermal measurement, calculation & power control

[中文说明](README.md) · [GitHub](https://github.com/RemiriaGuermantes/thermal-bench) · **v0.1.2 (2026-12-22)**

A Windows and Linux desktop application for two periodic thermal-transport
measurements: a multi-frequency rod method for thermal diffusivity/conductivity,
and a two-end dynamic conductance method. It combines generic Modbus temperature
acquisition, analysis, experiment records, reports, calibration records, and
configurable power control (current source or switch/relay) in one Tkinter
interface.

> **Current release: 0.1.2 (2026-12-22).**
> Software is licensed under GNU GPL v3.0 only; documentation under CC BY-SA
> 4.0. Windows/Linux packages are in
> [Releases](https://github.com/RemiriaGuermantes/thermal-bench/releases/tag/v0.1.2).
> Real power sources, relays and temperature modules still require on-device
> validation.

![Main window, dark theme (simulated data)](docs/images/sample-dark.png)

## Downloads

0.1.2 packages:

- **Windows x64 portable zip:** extract to a writable directory and run
  `thermal-bench.exe`; no Python installation is required.
- **Linux x64 portable tar.gz:** extract to a writable directory and run
  `./thermal-bench`; an X11 desktop is required (Wayland through XWayland); no
  Python installation is required.
- Both packages include [LICENSE](LICENSE), [LICENSING.md](LICENSING.md),
  [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md), the font OFL texts and
  third-party license texts, and expose the in-app About/Legal dialog.
- The 0.1.2 Windows executable is not Authenticode-signed, so Windows may show
  an unknown-publisher prompt. Verify the `.sha256` file attached to the
  release before running it.

Run from source or build locally as described below.

## Features

- **Generic temperature devices:** multiple Modbus RTU temperature modules can
  be configured at once. A PT1000 four-channel profile is bundled as an optional
  preset, but it is never forced; other register layouts are described by JSON
  profiles under `temperature_profiles/`. The Devices page can create, edit and
  reload profiles.
- **Channel roles:** each physical device recognizes its first four channels;
  each can be assigned to heated end, cold end, ambient, custom, or unused.
  Each role can be assigned to only one channel globally; custom channels are
  used only for live monitoring. Measurements use the role map and no longer
  assume CH1/CH2 or auto-select the cold channel. Ambient is optional.
- **Mode A (single sample):** multi-period rod method, reporting thermal
  diffusivity α and conductivity k = α·ρ·cp, phase/amplitude/combined results,
  H=0 versus H-fitted models, explicit unavailable results, and diagnostics.
  The model requires the cold sensor at the sample's actual insulated end;
  no additional conductive sample segment or heat sink may be behind it.
- **Mode B (two-end stack):** total thermal conductance G (W/K) and leak K,
  with K=0 and fitted-K models; unknown C_ref is kept symbolic. When τ > 0,
  the reference-block time constant and sensor-lag difference can swap; both
  equivalent solutions are reported with a warning instead of silently choosing.
- **Ambient correction:** the ambient-role curve is always recorded; detrending
  it for a fit is off by default and never modifies raw data.
- **Configurable power:** JSON profiles for SCPI (TCP, serial, optional VISA)
  and Modbus RTU; built-in simulated current source (±1 A, compliance
  0.1–30 V, default 20 V, square/sine) and simulated relay (switch only).
  Current-source mode exposes amplitude, offset, compliance and waveform;
  switch mode exposes only on/off and period. Period is always adjustable.
- **Power/measurement boundary:** measurement pages only read the power period
  and continuous-output state; they never start or stop the source. Connection,
  continuous output and shutoff are controlled on the Power page. Real-source
  measurements require a connected source with continuous output; simulated
  temperature data is exempt from that hardware requirement.
- **Experiments:** raw-first CSV storage, metadata/results, reports, history,
  recalculation, and a calibration-chain workspace.
- **Languages and fonts:** Simplified Chinese, Traditional Chinese, English and
  German. The language switches from the upper-right corner and takes effect
  after a restart. Chinese interfaces use Source Han Serif; English and German
  interfaces use Cardo Bold throughout.
- **UI:** day/night themes, language switching, and vertical page scrolling so
  controls remain reachable at the supported minimum window size.
- **Lightweight and offline:** pure Python, no web service; core behavior has
  offline tests.

## Quick start

Requirements: Python 3.12+ and Tk 8.6. Windows uses Windows 10/11; Linux
uses an X11 session (Wayland desktops can run through XWayland). Linux UI,
font loading, folder opening and a headless CI smoke path are included; specific
distributions, Tk versions, serial devices and display servers still need
validation on the target machine.

Windows:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe thermal_gui.py
```

Alternatively, double-click [run_gui.bat](run_gui.bat). It prefers `.venv`,
then `py -3`, then `python`.

Linux (Debian/Ubuntu):

```bash
sudo apt-get update
sudo apt-get install -y python3 python3-venv python3-tk xdg-utils
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
./run_gui.sh
```

The Linux launcher is [run_gui.sh](run_gui.sh); if it lacks the executable
bit, use `bash run_gui.sh`. Other
distributions need Python 3, venv, Tk and `xdg-utils` (for example Fedora's
`python3-tkinter`, Arch's `python` and `tk`). Linux serial devices are usually
`/dev/ttyUSB0` or `/dev/ttyACM0`; users normally need membership in the
`dialout` group (or a udev rule) and a fresh login. Run the GUI in a desktop
session; CI uses `xvfb-run` for the headless start smoke test. The Linux
release is a portable tar.gz, not a system installer; extract it and run it.
The source build and portable package both require a writable directory.

Optional VISA support is in [requirements-optional.txt](requirements-optional.txt):

```powershell
# Windows
.\.venv\Scripts\python.exe -m pip install -r requirements-optional.txt
```

```bash
# Linux
.venv/bin/python -m pip install -r requirements-optional.txt
```

Without hardware, enable simulated temperature data on the Devices page and use
the built-in simulated power source or simulated relay on the Power page. Real
temperature devices require a serial port, Modbus register layout and channel
roles to be configured first; the built-in PT1000 profile is only an optional
preset. Measured and simulated sessions are stored separately under
`experiments/` and `simulations/`. Run the program from a writable directory.

## Temperature devices and roles

Acquisition is configured by [core/temperature_devices.py](core/temperature_devices.py)
and [temperature_profiles/](temperature_profiles/). Each physical device
recognizes at most its first four channels; `channel_count` may be larger, and
channels beyond four are ignored.

- The Devices page scans serial ports and can also add a device by specifying
  port, profile and Modbus address.
- “New profile” opens an editable JSON template; saving validates and writes
  it under `temperature_profiles/` and loads it. A custom profile can be edited
  later; the built-in PT1000 profile cannot be modified.
- Global roles are heated end, cold end, ambient, custom and unused. Each role
  can be bound to one channel only. A measurement needs heated and cold roles;
  without an ambient role the ambient column stays empty.
- The program no longer auto-selects a cold channel from CH2/CH3 and no longer
  fixes CH4 as ambient. The built-in PT1000 profile supplies one common mapping
  that can be reassigned on the Devices page.

See [temperature_profiles/README.txt](temperature_profiles/README.txt) and
[temperature_profiles/examples/](temperature_profiles/examples/) for fields and
examples. The profile README is currently in Chinese; the JSON schema is
self-describing.

## Power interfaces

The subsystem lives in [core/power/](core/power/), profiles under
[power_profiles/](power_profiles/), and its page in [ui/power_tab.py](ui/power_tab.py).
The built-in simulated source and simulated relay are used for startup and
tests; real hardware is described by `power_profiles/*.json`.

| Interface/protocol | Support |
| --- | --- |
| SCPI | raw TCP, serial, optional VISA; command templates come from a profile |
| Modbus RTU | serial; 03/04 register reads, 01 coil reads, 05/06 writes |
| Mode | `current` current source; `switch` relay/switch (on/off and period only) |
| Waveform | software-timed 50% square for hardware; simulated source also supports sine |
| Tests | offline fakes, no instrument required |

Quick use:

1. copy a template from [power_profiles/examples/](power_profiles/examples/)
   into the top level of `power_profiles/`;
2. edit the identity, mode, connection, commands/registers and limits for the
   actual instrument or relay;
3. reload profiles and connect on the Power page.

Template addresses and commands are placeholders, not instrument profiles. See
[power_profiles/README.md](power_profiles/README.md) and
[docs/power-interface.md](docs/power-interface.md) for the schema and limits.

![Power page (simulated source)](docs/images/power-dark.png)

Important limits:

- generic SCPI/Modbus hardware adapters only support the software square wave;
  a relay/switch profile is toggled by software at each half period;
- compliance voltage is sent only if the profile defines a corresponding
  command/register; otherwise it is only a software validation bound;
- SCPI-over-TCP and Modbus RTU are generally unauthenticated and unencrypted;
- software limits do not replace the source's current/voltage protection,
  over-temperature protection, interlocks, or an emergency stop;
- the header shows connected/disconnected and output state; after connection
  the Power page shows the reported IDN. No instrument model is assumed and
  there is no model-based automatic selection.

## Languages and fonts

- The UI and reports support **简体中文 / 繁體中文 / English / Deutsch**.
  The language is switched from the upper-right corner; changing it restarts
  the application, and the preference is stored in `ui_language.json`.
- Traditional Chinese uses Taiwan-standard terminology (for example 裝置,
  檔案, 資料).
- Translation catalogs are `i18n_zh-Hant.json`, `i18n_en.json` and
  `i18n_de.json` under [core/](core/); display translation is implemented in
  [core/i18n.py](core/i18n.py) and [ui/i18n_ui.py](ui/i18n_ui.py). Generated
  reports are translated along with printf-style report templates.
- Simplified and Traditional Chinese interfaces use the bundled Source Han
  Serif; English and German interfaces use Cardo Bold throughout — labels,
  buttons, tables, dialogs, reports, event logs and the JSON profile editor.
  Chinese names saved by the user fall back to a system Chinese font in the
  English/German UI.
- Fonts do not need to be installed: Windows registers them privately through
  GDI `FR_PRIVATE`; Linux generates a private fontconfig config before Tk is
  created (normally under `~/.cache/thermal-bench/`, with a temp fallback) that
  adds `fonts/` for this process. An existing `FONTCONFIG_FILE` is left
  untouched. The Chinese JSON editor uses Consolas on Windows and DejaVu Sans
  Mono on Linux.
- The program name, page titles, report titles and power statuses no longer
  hard-code a specific instrument model.

## Documentation

- [Architecture and data flow](docs/architecture.md)
- [Measurement methods and role/ambient handling](docs/measurement.md)
- [Periodic thermal-wave data processing (Chinese technical note)](docs/dynamic-method.md)
- [Power interface and protocol limits](docs/power-interface.md)
- [Power profile reference](power_profiles/README.md)
- [Temperature profile reference](temperature_profiles/README.txt)
- [Contributing](CONTRIBUTING.md)
- [Security](SECURITY.md)
- [Third-party notices](THIRD_PARTY_NOTICES.md)

## Building portable packages

Install runtime and build dependencies, then run:

```powershell
# Windows (0.1.2 package versions are pinned in requirements-release.txt)
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-release.txt -r requirements-build.txt
.\.venv\Scripts\python.exe tools/build_binary.py
```

```bash
# Linux
.venv/bin/python -m pip install -r requirements.txt -r requirements-release.txt -r requirements-build.txt
.venv/bin/python tools/build_binary.py
```

Outputs go to `release/`: `thermal-bench-0.1.2-windows-x64.zip` on Windows and
`thermal-bench-0.1.2-linux-x64.tar.gz` on Linux, each with a `.sha256` file.
The archive contains the executable, project licenses, third-party license
texts, font licenses, documentation and profile templates, and never includes
local experiment data or custom profiles. Pushing a tag matching `v*` triggers
[.github/workflows/release.yml](.github/workflows/release.yml) to build the
artifacts and create a GitHub Release; manual `workflow_dispatch` builds and
uploads artifacts only.

## Tests

```powershell
# Windows
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

```bash
# Linux
.venv/bin/python -m unittest discover -s tests -v
# Headless GUI start smoke (needs X11; CI supplies xvfb-run)
# Local headless machine: sudo apt-get install -y xvfb
xvfb-run -a -s "-screen 0 1600x1200x24" .venv/bin/python tools/smoke_gui.py
```

The default suite needs no hardware. It covers generic power profiles,
SCPI/Modbus fake transports, switch mode, session timeout, reconnect,
output-loss/compliance detection, generic temperature profiles and role
mapping, reports, calibration, storage, font constants, platform folder-opening
helpers, Linux fontconfig generation, and the
Simplified/Traditional/English/German catalogs. License texts and the
third-party audit are in [LICENSING.md](LICENSING.md) and
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Real TCP/serial/VISA, real
power sources and real temperature modules still require validation on the
target machine.

## Data locations

When run from source, data is written under the project root; when packaged,
under the executable directory:

```text
experiments/                  measured sessions
simulations/                  simulated sessions
temperature_devices.json      devices, serial addresses and role mapping (ignored)
temperature_profiles/*.json   local custom temperature profiles (ignored)
temperature_profiles/examples/  tracked templates
power_profiles/*.json         local power profiles (ignored)
power_profiles/examples/      tracked templates
sample_presets.json           custom material presets (ignored)
calibration_chain.json        calibration-chain data (ignored)
ui_theme.json                 theme preference (ignored)
ui_language.json              language preference (ignored)
```

Each experiment directory contains `meta.json`, `raw_T*.csv`, `prompts_T*.csv`,
`result.json`, `report.txt` (and `recalc_report.txt` after recalculation).

## Terminology and model conventions

- Temperature roles are **heated end / cold end / ambient / custom / unused**,
  assigned by the global role map on the Devices page; they are no longer fixed
  as CH1/CH2/CH3/CH4.
- Mode A and Mode B use different physical models and are not interchangeable.
- Measurement pages do not start or stop power; output is controlled by the
  Power page's continuous-output or periodic-switch controls. Real-source
  measurement requires continuous output.
- No semi-infinite harmonic method is used; only the two periodic methods are
  documented.
- The software does not query or display hardware INTERLOCK state; independent
  hardware interlocks must still be wired.
- `C_ref` is the Mode B reference heat capacity; absolute G/K are unavailable
  while it is unknown.

## License

- Software source, tests, example configurations, and application assets:
  **GNU GPL v3.0 only** (`GPL-3.0-only`); see [LICENSE](LICENSE).
- Technical documentation and documentation images: **CC BY-SA 4.0**
  (`CC-BY-SA-4.0`); see [LICENSE-CC-BY-SA-4.0](LICENSE-CC-BY-SA-4.0).
- Fonts: SIL OFL 1.1. Third-party Python packages: their own licenses. See
  [LICENSING.md](LICENSING.md),
  [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and the license texts in
  [third_party_licenses/](third_party_licenses/).
- Copyright © 2026 RemiriaGuermantes. Maintainer:
  [RemiriaGuermantes](https://github.com/RemiriaGuermantes), contact
  [DeGuermantesCSQ@outlook.com](mailto:DeGuermantesCSQ@outlook.com).

Both the 0.1.2 source tree and portable packages include the in-app About/Legal
dialog. Real instrument and hardware paths still need on-device validation.

## Safety

This is laboratory acquisition and analysis software, not a certified safety
controller. Confirm the physical state of the power source and thermal load
independently; use current/voltage limits, over-temperature protection, and an
emergency stop. See [SECURITY.md](SECURITY.md).

## Contributing

Contributions to measurement, UI, documentation, tests, and generic power or
temperature adapters are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) first,
and never include credentials, private addresses or lab data in issues,
commits or configuration files.

## Fonts and dependencies

The repository bundles Source Han Serif CN VF and Cardo under the SIL Open Font
License (texts in [fonts/](fonts/)). See [requirements.txt](requirements.txt)
and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
