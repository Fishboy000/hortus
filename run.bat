@echo off
rem =====================================================================
rem  Digital Garden v2 launcher - auto-detect Python / auto-rebuild venv
rem
rem  Goal: never hardcode any user path or Python install path.
rem  Every launch re-detects; rebuilds venv when the environment changed,
rem  so it keeps working across user / machine switches.
rem
rem  Detection order:
rem    1. existing .venv (if its pythonw/python runs) -> use directly
rem    2. py -3.11 launcher (the version the project targets)
rem    3. py -3      launcher (any 3.x)
rem    4. python     on system PATH
rem    5. WorkBuddy bundled Python (3.13)
rem  If .venv is missing or broken (pyvenv.cfg home no longer exists),
rem  rebuild it with the detected Python and install requirements.txt.
rem =====================================================================

setlocal enabledelayedexpansion

rem 2026-11-09: manual / maintenance entry ONLY. The desktop shortcut no longer
rem calls this file - launch.vbs checks + rebuilds venv itself and starts pythonw
rem directly, with no .bat and no cmd.exe on the normal path.
rem GARDEN_SILENT=1 is kept for callers that want a non-interactive rebuild;
rem without it the three failure prompts stay visible for manual debugging.

set "ROOT=%~dp0"
cd /d "%ROOT%"

set "VENV=%ROOT%.venv"
set "VENV_PY=%VENV%\Scripts\pythonw.exe"
set "VENV_PY_C=%VENV%\Scripts\python.exe"

rem ---------------------------------------------------------------------
rem Step 1: if .venv is usable, run directly
rem ---------------------------------------------------------------------
if not exist "%VENV_PY%" goto :find_python

rem verify the venv still runs (guards against a stale pyvenv.cfg home)
"%VENV_PY_C%" -c "import sys" >nul 2>&1
if not errorlevel 1 goto :run

echo [garden] .venv is broken, rebuilding...
rmdir /s /q "%VENV%" >nul 2>&1
goto :find_python

:find_python
set "PYCMD="

where py >nul 2>&1
if not errorlevel 1 (
    py -3.11 -c "import sys" >nul 2>&1
    if not errorlevel 1 (
        set "PYCMD=py -3.11"
        goto :rebuild
    )
)

where py >nul 2>&1
if not errorlevel 1 (
    py -3 -c "import sys" >nul 2>&1
    if not errorlevel 1 (
        set "PYCMD=py -3"
        goto :rebuild
    )
)

where python >nul 2>&1
if not errorlevel 1 (
    python -c "import sys" >nul 2>&1
    if not errorlevel 1 (
        set "PYCMD=python"
        goto :rebuild
    )
)

if exist "%LOCALAPPDATA%\Programs\WorkBuddy\resources\app.asar.unpacked\resources\python\python.exe" (
    set "PYCMD=%LOCALAPPDATA%\Programs\WorkBuddy\resources\app.asar.unpacked\resources\python\python.exe"
    goto :rebuild
)
if exist "%USERPROFILE%\.workbuddy\binaries\python\versions\3.13.12\python.exe" (
    set "PYCMD=%USERPROFILE%\.workbuddy\binaries\python\versions\3.13.12\python.exe"
    goto :rebuild
)

echo [garden] ERROR: no usable Python found. Install Python 3.9+ first.
echo          https://www.python.org/downloads/
if not defined GARDEN_SILENT pause
exit /b 1

:rebuild
echo [garden] rebuilding venv with: %PYCMD%
%PYCMD% -m venv "%VENV%"
if errorlevel 1 (
    echo [garden] failed to create venv.
    if not defined GARDEN_SILENT pause
    exit /b 1
)
"%VENV_PY_C%" -m pip install --upgrade pip >nul 2>&1
"%VENV_PY_C%" -m pip install -r "%ROOT%requirements.txt"
if errorlevel 1 (
    echo [garden] failed to install deps. Check network and retry.
    if not defined GARDEN_SILENT pause
    exit /b 1
)
echo [garden] environment ready.

:run
rem ---------------------------------------------------------------------
rem Launch: pythonw = no console, logs go to file
rem ---------------------------------------------------------------------
start "" "%VENV_PY%" "%ROOT%main.py" --window
exit /b 0
