$ErrorActionPreference = "Stop"

. "$PSScriptRoot\common.ps1"

Set-Location (Split-Path -Parent $PSScriptRoot)

if (!(Test-Path -LiteralPath ".env")) {
  throw ".env not found. Run .\scripts\import-wireguard-config.ps1 or copy .env.example to .env first."
}

$Docker = Get-DockerCommand
& $Docker compose up -d
if ($LASTEXITCODE -ne 0) {
  throw "docker compose up failed."
}

Write-Host "Media server stack started."
Write-Host "qBittorrent: http://localhost:8080"
Write-Host "Jellyfin:     http://localhost:8096"
Write-Host "Radarr:       http://localhost:7878"
Write-Host "Sonarr:       http://localhost:8989"
Write-Host "Prowlarr:     http://localhost:9696"
