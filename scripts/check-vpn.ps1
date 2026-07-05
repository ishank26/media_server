$ErrorActionPreference = "Stop"

Set-Location (Split-Path -Parent $PSScriptRoot)

Write-Host "Checking public IP through the Gluetun network path..."
Write-Host "This starts a temporary curl container attached to the running Gluetun container."
Write-Host ""

$GluetunRunning = docker inspect -f '{{.State.Running}}' gluetun 2>$null
if ($LASTEXITCODE -ne 0 -or $GluetunRunning -ne "true") {
  throw "Gluetun is not running. Start the stack first with .\scripts\start.ps1"
}

Write-Host "VPN path public IP:"
docker run --rm --network container:gluetun curlimages/curl:latest -s https://ifconfig.me
Write-Host ""
Write-Host ""
Write-Host "Normal laptop public IP:"
try {
  (Invoke-WebRequest -UseBasicParsing https://ifconfig.me).Content
} catch {
  Write-Warning "Could not fetch normal laptop public IP from PowerShell."
}
Write-Host ""
Write-Host "If the two IPs are different and Gluetun logs show a healthy VPN tunnel, qBittorrent should be using the VPN path."
