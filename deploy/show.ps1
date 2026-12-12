# Launch the expo show console, or a hot standby on a second port.
#   .\deploy\show.ps1                 # 8190, inventory lab anl4-inventory
#   .\deploy\show.ps1 -Port 8191      # standby
#   .\deploy\show.ps1 -Lan            # bind 0.0.0.0 for the wall laptop
param(
    [int]$Port = 8190,
    [string]$Stack = "anl4-inventory",
    [switch]$Lan
)

$root = Split-Path -Parent $PSScriptRoot
$env:ANL4_TMF_STACK = $Stack
$env:ANL4_SHOW_BASE_URL = "http://127.0.0.1:$Port"
$host_ = if ($Lan) { "0.0.0.0" } else { "127.0.0.1" }

Write-Host "AutoNet Arena show console on http://$host_`:$Port"
Write-Host "  wall:     http://$host_`:$Port/show"
Write-Host "  director: http://$host_`:$Port/show/director"
Write-Host "  health:   http://$host_`:$Port/api/show/health"

& (Join-Path $root ".venv\Scripts\python.exe") -m uvicorn console:app `
    --host $host_ --port $Port --log-level warning