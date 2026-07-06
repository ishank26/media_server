$ErrorActionPreference = "Stop"

. "$PSScriptRoot\common.ps1"

Set-Location (Split-Path -Parent $PSScriptRoot)
$Docker = Get-DockerCommand
& $Docker compose down
if ($LASTEXITCODE -ne 0) {
  throw "docker compose down failed."
}

Write-Host "Media server stack stopped."
