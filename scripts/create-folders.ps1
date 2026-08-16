$ErrorActionPreference = "Stop"

. "$PSScriptRoot\common.ps1"

$Root = Get-MediaServerRoot
$SecretRoot = Get-MediaServerSecretsRoot

$Folders = @(
  "$Root\config\gluetun",
  "$Root\config\gluetun\wireguard",
  "$Root\config\qbittorrent",
  "$Root\config\sabnzbd",
  "$Root\config\bindery",
  "$Root\config\jellyfin",
  "$Root\config\radarr",
  "$Root\config\sonarr",
  "$Root\config\prowlarr",
  "$Root\config\seerr",
  "$Root\config\seerr-plex",
  "$Root\config\homepage",
  "$Root\data\media\movies",
  "$Root\data\media\tv",
  "$Root\data\media\books",
  "$Root\data\downloads\incomplete",
  "$Root\data\downloads\complete",
  "$Root\backups",
  $SecretRoot,
  "$SecretRoot\qbittorrent",
  "$SecretRoot\gluetun",
  "$SecretRoot\homepage"
)

foreach ($Folder in $Folders) {
  New-Item -ItemType Directory -Force -Path $Folder | Out-Null
}

$Identity = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$Icacls = Get-Command icacls.exe -ErrorAction SilentlyContinue
if ($Icacls) {
  & $Icacls.Source $SecretRoot /inheritance:r /grant:r "${Identity}:(OI)(CI)F" "SYSTEM:(OI)(CI)F" | Out-Null
  if ($LASTEXITCODE -ne 0) {
    throw "Failed to apply restrictive ACLs to secret root: $SecretRoot"
  }
  Write-Host "Restricted secret root ACL to the current Windows identity and SYSTEM."
}
else {
  Write-Warning "icacls.exe was not found; verify restrictive ACLs manually on $SecretRoot before storing credentials."
}

& "$PSScriptRoot\setup-monitoring.ps1"

Write-Host "Created media server folders under $Root"
Write-Host "Local secrets root: $SecretRoot"
