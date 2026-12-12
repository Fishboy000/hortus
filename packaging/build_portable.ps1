param(
    [string]$Version = "0.2.1",
    [string]$Python = "",
    [switch]$SkipInstall
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$BuildRoot = Join-Path $PSScriptRoot ".build"
$VenvDir = Join-Path $BuildRoot "venv"
$VenvPy = Join-Path $VenvDir "Scripts\python.exe"
$DistRoot = Join-Path $PSScriptRoot "dist"
$WorkRoot = Join-Path $BuildRoot "work"
$AppDir = Join-Path $DistRoot "Hortus"
$PortableName = "Hortus-$Version-win64"
$PortableDir = Join-Path $DistRoot $PortableName
$ZipPath = Join-Path $DistRoot "$PortableName.zip"

if ($Version -notmatch '^\d+\.\d+\.\d+([.-][0-9A-Za-z.-]+)?$') {
    throw "Version must look like 0.2.0 (got: $Version)"
}

if (-not (Test-Path -LiteralPath $VenvPy)) {
    if (-not $Python) {
        $candidate = & py -3.11 -c "import sys; print(sys.executable)" 2>$null
        if ($LASTEXITCODE -eq 0 -and $candidate) {
            $Python = ($candidate | Select-Object -First 1).Trim()
        } else {
            $cmd = Get-Command python -ErrorAction SilentlyContinue
            if ($cmd) { $Python = $cmd.Source }
        }
    }
    if (-not $Python -or -not (Test-Path -LiteralPath $Python)) {
        throw "Python 3.11 not found. Install it with tcl/tk, or pass -Python <path>."
    }
    & $Python -c "import sys, tkinter; assert sys.version_info[:2] == (3, 11), sys.version"
    if ($LASTEXITCODE -ne 0) { throw "Build requires Python 3.11 with tkinter." }
    New-Item -ItemType Directory -Force -Path $BuildRoot | Out-Null
    & $Python -m venv $VenvDir
    if ($LASTEXITCODE -ne 0) { throw "Could not create build venv." }
}

& $VenvPy -c "import sys, tkinter; assert sys.version_info[:2] == (3, 11), sys.version"
if ($LASTEXITCODE -ne 0) { throw "Build venv is not Python 3.11 with tkinter; remove packaging/.build/venv and retry." }

if (-not $SkipInstall) {
    & $VenvPy -m pip install --upgrade pip
    if ($LASTEXITCODE -ne 0) { throw "pip upgrade failed." }
    & $VenvPy -m pip install -r (Join-Path $Root "requirements.txt") -r (Join-Path $PSScriptRoot "requirements-build.txt")
    if ($LASTEXITCODE -ne 0) { throw "dependency install failed." }
}

if (Test-Path -LiteralPath $AppDir) { Remove-Item -LiteralPath $AppDir -Recurse -Force }
if (Test-Path -LiteralPath $PortableDir) { Remove-Item -LiteralPath $PortableDir -Recurse -Force }
if (Test-Path -LiteralPath $ZipPath) { Remove-Item -LiteralPath $ZipPath -Force }
New-Item -ItemType Directory -Force -Path $DistRoot | Out-Null

$env:HORTUS_VERSION = $Version
& $VenvPy -m PyInstaller `
    --noconfirm --clean `
    --distpath $DistRoot `
    --workpath $WorkRoot `
    (Join-Path $PSScriptRoot "Hortus.spec")
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed." }
if (-not (Test-Path -LiteralPath (Join-Path $AppDir "Hortus.exe"))) {
    throw "Hortus.exe was not produced."
}
$requiredResources = @(
    "_internal\web\index.html",
    "_internal\web\assets\app.ico",
    "_internal\tkwebview\platform\win32\x64\webview.dll"
)
foreach ($rel in $requiredResources) {
    if (-not (Test-Path -LiteralPath (Join-Path $AppDir $rel))) {
        throw "Portable build is missing required resource: $rel"
    }
}

Move-Item -LiteralPath $AppDir -Destination $PortableDir

foreach ($name in @("启动 Hortus.bat", "创建桌面快捷方式.bat", "使用说明.txt")) {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot $name) -Destination $PortableDir
}
foreach ($name in @("README.md", "LICENSE", "THIRD_PARTY_NOTICES.md")) {
    Copy-Item -LiteralPath (Join-Path $Root $name) -Destination $PortableDir
}

@"
Hortus $Version
Portable Windows build
Generated: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')
"@ | Set-Content -LiteralPath (Join-Path $PortableDir "版本.txt") -Encoding UTF8

Compress-Archive -LiteralPath $PortableDir -DestinationPath $ZipPath -CompressionLevel Optimal
$hash = (Get-FileHash -LiteralPath $ZipPath -Algorithm SHA256).Hash.ToLower()
$sizeMb = [math]::Round((Get-Item -LiteralPath $ZipPath).Length / 1MB, 2)

Write-Host ""
Write-Host "Portable build ready:"
Write-Host "  $ZipPath"
Write-Host "  ${sizeMb} MB"
Write-Host "  SHA-256 $hash"
