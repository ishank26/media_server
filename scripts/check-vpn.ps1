$ErrorActionPreference = "Stop"

. "$PSScriptRoot\common.ps1"

Set-Location (Split-Path -Parent $PSScriptRoot)
$Docker = Get-DockerCommand

Write-Host "Checking public IP through the Gluetun network path..."
Write-Host "This starts a temporary curl container attached to the running Gluetun container."
Write-Host ""

$GluetunRunning = & $Docker inspect -f '{{.State.Running}}' gluetun 2>$null
if ($LASTEXITCODE -ne 0 -or $GluetunRunning -ne "true") {
  throw "Gluetun is not running. Start the stack first with .\scripts\start.ps1"
}

Write-Host "VPN path public IP:"
$VpnIp = (& $Docker run --rm --network container:gluetun curlimages/curl:latest -fsS https://api.ipify.org).Trim()
if ([string]::IsNullOrWhiteSpace($VpnIp)) {
  throw "Could not fetch public IP through the Gluetun network path."
}
$VpnIp
Write-Host ""
Write-Host ""
Write-Host "Normal laptop public IP:"
try {
  $HostIp = ((Invoke-WebRequest -UseBasicParsing https://api.ipify.org).Content).Trim()
  $HostIp
} catch {
  Write-Warning "Could not fetch normal laptop public IP from PowerShell."
  $HostIp = $null
}
Write-Host ""
if ($HostIp -and $VpnIp -eq $HostIp) {
  throw "VPN path public IP matches the normal laptop public IP. Check Gluetun before downloading."
}

Write-Host "VPN route verified: qBittorrent's network path is different from the normal laptop path."
