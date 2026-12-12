@echo off
setlocal
cd /d "%~dp0"
set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"
set "OUT=%TEMP%\garden_graph_demo"
"%PY%" "tools\graph_demo\build_demo.py" --out "%OUT%"
if errorlevel 1 (
  echo Build failed. See the error above.
  pause
  exit /b 1
)
start "" "%OUT%\index.html"