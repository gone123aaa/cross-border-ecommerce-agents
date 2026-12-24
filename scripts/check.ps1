# Unified project check script.
# Usage (from repo root):  powershell -ExecutionPolicy Bypass -File scripts/check.ps1
# Optional:                -SkipFrontend   skip frontend test/lint/build (backend-only change)
# Messages are in English on purpose: Windows PowerShell 5.1 misreads UTF-8 files without BOM.

param(
    [switch]$SkipFrontend
)

$ErrorActionPreference = 'Continue'
$repoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $repoRoot

$results = New-Object System.Collections.ArrayList

function Add-Result([string]$name, [string]$status, [string]$detail) {
    [void]$results.Add([pscustomobject]@{ Step = $name; Status = $status; Detail = $detail })
}

function Invoke-Step([string]$name, [scriptblock]$action) {
    Write-Host ""
    Write-Host "==== $name ====" -ForegroundColor Cyan
    & $action
    if ($LASTEXITCODE -eq 0) { Add-Result $name 'PASS' '' } else { Add-Result $name 'FAIL' "exit code $LASTEXITCODE" }
}

# ---- Backend ----
$python = Join-Path $repoRoot '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) {
    Add-Result 'backend' 'FAIL' '.venv not found; create it first: python -m venv .venv'
} else {
    Invoke-Step 'ruff check' { & $python -m ruff check . }
    Invoke-Step 'pytest (full suite)' { & $python -m pytest -q }

    $lintImports = Join-Path $repoRoot '.venv\Scripts\lint-imports.exe'
    if (Test-Path $lintImports) {
        Invoke-Step 'lint-imports' { & $lintImports }
    } else {
        Add-Result 'lint-imports' 'FAIL' 'import-linter not installed in .venv'
    }
}

# ---- Frontend ----
$frontend = Join-Path $repoRoot 'frontend'
if ($SkipFrontend) {
    Add-Result 'frontend' 'SKIP' '-SkipFrontend given'
} elseif (-not (Test-Path (Join-Path $frontend 'package.json'))) {
    Add-Result 'frontend' 'SKIP' 'frontend/package.json not found'
} elseif (-not (Test-Path (Join-Path $frontend 'node_modules'))) {
    Add-Result 'frontend' 'FAIL' 'frontend/node_modules missing; run npm install in frontend/'
} else {
    Push-Location $frontend
    Invoke-Step 'frontend test' { npm test }
    Invoke-Step 'frontend lint' { npm run lint }
    Invoke-Step 'frontend build' { npm run build }
    Pop-Location
}

# ---- Summary ----
Write-Host ""
Write-Host "==== Summary ====" -ForegroundColor Cyan
$results | Format-Table -AutoSize | Out-String -Width 200 | Write-Host
$failed = @($results | Where-Object { $_.Status -eq 'FAIL' })
if ($failed.Count -gt 0) {
    Write-Host "CHECK FAILED: fix the failing steps before opening a PR." -ForegroundColor Red
    exit 1
}
Write-Host "CHECK PASSED (SKIP steps are listed above; mention them in the report if relevant)." -ForegroundColor Green
exit 0
