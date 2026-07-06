$ErrorActionPreference = "Stop"

. "$PSScriptRoot\common.ps1"

$Root = Get-MediaServerRoot
$ConfigPath = Join-Path $Root "config"
$BackupPath = Join-Path $Root "backups"

if (!(Test-Path $ConfigPath)) {
  throw "Config folder not found at $ConfigPath. Run scripts/create-folders.ps1 first or update this script for your custom path."
}

New-Item -ItemType Directory -Force -Path $BackupPath | Out-Null

$Timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
$ZipPath = Join-Path $BackupPath "media-server-config-$Timestamp.zip"

Compress-Archive -Path "$ConfigPath\*" -DestinationPath $ZipPath -Force

Write-Host "Created backup: $ZipPath"
Write-Host "Keep this file somewhere safe. It may contain app settings and sensitive local configuration."
Write-Host "Reminder: back up your repo .env separately in a safe place because it contains VPN settings."
