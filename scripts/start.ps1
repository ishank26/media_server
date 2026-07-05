$ErrorActionPreference = "Stop"

Set-Location (Split-Path -Parent $PSScriptRoot)
docker compose up -d
Write-Host "Media server stack started."
Write-Host "qBittorrent: http://localhost:8080"
Write-Host "Jellyfin:     http://localhost:8096"
Write-Host "Radarr:       http://localhost:7878"
Write-Host "Sonarr:       http://localhost:8989"
Write-Host "Prowlarr:     http://localhost:9696"
