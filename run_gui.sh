#!/usr/bin/env bash
# Linux launcher. Use the project virtualenv when present, otherwise python3.
set -euo pipefail
cd "$(dirname "$0")"

if [ -x ".venv/bin/python" ]; then
    PY=".venv/bin/python"
elif command -v python3 >/dev/null 2>&1; then
    PY="python3"
else
    echo "Python 3 was not found. Install python3, python3-venv and python3-tk first." >&2
    exit 1
fi

exec "$PY" thermal_gui.py "$@"
