$ErrorActionPreference = "Continue"
Set-Location (Join-Path $PSScriptRoot "..")
if ($env:OS -ne "Windows_NT") { throw "Build on Windows, not Linux." }
$python = Join-Path $PWD ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    py -3.12 -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw "Python 3.12 venv creation failed" }
}
& $python -m pip install -r requirements-build.txt
if ($LASTEXITCODE -ne 0) { throw "Dependency installation failed" }
$env:QT_QPA_PLATFORM = "offscreen"
$env:CAMWALL_SOAK = "0"
& $python -m unittest discover -s tests -q
if ($LASTEXITCODE -ne 0) { throw "Regression failed" }
& $python -m PyInstaller --noconfirm --clean packaging/CamWall.spec
if ($LASTEXITCODE -ne 0) { throw "Build failed" }
& $python scripts/smoke_windows.py
if ($LASTEXITCODE -ne 0) { throw "Frozen smoke test failed" }
Write-Host "Windows build passed: dist\CamWall\CamWall.exe"
