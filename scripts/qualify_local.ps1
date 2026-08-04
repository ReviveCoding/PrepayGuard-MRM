$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$Repo = Split-Path -Parent $PSScriptRoot
Set-Location $Repo

if (-not (Test-Path '.venv-qualify\Scripts\python.exe')) {
    py -3.11 -m venv .venv-qualify
    if ($LASTEXITCODE -ne 0) {
        throw "Virtual-environment creation failed with exit code $LASTEXITCODE"
    }
}

$Python = Join-Path $Repo '.venv-qualify\Scripts\python.exe'
& $Python -m pip install --upgrade -c constraints/qualification.txt pip
if ($LASTEXITCODE -ne 0) {
    throw "pip upgrade failed with exit code $LASTEXITCODE"
}
& $Python -m pip install -c constraints/qualification.txt '.[dev]'
if ($LASTEXITCODE -ne 0) {
    throw "Qualification dependency installation failed with exit code $LASTEXITCODE"
}
& $Python scripts/qualify_local.py --profile standard

if ($LASTEXITCODE -ne 0) {
    throw "Qualification failed with exit code $LASTEXITCODE"
}

Write-Host 'PREPAYGUARD_QUALIFICATION=PASS'
