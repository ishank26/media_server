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

try {
  $ResolvedCredential = Resolve-QbittorrentCredential -Credential $Credential -CredentialPath $CredentialPath
  Assert-QbittorrentRuntimeReady
  $Session = Connect-QbittorrentWebApi -Credential $ResolvedCredential -BaseUri $BaseUri
  $Preferences = Get-QbittorrentPreferences -Session $Session -BaseUri $BaseUri
  $Torrents = @(Get-QbittorrentTorrents -Session $Session -BaseUri $BaseUri)

  $Root = Get-MediaServerRoot
  $DriveRoot = [System.IO.Path]::GetPathRoot([System.IO.Path]::GetFullPath($Root))
  $Drive = New-Object System.IO.DriveInfo($DriveRoot)
  $LowStorage = $Drive.AvailableFreeSpace -lt ([int64]$MinimumFreeGiB * 1GB)
  $PathDrift = @($Torrents | Where-Object { [string]$_.save_path -notlike '/data/downloads/*' })
  if ($PathDrift.Count -gt 0) {
    throw "qBittorrent has $($PathDrift.Count) torrent(s) outside /data/downloads; no migration was attempted."
  }
  Write-Host "[PASS] QBIT_TORRENT_PATHS_NO_DRIFT"

  $ActiveIncomplete = @($Torrents | Where-Object {
    [double]$_.progress -lt 1 -and [string]$_.state -notin @("pausedDL", "stoppedDL", "error", "missingFiles")
  })
  if ($LowStorage) {
    if ($Preferences.add_stopped_enabled -ne $true) {
      throw "qBittorrent admission is open while host storage is below $MinimumFreeGiB GiB."
    }
    if ($ActiveIncomplete.Count -gt 0) {
      throw "qBittorrent has $($ActiveIncomplete.Count) active incomplete torrent(s) below the storage guard."
    }
    Write-Host "[PASS] QBIT_LOW_STORAGE_ADMISSION_PAUSED"
    Write-Host "[PASS] QBIT_LOW_STORAGE_NO_ACTIVE_INCOMPLETE_TORRENTS"
  }
  else {
    Write-Host "[PASS] QBIT_STORAGE_ABOVE_GUARD"
  }

  Write-Host "ALL QBITTORRENT STORAGE GUARD CHECKS PASSED"
  exit 0
}
catch {
  Write-Error "qBittorrent storage guard test failed: $($_.Exception.Message)"
  exit 1
}
