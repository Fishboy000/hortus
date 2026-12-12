@echo off
setlocal
cd /d "%~dp0"

if not exist "Hortus.exe" (
    echo [ERROR] Hortus.exe not found.
    pause
    exit /b 1
)

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$root = (Get-Location).Path;" ^
  "$desktop = if ($env:HORTUS_DESKTOP) { $env:HORTUS_DESKTOP } else { [Environment]::GetFolderPath('Desktop') };" ^
  "$link = Join-Path $desktop 'Hortus.lnk';" ^
  "$shell = New-Object -ComObject WScript.Shell;" ^
  "$shortcut = $shell.CreateShortcut($link);" ^
  "$shortcut.TargetPath = (Join-Path $root 'Hortus.exe');" ^
  "$shortcut.WorkingDirectory = $root;" ^
  "$shortcut.IconLocation = ((Join-Path $root 'Hortus.exe') + ',0');" ^
  "$shortcut.Description = 'Hortus - digital garden';" ^
  "$shortcut.Save();" ^
  "Write-Host ('Created: ' + $link)"

if errorlevel 1 (
    echo [ERROR] Could not create the shortcut.
    pause
    exit /b 1
)

echo Done. A Hortus shortcut is on your desktop.
pause
exit /b 0
