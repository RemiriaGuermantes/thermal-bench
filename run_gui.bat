@echo off
setlocal
cd /d "%~dp0"

set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"

if not exist ".venv\Scripts\python.exe" (
    where py >nul 2>&1
    if not errorlevel 1 set "PY=py -3"
)

%PY% thermal_gui.py %*
if errorlevel 1 (
    echo.
    echo The program did not start or exited with an error.
    echo Install dependencies with:  %PY% -m pip install -r requirements.txt
    pause
)
endlocal
