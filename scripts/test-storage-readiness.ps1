[CmdletBinding()]
param(
  [ValidateRange(1, 1048576)]
  [int]$MinimumFreeGiB = 200
)

$ErrorActionPreference = "Stop"

. "$PSScriptRoot\common.ps1"

function Format-StorageBytes([double]$Bytes) {
  foreach ($Unit in @('B', 'KiB', 'MiB', 'GiB', 'TiB', 'PiB')) {
    if ([math]::Abs($Bytes) -lt 1024 -or $Unit -eq 'PiB') {
      return ('{0:N1} {1}' -f $Bytes, $Unit)
    }
    $Bytes /= 1024
  }
}

try {
  $Root = Get-MediaServerRoot
  $FullRoot = [System.IO.Path]::GetFullPath($Root)
  $DriveRoot = [System.IO.Path]::GetPathRoot($FullRoot)
  $Drive = New-Object System.IO.DriveInfo($DriveRoot)
  $DownloadRoot = Join-Path $Root "data\downloads"
  $LibraryRoot = Join-Path $Root "data\media"
  $RequiredPaths = @(
    (Join-Path $DownloadRoot "incomplete"),
    (Join-Path $DownloadRoot "complete"),
    (Join-Path $LibraryRoot "movies"),
    (Join-Path $LibraryRoot "tv"),
    (Join-Path $LibraryRoot "books")
  )

  $MissingPaths = @($RequiredPaths | Where-Object { -not (Test-Path -LiteralPath $_ -PathType Container) })
  if ($MissingPaths.Count -gt 0) {
    throw "Required shared storage path(s) are missing: $($MissingPaths -join ', ')"
  }
  Write-Host "[PASS] STORAGE_REQUIRED_PATHS_PRESENT"

  $DownloadDrive = [System.IO.Path]::GetPathRoot([System.IO.Path]::GetFullPath($DownloadRoot))
  $LibraryDrive = [System.IO.Path]::GetPathRoot([System.IO.Path]::GetFullPath($LibraryRoot))
  if (-not [string]::Equals($DownloadDrive, $LibraryDrive, [System.StringComparison]::OrdinalIgnoreCase)) {
    throw "Downloads and media libraries are on different volumes ($DownloadDrive and $LibraryDrive); atomic moves and hardlinks cannot be relied upon."
  }
  Write-Host "[PASS] STORAGE_DOWNLOADS_AND_LIBRARIES_SHARE_VOLUME"

  $MinimumFreeBytes = [int64]$MinimumFreeGiB * 1GB
  if ($Drive.AvailableFreeSpace -lt $MinimumFreeBytes) {
    throw "Free space on $($Drive.Name) is $(Format-StorageBytes $Drive.AvailableFreeSpace), below the $MinimumFreeGiB GiB download guard. Leave SABnzbd paused and free or move storage before resuming downloads."
  }
  Write-Host "[PASS] STORAGE_FREE_SPACE_GUARD ($(Format-StorageBytes $Drive.AvailableFreeSpace) free; minimum $MinimumFreeGiB GiB)"

  Write-Host "ALL STORAGE READINESS CHECKS PASSED"
  exit 0
}
catch {
  Write-Error "Storage readiness test failed: $($_.Exception.Message)"
  exit 1
}
