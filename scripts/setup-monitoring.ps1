[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"

. "$PSScriptRoot\common.ps1"

$Root = Get-MediaServerRoot
$SecretRoot = Get-MediaServerSecretsRoot
$HomepageConfig = Join-Path $Root "config\homepage"
$HomepageSecrets = Join-Path $SecretRoot "homepage"
$TemplateRoot = Join-Path $Script:RepoRoot "templates\homepage"

New-Item -ItemType Directory -Force -Path $HomepageConfig | Out-Null
New-Item -ItemType Directory -Force -Path $HomepageSecrets | Out-Null

foreach ($Name in @("services.yaml", "widgets.yaml", "settings.yaml", "bookmarks.yaml")) {
  $Source = Join-Path $TemplateRoot $Name
  $Destination = Join-Path $HomepageConfig $Name
  if (!(Test-Path -LiteralPath $Destination)) {
    Copy-Item -LiteralPath $Source -Destination $Destination
    Write-Host "Created Homepage config: $Destination"
  }
  else {
    Write-Host "Homepage config already exists; left unchanged: $Destination"
  }
}

$SecretNames = @(
  "qbittorrent-username",
  "qbittorrent-password",
  "sabnzbd-api-key",
  "radarr-api-key",
  "sonarr-api-key"
)
foreach ($Name in $SecretNames) {
  $Path = Join-Path $HomepageSecrets $Name
  if (!(Test-Path -LiteralPath $Path)) {
    Set-Content -LiteralPath $Path -Value "" -NoNewline
  }
}

$Identity = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$Icacls = Get-Command icacls.exe -ErrorAction SilentlyContinue
if ($Icacls) {
  & $Icacls.Source $HomepageSecrets /inheritance:r /grant:r "${Identity}:(OI)(CI)F" "SYSTEM:(OI)(CI)F" | Out-Null
  if ($LASTEXITCODE -ne 0) {
    throw "Failed to apply restrictive ACLs to monitoring secrets: $HomepageSecrets"
  }
}

Write-Host ""
Write-Host "Monitoring configuration is initialized."
Write-Host "Homepage:    http://localhost:3000"
Write-Host "Uptime Kuma: http://localhost:3001"
Write-Host ""
Write-Host "Populate protected Homepage API-key files with scripts/save-monitoring-secret.ps1."
Write-Host "For qBittorrent, generate its WebUI API key first (qBittorrent >= 5.2)."
