$ErrorActionPreference = "Stop"

. "$PSScriptRoot\common.ps1"

$Root = Get-MediaServerRoot

$Folders = @(
  "$Root\config\gluetun",
  "$Root\config\gluetun\wireguard",
  "$Root\config\qbittorrent",
  "$Root\config\jellyfin",
  "$Root\config\radarr",
  "$Root\config\sonarr",
  "$Root\config\prowlarr",
  "$Root\data\media\movies",
  "$Root\data\media\tv",
  "$Root\data\downloads\incomplete",
  "$Root\data\downloads\complete",
  "$Root\backups"
)

foreach ($Folder in $Folders) {
  New-Item -ItemType Directory -Force -Path $Folder | Out-Null
}

Write-Host "Created media server folders under $Root"
