$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$Repo = Split-Path -Parent $PSScriptRoot
Set-Location $Repo

if (-not (Test-Path '.venv\Scripts\python.exe')) {
    py -3.11 -m venv .venv
    if ($LASTEXITCODE -ne 0) {
        throw "Virtual-environment creation failed with exit code $LASTEXITCODE"
    }
}

$Python = Join-Path $Repo '.venv\Scripts\python.exe'
& $Python -m pip install --upgrade -c constraints/qualification.txt pip
if ($LASTEXITCODE -ne 0) {
    throw "pip upgrade failed with exit code $LASTEXITCODE"
}
& $Python -m pip install .
if ($LASTEXITCODE -ne 0) {
    throw "Package installation failed with exit code $LASTEXITCODE"
}
& $Python -m compileall -q src tests
if ($LASTEXITCODE -ne 0) {
    throw "Bytecode compilation failed with exit code $LASTEXITCODE"
}
& $Python -m unittest discover -s tests -v
if ($LASTEXITCODE -ne 0) {
    throw "Unit tests failed with exit code $LASTEXITCODE"
}

Write-Host 'PREPAYGUARD_BOOTSTRAP=PASS'
