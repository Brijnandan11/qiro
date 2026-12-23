# Build Qiro for Windows: tests, PyInstaller folder build, Inno Setup installer.
# Usage (from any folder):
#   powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1
#Requires -Version 5.1
$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
Set-Location $RepoRoot

$Python = if ($env:PYTHON) { $env:PYTHON } else { "python" }

Write-Host "== Installing dependencies =="
& $Python -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw "pip upgrade failed" }
& $Python -m pip install -r requirements.txt -r packaging\windows\requirements-build.txt
if ($LASTEXITCODE -ne 0) { throw "dependency install failed" }

Write-Host "== Running tests =="
& $Python -m unittest discover -s tests -v
if ($LASTEXITCODE -ne 0) { throw "tests failed" }

Write-Host "== Building dist\Qiro\Qiro.exe =="
& $Python -m PyInstaller --noconfirm --clean packaging\windows\Qiro.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed" }
if (-not (Test-Path "dist\Qiro\Qiro.exe")) { throw "dist\Qiro\Qiro.exe was not produced" }

$Iscc = $env:ISCC
if (-not $Iscc) {
    $candidate = Join-Path ${env:ProgramFiles(x86)} "Inno Setup 6\ISCC.exe"
    if (Test-Path $candidate) { $Iscc = $candidate }
}
if ($Iscc -and (Test-Path $Iscc)) {
    Write-Host "== Building installer\QiroSetup.exe =="
    & $Iscc packaging\windows\Qiro.iss
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup build failed" }
    if (-not (Test-Path "installer\QiroSetup.exe")) { throw "installer\QiroSetup.exe was not produced" }
    Write-Host "Installer: $RepoRoot\installer\QiroSetup.exe"
} else {
    Write-Warning "ISCC.exe not found; skipped installer. Install Inno Setup 6 or set ISCC to its path."
}
Write-Host "App: $RepoRoot\dist\Qiro\Qiro.exe"
