[CmdletBinding()]
param(
  [PSCredential]$Credential,
  [string]$CredentialPath,
  [string]$BaseUri = "http://127.0.0.1:8080",
  [ValidateRange(1, 1048576)]
  [int]$MinimumFreeGiB = 200
)

$ErrorActionPreference = "Stop"

. "$PSScriptRoot\common.ps1"
. "$PSScriptRoot\lib\qbittorrent-api.ps1"

$GuardTag = "media-server-low-storage-guard"

function Get-QbittorrentStorageGuardStatePath {
  $Directory = Join-Path (Get-MediaServerRoot) "config\storage-guard"
  New-Item -ItemType Directory -Path $Directory -Force | Out-Null
  return Join-Path $Directory "qbittorrent.json"
}

function Get-DriveFreeBytes {
  $Root = Get-MediaServerRoot
  $DriveRoot = [System.IO.Path]::GetPathRoot([System.IO.Path]::GetFullPath($Root))
  $Drive = New-Object System.IO.DriveInfo($DriveRoot)
  return [int64]$Drive.AvailableFreeSpace
}

function Test-ActiveIncompleteTorrent($Torrent) {
  if ([double]$Torrent.progress -ge 1) {
    return $false
  }
  return ([string]$Torrent.state -notin @("pausedDL", "stoppedDL", "error", "missingFiles"))
}

try {
  $ResolvedCredential = Resolve-QbittorrentCredential -Credential $Credential -CredentialPath $CredentialPath
  Assert-QbittorrentRuntimeReady
  $Session = Connect-QbittorrentWebApi -Credential $ResolvedCredential -BaseUri $BaseUri
  $Preferences = Get-QbittorrentPreferences -Session $Session -BaseUri $BaseUri
  if (@($Preferences.PSObject.Properties.Name) -notcontains "add_stopped_enabled") {
    throw "qBittorrent does not support the add_stopped_enabled preference required for low-storage admission control."
  }

  $StatePath = Get-QbittorrentStorageGuardStatePath
  $MinimumFreeBytes = [int64]$MinimumFreeGiB * 1GB
  $FreeBytes = Get-DriveFreeBytes
  $Torrents = @(Get-QbittorrentTorrents -Session $Session -BaseUri $BaseUri)

  if ($FreeBytes -lt $MinimumFreeBytes) {
    if (-not (Test-Path -LiteralPath $StatePath -PathType Leaf)) {
      [pscustomobject]@{
        originalAddStoppedEnabled = [bool]$Preferences.add_stopped_enabled
        guardTag = $GuardTag
        activatedAt = (Get-Date).ToString('o')
      } | ConvertTo-Json | Set-Content -LiteralPath $StatePath -Encoding UTF8
    }

    if ($Preferences.add_stopped_enabled -ne $true) {
      Set-QbittorrentPreferences -Session $Session -BaseUri $BaseUri -Preferences @{ add_stopped_enabled = $true }
    }

    $ActiveIncomplete = @($Torrents | Where-Object { Test-ActiveIncompleteTorrent $_ })
    $Hashes = @($ActiveIncomplete | ForEach-Object { [string]$_.hash })
    if ($Hashes.Count -gt 0) {
      Invoke-QbittorrentTorrentAction -Session $Session -BaseUri $BaseUri -Action addTags -Hashes $Hashes -Tag $GuardTag
      Invoke-QbittorrentTorrentAction -Session $Session -BaseUri $BaseUri -Action pause -Hashes $Hashes
    }

    Write-Host "LOW_STORAGE/DEGRADED: qBittorrent new-torrent admission is paused below $MinimumFreeGiB GiB; paused $($Hashes.Count) incomplete torrent(s) and preserved completed/seeding torrents."
    exit 0
  }

  if (Test-Path -LiteralPath $StatePath -PathType Leaf) {
    $State = Get-Content -LiteralPath $StatePath -Raw | ConvertFrom-Json
    $OriginalAdmission = [bool]$State.originalAddStoppedEnabled
    if ($Preferences.add_stopped_enabled -ne $OriginalAdmission) {
      Set-QbittorrentPreferences -Session $Session -BaseUri $BaseUri -Preferences @{ add_stopped_enabled = $OriginalAdmission }
    }

    $GuardedTorrents = @($Torrents | Where-Object {
      [double]$_.progress -lt 1 -and @(([string]$_.tags -split ',' | ForEach-Object { $_.Trim() }) | Where-Object { $_ -eq $GuardTag }).Count -gt 0
    })
    $GuardedHashes = @($GuardedTorrents | ForEach-Object { [string]$_.hash })
    if ($GuardedHashes.Count -gt 0) {
      Invoke-QbittorrentTorrentAction -Session $Session -BaseUri $BaseUri -Action resume -Hashes $GuardedHashes
      Invoke-QbittorrentTorrentAction -Session $Session -BaseUri $BaseUri -Action removeTags -Hashes $GuardedHashes -Tag $GuardTag
    }
    Remove-Item -LiteralPath $StatePath -Force
    Write-Host "STORAGE_READY: qBittorrent admission restored; resumed $($GuardedHashes.Count) guard-paused incomplete torrent(s)."
  }
  else {
    Write-Host "STORAGE_READY: qBittorrent storage guard is not active."
  }
  exit 0
}
catch {
  Write-Error "qBittorrent storage guard failed: $($_.Exception.Message)"
  exit 1
}
