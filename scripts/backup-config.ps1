[CmdletBinding()]
param(
  [switch]$IncludeSecrets,
  [string]$DestinationDirectory
)

$ErrorActionPreference = "Stop"

. "$PSScriptRoot\common.ps1"

if ($IncludeSecrets) {
  throw "Refusing to create a secret-inclusive plaintext ZIP. This repository does not provide an unencrypted -IncludeSecrets backup mode. Back up the external secrets directory only to a separately verified encrypted destination."
}

$Root = Get-MediaServerRoot
$ConfigPath = Join-Path $Root "config"
$BackupPath = if ($DestinationDirectory) { $DestinationDirectory } else { Join-Path $Root "backups" }

if (!(Test-Path -LiteralPath $ConfigPath -PathType Container)) {
  throw "Config folder not found at $ConfigPath. Run scripts/create-folders.ps1 first or update MEDIA_SERVER_ROOT."
}

New-Item -ItemType Directory -Force -Path $BackupPath | Out-Null

$TempRoot = Join-Path ([System.IO.Path]::GetTempPath()) ("media-server-backup-" + [guid]::NewGuid().ToString("N"))
$StagedConfig = Join-Path $TempRoot "config"
New-Item -ItemType Directory -Force -Path $StagedConfig | Out-Null

try {
    # Bindery and Prowlarr are never staged because their SQLite databases contain
    # indexer, tracker, application, and download-client credentials.
    Get-ChildItem -LiteralPath $ConfigPath -Force |
      Where-Object { $_.Name -notin @("bindery", "prowlarr") } |
    ForEach-Object {
      Copy-Item -LiteralPath $_.FullName -Destination $StagedConfig -Recurse -Force
    }

  # Seerr keeps a live machine-log stream beneath its config directory. Those
  # logs are runtime telemetry rather than restorable configuration and may be
  # unreadable while the service is running, which would make Compress-Archive
  # fail after an otherwise safe staging pass.
  foreach ($RuntimeLogPath in @(
    (Join-Path $StagedConfig "seerr\logs"),
    (Join-Path $StagedConfig "seerr-plex\logs")
  )) {
    if (Test-Path -LiteralPath $RuntimeLogPath) {
      Remove-Item -LiteralPath $RuntimeLogPath -Recurse -Force -ErrorAction Stop
    }
  }

  $SecretPaths = @(
    (Join-Path $StagedConfig "gluetun\wireguard\wg0.conf"),
    (Join-Path $StagedConfig "gluetun\auth")
  )
  foreach ($SecretPath in $SecretPaths) {
    if (Test-Path -LiteralPath $SecretPath) {
      Remove-Item -LiteralPath $SecretPath -Recurse -Force
    }
  }

  Get-ChildItem -LiteralPath $StagedConfig -Recurse -File -ErrorAction SilentlyContinue |
    Where-Object { $_.Name -match '^(credential\.xml|privacy-test-api-key|port-sync-api-key)$' } |
    Remove-Item -Force

  # LinuxServer.io stores the live qBittorrent config under
  # /config/qBittorrent/qBittorrent.conf, which maps to
  # config\qbittorrent\qBittorrent\qBittorrent.conf on the host. Sanitize every
  # qBittorrent.conf below the staged qBittorrent tree rather than assuming the
  # file is directly under config\qbittorrent.
  $QbitConfigRoot = Join-Path $StagedConfig "qbittorrent"
  if (Test-Path -LiteralPath $QbitConfigRoot -PathType Container) {
    foreach ($QbitConfig in Get-ChildItem -LiteralPath $QbitConfigRoot -Recurse -File -Filter "qBittorrent.conf" -ErrorAction SilentlyContinue) {
      $Sanitized = Get-Content -LiteralPath $QbitConfig.FullName | Where-Object {
        $_ -notmatch '^\s*WebUI\\(Password|APIKey)'
      }
      Set-Content -LiteralPath $QbitConfig.FullName -Value $Sanitized
    }

    # qBittorrent creates an ipc-socket while it is running. On Docker Desktop
    # bind mounts this can appear in the Windows staging tree as a non-readable
    # special file, which Compress-Archive cannot open. It is ephemeral runtime
    # state, not restorable configuration, so explicitly remove only this known
    # runtime artifact rather than silently skipping arbitrary unreadable files.
    $RuntimeArtifacts = @(Get-ChildItem -LiteralPath $QbitConfigRoot -Recurse -Force -ErrorAction SilentlyContinue |
      Where-Object { $_.Name -eq "ipc-socket" })
    foreach ($RuntimeArtifact in $RuntimeArtifacts) {
      Remove-Item -LiteralPath $RuntimeArtifact.FullName -Force -ErrorAction Stop
    }
  }

  # SABnzbd's primary INI stores the NNTP provider username/password as well as
  # SAB API keys. Exclude the whole secret-bearing INI from portable plaintext
  # backups instead of trying to maintain an incomplete field-by-field scrubber.
  # After restore, re-run the SABnzbd wizard/configuration locally.
  $SabConfigRoot = Join-Path $StagedConfig "sabnzbd"
  if (Test-Path -LiteralPath $SabConfigRoot -PathType Container) {
    Get-ChildItem -LiteralPath $SabConfigRoot -Recurse -File -Filter "sabnzbd.ini" -ErrorAction SilentlyContinue |
      Remove-Item -Force
  }

  # Defensive check: Bindery must remain absent even if staging logic changes later.
  $BinderyConfigRoot = Join-Path $StagedConfig "bindery"
  if (Test-Path -LiteralPath $BinderyConfigRoot) {
    Remove-Item -LiteralPath $BinderyConfigRoot -Recurse -Force
  }
  $ProwlarrConfigRoot = Join-Path $StagedConfig "prowlarr"
  if (Test-Path -LiteralPath $ProwlarrConfigRoot) {
    Remove-Item -LiteralPath $ProwlarrConfigRoot -Recurse -Force
  }

  $TextExtensions = @(".conf", ".ini", ".toml", ".txt", ".xml", ".json", ".yaml", ".yml")
  $ForbiddenPatterns = @(
    '^\s*PrivateKey\s*=',
    '^\s*apikey\s*=',
    '^\s*WebUI\\Password',
    '^\s*WebUI\\APIKey'
  )

  foreach ($File in Get-ChildItem -LiteralPath $StagedConfig -Recurse -File) {
    if ($TextExtensions -notcontains $File.Extension.ToLowerInvariant()) {
      continue
    }

    foreach ($Pattern in $ForbiddenPatterns) {
      if (Select-String -LiteralPath $File.FullName -Pattern $Pattern -Quiet -ErrorAction SilentlyContinue) {
        throw "Backup safety check found secret-bearing content in staged file '$($File.FullName)'. No archive was created."
      }
    }
  }

  $Timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
  $ZipPath = Join-Path $BackupPath "media-server-config-$Timestamp.zip"
  Compress-Archive -Path "$StagedConfig\*" -DestinationPath $ZipPath -Force

  Write-Host "Created sanitized config backup: $ZipPath"
  Write-Host "Excluded WireGuard private material, Gluetun control credentials, qBittorrent WebUI/API credential material, SABnzbd's secret-bearing sabnzbd.ini, and the secret-bearing Bindery and Prowlarr config trees."
  Write-Host "External secrets under $(Get-MediaServerSecretsRoot) are never included by this command."
}
finally {
  if (Test-Path -LiteralPath $TempRoot) {
    Remove-Item -LiteralPath $TempRoot -Recurse -Force -ErrorAction SilentlyContinue
  }
}
