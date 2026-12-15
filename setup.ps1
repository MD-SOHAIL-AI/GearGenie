# One-time setup: install packages, build the web app, load manuals and sample data.
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot

# Reuse the shared package caches on this computer when they exist.
$shared = 'D:\projects\.shared-dependencies'
if (Test-Path $shared) {
    $env:UV_CACHE_DIR = "$shared\uv-cache"
    $env:UV_PYTHON_INSTALL_DIR = "$shared\python"
    $env:UV_LINK_MODE = 'hardlink'
}
$uv = (Get-Command uv -ErrorAction SilentlyContinue).Source
if (-not $uv) { $uv = "$shared\tools\uv-bootstrap\bin\uv.exe" }
if (-not (Test-Path $uv)) { throw 'Install uv first: https://docs.astral.sh/uv/' }

if (-not (Test-Path "$root\.env")) { Copy-Item "$root\.env.example" "$root\.env"; Write-Host 'Created .env - add your GEMINI_API_KEY.' }

function Invoke-Step([scriptblock]$Command) { & $Command; if ($LASTEXITCODE -ne 0) { throw "Step failed: $Command" } }

Push-Location "$root\backend"
try { Invoke-Step { & $uv sync --locked } } finally { Pop-Location }

Push-Location "$root\frontend"
try {
    Invoke-Step { pnpm install --frozen-lockfile }
    Invoke-Step { pnpm run build }
} finally { Pop-Location }

Push-Location "$root\backend"
try { Invoke-Step { .\.venv\Scripts\python.exe -m app.seed } } finally { Pop-Location }
Write-Host 'Done. Start with .\start.ps1'
