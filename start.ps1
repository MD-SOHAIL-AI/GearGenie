# Start GearGenie. Opens on http://localhost:8000
#   .\start.ps1        only this computer
#   .\start.ps1 -Lan   also phones on the same Wi-Fi (change the demo passwords first)
param([switch]$Lan, [int]$Port = 8000)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$python = Join-Path $root 'backend\.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { throw 'Run .\setup.ps1 first.' }
if (-not (Test-Path (Join-Path $root 'frontend\out\index.html'))) { throw 'The web app is not built. Run .\setup.ps1 first.' }

$address = '127.0.0.1'
if ($Lan) {
    $address = '0.0.0.0'
    Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } |
        ForEach-Object { Write-Host "On your phone try: http://$($_.IPAddress):$Port" }
}
Write-Host "GearGenie: http://localhost:$Port   (Ctrl+C to stop)"
& $python -m uvicorn app.main:app --app-dir (Join-Path $root 'backend') --host $address --port $Port
