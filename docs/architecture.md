# Architecture and data flow

## Purpose

The application measures thermal transport with two low-frequency periodic
methods and also serves as a practical interface for a programmable power
source, generic Modbus temperature acquisition, visualization, and experiment
storage. It runs on Windows and Linux; its interface and reports are available
in Simplified Chinese, Traditional Chinese, English and German.

## Top-level layout

```text
thermal_gui.py             Tkinter application entry point and shared state
thermal_inversion.py       Mode A inversion routines
pt1000_logger.py           legacy PT1000 frame helpers retained for the legacy serial-source path and tests
core/
  acquisition.py           source abstraction and role-based acquisition
  temperature_devices.py   generic Modbus temperature profiles and role mapping
  i18n.py                  runtime language selection and display translation
  i18n_*.json              Simplified-source -> target-language catalogs
  calibration.py           calibration-chain records and comparisons
  conductance.py           Mode B equations/report pieces
  monitor.py               channel-health helpers
  ports.py                 serial-port discovery/scanning
  power/                   power profiles, controllers, transports, session
  power_calc.py            suggested-current calculation
  presets.py               built-in/custom material presets
  replay.py                re-reading raw data and recalculation
  reporting.py             text reports and export
  runtime.py               app/resource roots and platform folder opening
  storage.py               session directories and JSON/CSV persistence
  version.py               application name, version, repository and contact
  switch_test.py           Mode B fitting helpers
  audio.py                 legacy prompt-sound helper (Windows playback; not used by the current UI)
ui/
  pages.py                 tab container and vertical page scrolling
  source_tab.py            device/profile/role management page
  monitor_tab.py           live preparation readings
  sample_tab.py            Mode A measurement page
  switch_tab.py            Mode B measurement page
  power_tab.py             power configuration/connection/output page
  calibration_tab.py       calibration-chain page
  history_tab.py           experiment history
  theme.py                 light/dark palette, fonts, widget styles
  i18n_ui.py               runtime display translation for Tk/ttk widgets
  inkchart.py              canvas chart helpers
  report_view.py           report preview widget
  about_dialog.py          About/Legal notices and license-file access
  paper_tile.png           background texture
temperature_profiles/      optional/custom Modbus profiles; examples/ are templates
power_profiles/            optional/custom power profiles; examples/ are templates
fonts/                     bundled Chinese/Latin text fonts with OFL texts
assets/audio/              legacy prompt sounds
tests/                     offline tests, including catalog tests
tools/smoke_gui.py         headless GUI startup smoke test for CI
tools/build_binary.py      Windows/Linux one-file portable package builder
requirements-build.txt     PyInstaller build dependency
run_gui.bat / run_gui.sh   Windows / Linux launchers
app.ico / app.png          Windows / Linux window icons
LICENSE / LICENSE-CC-BY-SA-4.0 / LICENSING.md
THIRD_PARTY_NOTICES.md / third_party_licenses/
```

`core/tec.py` is intentionally not part of this repository. Legacy
vendor-specific TEC control is not exposed by the current interface.

## Application state

`thermal_gui.App` creates and shares:

- `App.power`: one `PowerSession` used by the Power page and read-only by both
  measurement pages for period/continuous-output state;
- `App.temperature`: a `TemperatureDeviceRegistry` that holds configured
  temperature devices, role bindings and loaded profiles;
- the selected acquisition source mode (`source_mode`) and simulated-data
  switch;
- the active experiment/session and runner state;
- theme and language preferences;
- the page switcher and tab objects.

The pages communicate through these shared objects rather than by one page
directly updating another page's controls. The top-level status badge and power
strips refresh from the session and the temperature registry.

## Acquisition

Acquisition is configured by `temperature_profiles/*.json` and
`temperature_devices.json`. A profile describes the serial settings, Modbus
read function, register layout, data types, scaling and fault values. The
registry supports multiple Modbus RTU devices and exposes at most the first
four channels of each physical device.

The built-in PT1000 four-channel profile is an optional preset. It is never
pre-selected when adding a device, and the program does not assume that the
physical channel order is CH1/CH2/CH3/CH4. Users assign each channel a global
role on the Devices page:

- heated end (`T_hot`);
- cold end (`T_cold`);
- ambient (`T_amb`, optional);
- custom (real-time monitoring only);
- unused.

Each role may be bound to only one channel globally. Measurements use this role
map; there is no automatic CH2/CH3 cold-channel selection and no fixed ambient
channel. The acquisition page can also select simulated temperature data
explicitly; simulation data goes under `simulations/` while measured data goes
under `experiments/`. The simulated source is never selected silently.

## Measurement and fitting

Mode A (`thermal_inversion.py`) and Mode B (`core/switch_test.py`/`core/conductance.py`)
are separate physical models. Their results are not interchangeable. Both
operate on periodic temperature records and report explicit warnings when
there are too few frequencies, unconverged or unidentifiable parameters, or
sensor/amplitude problems.

Measurement pages only read the scheduled period and continuous-output state
from the power session. They never start or stop the power source. Real-source
measurement is refused unless the required heated/cold roles are configured and
the power source is connected with continuous output enabled; the simulated
temperature source is exempt from the real-power requirement. Output is started,
stopped or switched on the Power page. To change period, stop output, change it
on the Power page and start continuous output again.

The optional ambient drift correction is off by default. When enabled for a
fit, the ambient-role data is detrended and used as an additional regression
term for analysis only; raw files, metadata, and displayed measurement points
are not rewritten. The full method notes are in [measurement.md](measurement.md).

## Power integration

Power is profile-driven through `core/power/`. Profiles describe:

- protocol: SCPI (raw TCP, serial, optional VISA) or Modbus RTU;
- mode: `current` (current source) or `switch` (relay/switch);
- commands/registers and capabilities;
- electrical limits and optional compliance support.

Built-in profiles are `sim` (analog current source) and `sim_switch`
(analog relay). Real profiles are read from `power_profiles/*.json`.

`PowerSession` owns:

- the controller and connection state;
- validation against the selected profile;
- waveform timestamps and the continuous/short-test output state;
- output/compliance health polling;
- link-loss retry once at start;
- logging for the Power page.

Current mode exposes amplitude, offset, compliance, waveform and period.
Switch mode exposes only on/off and period; the software toggles the output at
each half period, and period is always adjustable. Measurement pages never
operate output; the Power page owns connection, continuous output, short tests
and shutoff.

The controller interface and the profile format are described in
[power-interface.md](power-interface.md). The simulator/relay profiles are
selected explicitly and need no hardware.

## Localization

The source strings in code remain Chinese so that saved measurement metadata
and result records keep a stable schema. Display text is translated at runtime
through `core/i18n.py`:

- `i18n_zh-Hant.json`, `i18n_en.json` and `i18n_de.json` map Chinese source
  strings to Traditional Chinese, English and German;
- `ui/i18n_ui.py` wraps Tk/ttk widget text, tree values, canvas text, window
  titles, dialogs and file-dialog labels for display-time translation;
- reports are translated after report generation, including printf-style
  templates;
- language selection is stored in `ui_language.json`. Changing language is
  confirmed and restarts the application so module-level display constants are
  rebuilt.

Simplified/Traditional Chinese use Source Han Serif. English/German use Cardo
Bold for labels, buttons, tables, dialogs, reports, event logs and the JSON
profile editor. Cardo has no Chinese glyphs, so user-saved Chinese names fall
back to a system Chinese font in the English/German UI.

Windows registers the bundled fonts privately through GDI `FR_PRIVATE`. Linux
creates a private fontconfig file before Tk starts, includes the bundled
`fonts/` directory and system fonts, pins Source Han Serif CN VF's regular
weight to its demibold instance, and sets `FONTCONFIG_FILE` for this process;
a pre-existing `FONTCONFIG_FILE` is respected. Linux works with both the base
`Source Han Serif CN VF` family and the same `Source Han Serif CN VF SemiBold`
name fallback list; the Windows localized family is unchanged. `ui/theme.py`
chooses DejaVu Sans Mono for the Chinese JSON editor on Linux and Consolas on
Windows.

Raw CSV headers, metadata keys, profile ids and experiment folder names remain
in their original form for data compatibility; the visible UI and reports are
translated.

## Persistence

Each experiment is a directory containing:

- `meta.json` — mode, object/sample, acquisition settings, data source,
  power settings/backend label, timestamps;
- `raw_T*.csv` — original temperature time series, one file per period;
- `prompts_T*.csv` — half-period direction prompt log;
- `result.json` — latest derived result;
- `report.txt` — latest human-readable report;
- `recalc_report.txt` — optional recalculated report, never overwriting the
  original result/report.

The raw data is the source of truth. Recalculation rereads `raw` and `meta`
and produces a new derived report. Local user data next to the program (or
project root), not part of the repository:

- `temperature_devices.json` — configured devices and role mapping;
- `temperature_profiles/*.json` — local custom temperature profiles;
- `power_profiles/*.json` — local power profiles;
- `sample_presets.json` — custom material presets;
- `calibration_chain.json` — calibration records;
- `ui_theme.json` — theme preference;
- `ui_language.json` — language preference.

Templates under `temperature_profiles/examples/` and
`power_profiles/examples/` are tracked. Local top-level JSON files in those
directories are normally ignored by Git.

## Threading and UI behavior

- Acquisition, waveform toggling, and timers run outside the Tk main loop.
- The pages poll/refresh on Tk timers and report errors in the page status
  line or a dialog.
- The tabbed page container supports vertical scrolling on short screens;
  all controls remain reachable at the supported minimum window size
  (1320 × 680).
- The UI supports day/night themes. The choice is stored in `ui_theme.json`;
  launching with `--night` or `--theme dark` overrides the preference for that
  run.
- The UI supports four languages and uses language-specific fonts (Source Han
  Serif for Chinese, Cardo for English/German).

## Platform behavior

- Windows: process DPI awareness, private GDI font registration, `.ico` window
  icon, and folder opening through the Windows shell.
- Linux: Tk over X11 (Wayland desktops normally through XWayland), private
  fontconfig registration, PNG window icon, and folder opening through
  `xdg-open`. There is no Windows-style title-bar theming; the desktop
  environment controls the frame.
- Both: source-run and PyInstaller-style resource roots are resolved by
  `core/runtime.py`; experiment and preference files stay next to the
  application in a writable directory.
- Windows version 0.1.2 can be launched from the packaged `thermal-bench.exe`
  and Linux from `thermal-bench`; both show the version and an About/Legal
  dialog with the GPL notice and license-file access.
- CI runs the unit suite on Windows (Python 3.12/3.13) and on Ubuntu, plus a
  headless Tk startup smoke under Xvfb. The release workflow builds Windows
  and Linux portable packages and smoke-tests the Linux package.

## Intentional boundaries

- No software-side INTERLOCK detection or display is implemented. Hardware
  interlocks remain the instrument/fixture's responsibility.
- No vendor-specific power-source name, address, or limit is embedded in the
  core power layer.
- No semi-infinite harmonic method is used by the supported measurement modes.
- Temperature acquisition is generic at the profile level (Modbus RTU register
  layouts); unsupported protocols or hardware still need a new adapter/profile.
  The built-in PT1000 profile is optional, not mandatory.
