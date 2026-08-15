$ErrorActionPreference = "Stop"

. "$PSScriptRoot\common.ps1"

Set-Location (Split-Path -Parent $PSScriptRoot)

& "$PSScriptRoot\stop-port-sync.ps1"
if ($LASTEXITCODE -ne 0) {
  Write-Warning "Port synchronization shutdown reported a failure; continuing with Docker shutdown."
}

$Docker = Get-DockerCommand
& $Docker compose down
if ($LASTEXITCODE -ne 0) {
  throw "docker compose down failed."
}

Write-Host "Media server stack stopped."
