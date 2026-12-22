# Licensing and copyright

Copyright (C) 2026 RemiriaGuermantes.
Contact: DeGuermantesCSQ@outlook.com.

This repository uses two project licenses: GNU GPL v3.0 for the software and
CC BY-SA 4.0 for the documentation. Third-party components keep their own
licenses; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Software: GNU GPL v3.0 only

The software in this repository is free software: you can redistribute it
and/or modify it under the terms of the GNU General Public License as published
by the Free Software Foundation, **version 3 of the License only** (SPDX:
`GPL-3.0-only`). See [LICENSE](LICENSE) for the complete license text.

This applies to, among others:

- Python source files, tests, tools, and package code (`*.py`);
- configuration and automation files such as `requirements*.txt`,
  `run_gui.bat`, `.github/workflows/`, `.github/dependabot.yml`,
  `.editorconfig`, `.gitattributes`, `.gitignore`;
- the software's translation catalogs (`core/i18n_*.json`);
- example hardware profiles under `power_profiles/examples/` and
  `temperature_profiles/examples/`;
- software assets distributed with the application: `app.ico`, `app.png`,
  `ui/paper_tile.png`, and `assets/audio/`.

The software is distributed in the hope that it will be useful, but **without
any warranty**; see sections 15 and 16 of the GPL. If you modify and convey a
modified version, mark the changes, retain the notices, and provide the
corresponding source under the GPL.

## Documentation: CC BY-SA 4.0

The technical documentation in this repository is licensed under the Creative
Commons Attribution-ShareAlike 4.0 International License (SPDX:
`CC-BY-SA-4.0`). See [LICENSE-CC-BY-SA-4.0](LICENSE-CC-BY-SA-4.0) for the full
legal text.

This applies to, among others:

- `README.md`, `README.en.md`, `CONTRIBUTING.md`, `SECURITY.md`,
  `CODE_OF_CONDUCT.md`;
- the Markdown documentation and images under `docs/`;
- `power_profiles/README.md`, `temperature_profiles/README.txt`, and
  `fonts/README.txt`;
- the GitHub issue and pull-request templates under `.github/ISSUE_TEMPLATE/`
  and `.github/PULL_REQUEST_TEMPLATE.md`.

Attribution: **Copyright (C) 2026 RemiriaGuermantes**, with a link to the
license and an indication of changes. Adapted documentation must be shared
under the same license.

Code fragments embedded in documentation are offered under CC BY-SA 4.0 as part
of the surrounding documentation unless a fragment says otherwise. Code in
source files, including comments and docstrings, is part of the software and is
licensed under GPL-3.0-only.

CC BY-SA 4.0 is one-way compatible with GPLv3; the software and documentation
remain separately licensed files. If you combine code and documentation in a
way that requires a single license, review the applicable terms or obtain
legal advice.

## Excluded from the project licenses

- **Fonts:** `fonts/*.otf` and the OFL text files are third-party fonts under
  the SIL Open Font License 1.1. They are not relicensed under GPL-3.0-only or
  CC BY-SA 4.0. Keep their license files when redistributing.
- **Third-party packages:** NumPy, pyserial, Pillow, pyvisa, Python/Tk, and any
  optional VISA backend are not vendored in this repository and remain under
  their own licenses. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md);
  their full license texts are in
  [third_party_licenses/](third_party_licenses/).
- **License and notice files:** `LICENSE`, `LICENSE-CC-BY-SA-4.0`,
  `LICENSING.md`, `THIRD_PARTY_NOTICES.md`, and the texts under
  `third_party_licenses/` are provided for license/compliance clarity and keep
  their own terms. The project license texts may be copied verbatim as required
  for distribution.

The application icons (`app.ico` and its PNG rendering `app.png`), UI paper
texture, and audio prompt files are original project assets created by the
copyright holder and are licensed under GPL-3.0-only with the software.

## Contributions

Unless a contribution explicitly says otherwise, software contributions are
accepted under GPL-3.0-only and documentation contributions under CC BY-SA 4.0.
By submitting a contribution, you confirm that you have the right to license it
on those terms. See [CONTRIBUTING.md](CONTRIBUTING.md).

This file is a project overview, not legal advice.
