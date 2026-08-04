$Output = 'outputs/demo'

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$Repo = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Repo '.venv\Scripts\python.exe'

if (-not (Test-Path $Python)) {
    throw 'Virtual environment is missing. Run .\scripts\bootstrap.ps1 first.'
}

Set-Location $Repo
& $Python -m prepayguard.cli demo `
    --config configs/demo.yaml `
    --output $Output

if ($LASTEXITCODE -ne 0) {
    throw "PrepayGuard demo failed with exit code $LASTEXITCODE"
}

Write-Host 'PREPAYGUARD_DEMO=PASS'
