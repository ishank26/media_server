[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"

. "$PSScriptRoot\common.ps1"

$Root = Get-MediaServerRoot
$BackupDirectory = Join-Path $Root "backups"
$TempRoot = Join-Path ([System.IO.Path]::GetTempPath()) ("media-server-backup-test-" + [guid]::NewGuid().ToString("N"))

try {
  # backup-config.ps1 is an in-process PowerShell script. A failure is a terminating
  # error under ErrorActionPreference=Stop; do not use a possibly stale LASTEXITCODE
  # from an unrelated native command as its success signal.
  & "$PSScriptRoot\backup-config.ps1"

  $Archive = Get-ChildItem -LiteralPath $BackupDirectory -Filter "media-server-config-*.zip" -File |
    Sort-Object LastWriteTimeUtc -Descending |
    Select-Object -First 1
  if (-not $Archive) {
    throw "No backup archive was created."
  }

  New-Item -ItemType Directory -Force -Path $TempRoot | Out-Null
  Expand-Archive -LiteralPath $Archive.FullName -DestinationPath $TempRoot -Force

  $ForbiddenNames = @("wg0.conf", "credential.xml", "privacy-test-api-key", "port-sync-api-key", "sabnzbd.ini")
  foreach ($Name in $ForbiddenNames) {
    if (Get-ChildItem -LiteralPath $TempRoot -Recurse -File -Filter $Name -ErrorAction SilentlyContinue) {
      throw "Sanitized backup contains forbidden file '$Name'."
    }
  }

  $StagedBinderyPath = Join-Path $TempRoot "config\bindery"
  if (Test-Path -LiteralPath $StagedBinderyPath) {
    throw "Sanitized backup contains Bindery's secret-bearing config tree."
  }
  $StagedProwlarrPath = Join-Path $TempRoot "config\prowlarr"
  if (Test-Path -LiteralPath $StagedProwlarrPath) {
    throw "Sanitized backup contains Prowlarr's secret-bearing config tree."
  }

  $ForbiddenPatterns = @(
    '^\s*PrivateKey\s*=',
    '^\s*apikey\s*=',
    '^\s*WebUI\\Password',
    '^\s*WebUI\\APIKey'
  )
  $TextExtensions = @(".conf", ".ini", ".toml", ".txt", ".xml", ".json", ".yaml", ".yml")
  foreach ($File in Get-ChildItem -LiteralPath $TempRoot -Recurse -File) {
    if ($TextExtensions -notcontains $File.Extension.ToLowerInvariant()) {
      continue
    }
    foreach ($Pattern in $ForbiddenPatterns) {
      if (Select-String -LiteralPath $File.FullName -Pattern $Pattern -Quiet -ErrorAction SilentlyContinue) {
        throw "Sanitized backup contains forbidden secret-bearing content in '$($File.Name)'."
      }
    }
  }

  $NegativeTestPassed = $false
  try {
    & "$PSScriptRoot\backup-config.ps1" -IncludeSecrets
  }
  catch {
    $NegativeTestPassed = $true
  }
  if (-not $NegativeTestPassed) {
    throw "Secret-inclusive plaintext backup was not refused."
  }

  Write-Host "[PASS] DEFAULT_BACKUP_EXCLUDES_SECRETS"
  Write-Host "[PASS] SABNZBD_SECRET_CONFIG_EXCLUDED"
  Write-Host "[PASS] BINDERY_SECRET_CONFIG_EXCLUDED"
  Write-Host "[PASS] PROWLARR_SECRET_CONFIG_EXCLUDED"
  Write-Host "[PASS] PLAINTEXT_SECRET_BACKUP_REFUSED"
  exit 0
}
catch {
  Write-Error "Backup security test failed: $($_.Exception.Message)"
  exit 1
}
finally {
  if (Test-Path -LiteralPath $TempRoot) {
    Remove-Item -LiteralPath $TempRoot -Recurse -Force -ErrorAction SilentlyContinue
  }
}
