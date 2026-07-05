param(
  [Parameter(Mandatory = $true)]
  [string]$BackupZip
)

$ErrorActionPreference = "Stop"

$Root = "C:\MediaServer"
$ConfigPath = Join-Path $Root "config"
$RestoreTemp = Join-Path $env:TEMP "media-server-restore-temp"

if (!(Test-Path $BackupZip)) {
  throw "Backup zip not found: $BackupZip"
}

Write-Host "Stopping Docker stack before restore..."
Set-Location (Split-Path -Parent $PSScriptRoot)
docker compose down

if (Test-Path $RestoreTemp) {
  Remove-Item -Recurse -Force $RestoreTemp
}
New-Item -ItemType Directory -Force -Path $RestoreTemp | Out-Null

Expand-Archive -Path $BackupZip -DestinationPath $RestoreTemp -Force

if (Test-Path $ConfigPath) {
  $Timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
  $ExistingBackup = Join-Path $Root "config-before-restore-$Timestamp"
  Move-Item -Path $ConfigPath -Destination $ExistingBackup
  Write-Host "Moved existing config to: $ExistingBackup"
}

New-Item -ItemType Directory -Force -Path $ConfigPath | Out-Null
Copy-Item -Path "$RestoreTemp\*" -Destination $ConfigPath -Recurse -Force
Remove-Item -Recurse -Force $RestoreTemp

Write-Host "Restore complete. Start the stack with .\scripts\start.ps1"
