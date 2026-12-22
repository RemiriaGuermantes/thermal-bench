#!/usr/bin/env python3
"""CI entry point for the GUI startup smoke test.

Run with:  xvfb-run -a python tools/smoke_gui.py
The real smoke implementation lives in ``thermal_gui.run_gui_smoke`` so that
both the source checkout and packaged executables can run it.
"""
from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import thermal_gui  # noqa: E402


if __name__ == "__main__":
    thermal_gui.run_gui_smoke()
