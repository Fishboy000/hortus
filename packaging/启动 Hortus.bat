@echo off
setlocal
cd /d "%~dp0"

if not exist "Hortus.exe" (
    echo [ERROR] Hortus.exe not found.
    echo         Keep this file in the same folder as Hortus.exe.
    pause
    exit /b 1
)

start "" "Hortus.exe"
exit /b 0
