@echo off
setlocal
cd /d "%~dp0"

echo.
echo  Hortus - create desktop shortcut
echo.

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] .venv not found.
    echo         Run the setup steps in README.md first.
    echo.
    pause
    exit /b 1
)

".venv\Scripts\python.exe" -c "import win32com.client" >nul 2>nul
if errorlevel 1 (
    echo [INFO] pywin32 is missing, installing...
    ".venv\Scripts\python.exe" -m pip install pywin32
    if errorlevel 1 (
        echo [ERROR] pywin32 install failed. Check your network and try again.
        echo.
        pause
        exit /b 1
    )
)

".venv\Scripts\python.exe" tools\make_shortcut.py
if errorlevel 1 (
    echo [ERROR] shortcut creation failed.
    echo.
    pause
    exit /b 1
)

echo.
echo Done. Hortus.lnk is on your desktop.
echo.
pause
exit /b 0
