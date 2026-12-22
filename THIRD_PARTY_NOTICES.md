# Third-party notices and license audit

Audit date: 2026-12-22. This is a summary for the repository as it stands; it is
not legal advice and does not replace the authoritative upstream license texts.
The texts used for the 0.1.1 packages are collected under
[third_party_licenses/](third_party_licenses/).

The project's own software is licensed under GNU GPL v3.0 only and its
documentation under CC BY-SA 4.0; see [LICENSING.md](LICENSING.md). This file
lists third-party components and the checks made before publication.

## Repository policy

This repository does not vendor Python packages, instrument drivers, or a
Python/VISA runtime. Users install dependencies from `requirements.txt` /
`requirements-optional.txt`. No third-party Python source or driver code is
copied into the project source tree. The only third-party files committed are
the two fonts under `fonts/` and their license texts.

## Direct runtime dependencies

| Component | Requirement / verified version | Purpose | License |
| --- | --- | --- | --- |
| Python | 3.12+; 0.1.1 builds use Windows 3.12 and Linux 3.12 | runtime and Tkinter | Python Software Foundation License (PSF-2.0) |
| Tcl/Tk | as supplied by Python | GUI toolkit used by Tkinter | Tcl/Tk License (BSD-style) |
| NumPy | `numpy>=2.5.5`; 0.1.1 builds pinned 2.5.5 | numerical arrays and linear algebra | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 |
| pyserial | `pyserial>=3.5`; 0.1.1 builds pinned 3.5 | serial-port access | BSD-3-Clause |
| Pillow | `Pillow>=13.0.0`; 0.1.1 builds pinned 13.0.0 | image/icon/bitmap rendering | MIT-CMU (Pillow license; older releases also described as HPND/PIL License) |
| pyvisa (optional) | `pyvisa>=1.14` | VISA SCPI transport | MIT |

The direct Python packages use permissive licenses that are compatible with
GPL-3.0. Python and Tcl/Tk are system/runtime components supplied by the
user's Python installation, not vendored here.

### Binary-wheel notes

- **NumPy:** the 2.5.5 release license reports BSD-3-Clause AND 0BSD AND MIT
  AND Zlib AND CC0-1.0 for NumPy and its bundled components, including
  OpenBLAS, LAPACK, and parts of the GCC runtime under the GCC Runtime Library
  Exception (`GPL-3.0-or-later WITH GCC-exception-3.1`). The GCC exception is
  the mechanism that permits distribution with a GPLv3 application; retain
  NumPy's complete license notice when shipping wheels or executables.
- **Pillow:** binary wheels may include native libraries such as zlib,
  libjpeg-turbo, libtiff, libwebp, FreeType, Little CMS, and OpenJPEG, each
  under its own upstream license. They are not vendored in this source
  repository. If distributing a binary, retain the licenses shipped in the
  installed Pillow distribution/wheel and review its native components.
- **pyserial:** verified in the project vendor directory at version 3.5
  (BSD-3-Clause); the source repository itself does not commit that directory.
- **pyvisa:** optional and not installed for the local audit. The chosen VISA
  backend (for example NI-VISA or pyvisa-py) is not distributed by this
  project and may have separate or proprietary terms; users install it
  themselves.

## Build-only dependencies

The 0.1.1 portable packages are built by `tools/build_binary.py` with
**PyInstaller 6.22.3** (pinned in `requirements-build.txt`); its license and
bootloader exception are in `third_party_licenses/PyInstaller-COPYING.txt`.
The bootloader is embedded in the generated executable. `.github/workflows/`
builds and smoke-tests the release packages, and `SOURCE.txt` in each package
points to the corresponding source tag. Include the required notices and
provide the GPL Corresponding Source for any separately built binary; do not
assume this audit covers a binary built outside this repository's workflow.

## Bundled fonts

The following font files are committed under `fonts/` with their license texts:

- **Source Han Serif CN VF** — SIL Open Font License 1.1
  (`fonts/SourceHanSerif-OFL.txt`);
- **Cardo Regular/Bold/Italic** — SIL Open Font License 1.1
  (`fonts/Cardo-OFL.txt`).

The fonts remain under the OFL, not the project's GPL/CC licenses. Keep the
font files and OFL texts together when redistributing. The source repository
uses Source Han Serif for Chinese interfaces and Cardo for English/German.

## Project-specific assets

`app.ico`, its PNG rendering `app.png` used for the Linux window icon,
`ui/paper_tile.png`, and the WAV files under `assets/audio/` are original
project assets created by the copyright holder and are distributed under
GPL-3.0-only with the software.

## License compatibility summary

- The direct Python runtime dependencies use permissive, GPL-3.0-compatible
  licenses; the NumPy binary's GCC runtime component carries the GCC Runtime
  Library Exception.
- Python and Tcl/Tk are compatible runtime system components and are not
  vendored.
- The fonts are separate OFL files; they are not relicensed under GPL or CC.
- CC BY-SA 4.0 is one-way compatible with GPLv3; documentation and code remain
  separately licensed files (see [LICENSING.md](LICENSING.md)).
- Optional VISA backends and third-party binary-wheel components are not
  covered by this source repository's licenses; retain their notices and
  review their terms if distributing binaries.
- No third-party Python code is currently copied into the project; the
  project-specific assets above are confirmed original work of the copyright
  holder.

This summary is informational. For a public binary distribution, include the
GPL license, the project licensing overview, third-party notices and license
texts, font OFL texts, and the corresponding source availability required by
GPL-3.0.
