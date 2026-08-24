[CmdletBinding()]
param(
  [switch]$Json,
  [switch]$Watch,
  [int]$IntervalSeconds = 2,
  [ValidateRange(1, 1048576)]
  [int]$MinimumFreeGiB = 200,
  [switch]$FailOnLowDisk
)

$ErrorActionPreference = "Stop"

. "$PSScriptRoot\common.ps1"

function Get-MediaHostStatus {
  $Root = Get-MediaServerRoot
  $FullRoot = [System.IO.Path]::GetFullPath($Root)
  $DriveRoot = [System.IO.Path]::GetPathRoot($FullRoot)
  $Drive = New-Object System.IO.DriveInfo($DriveRoot)
  $MinimumFreeBytes = [int64]$MinimumFreeGiB * 1GB
  $FreeBelowMinimum = $Drive.AvailableFreeSpace -lt $MinimumFreeBytes

  $Net = Get-Counter '\Network Interface(*)\Bytes Received/sec', '\Network Interface(*)\Bytes Sent/sec' -SampleInterval 1 -MaxSamples 1
  $Received = 0.0
  $Sent = 0.0
  foreach ($Sample in $Net.CounterSamples) {
    if ($Sample.InstanceName -match 'isatap|teredo|loopback') { continue }
    if ($Sample.Path -match 'Bytes Received/sec') { $Received += [double]$Sample.CookedValue }
    if ($Sample.Path -match 'Bytes Sent/sec') { $Sent += [double]$Sample.CookedValue }
  }

  [pscustomobject]@{
    timestamp = (Get-Date).ToString('o')
    mediaServerRoot = $Root
    drive = $Drive.Name
    diskTotalBytes = [int64]$Drive.TotalSize
    diskFreeBytes = [int64]$Drive.AvailableFreeSpace
    diskUsedBytes = [int64]($Drive.TotalSize - $Drive.AvailableFreeSpace)
    diskUsedPercent = [math]::Round((($Drive.TotalSize - $Drive.AvailableFreeSpace) / $Drive.TotalSize) * 100, 1)
    diskMinimumFreeGiB = $MinimumFreeGiB
    diskMinimumFreeBytes = $MinimumFreeBytes
    diskFreeBelowMinimum = $FreeBelowMinimum
    diskState = $(if ($FreeBelowMinimum) { "LOW_STORAGE" } else { "READY" })
    stackState = $(if ($FreeBelowMinimum) { "DEGRADED" } else { "READY" })
    networkReceiveBytesPerSecond = [math]::Round($Received, 0)
    networkSendBytesPerSecond = [math]::Round($Sent, 0)
  }
}

function Format-Bytes([double]$Bytes) {
  foreach ($Unit in @('B','KB','MB','GB','TB','PB')) {
    if ([math]::Abs($Bytes) -lt 1024 -or $Unit -eq 'PB') {
      return ('{0:N1} {1}' -f $Bytes, $Unit)
    }
    $Bytes /= 1024
  }
}

$SawLowSpace = $false
do {
  $Status = Get-MediaHostStatus
  if ($Status.diskFreeBelowMinimum) {
    $SawLowSpace = $true
  }
  if ($Json) {
    $Status | ConvertTo-Json -Compress
  }
  else {
    if ($Watch) { Clear-Host }
    Write-Host "Windows media-server host"
    Write-Host "Root:       $($Status.mediaServerRoot)"
    Write-Host "Disk:       $(Format-Bytes $Status.diskUsedBytes) used / $(Format-Bytes $Status.diskTotalBytes) ($($Status.diskUsedPercent)%)"
    Write-Host "Free:       $(Format-Bytes $Status.diskFreeBytes)"
    if ($Status.diskFreeBelowMinimum) {
      Write-Host "Disk guard: LOW_STORAGE/DEGRADED ($(Format-Bytes $Status.diskFreeBytes) free; minimum $($Status.diskMinimumFreeGiB) GiB)" -ForegroundColor Red
    }
    else {
      Write-Host "Disk guard: READY ($(Format-Bytes $Status.diskFreeBytes) free; minimum $($Status.diskMinimumFreeGiB) GiB)" -ForegroundColor Green
    }
    Write-Host "Network in: $(Format-Bytes $Status.networkReceiveBytesPerSecond)/s"
    Write-Host "Network out:$(Format-Bytes $Status.networkSendBytesPerSecond)/s"
    Write-Host "Updated:    $($Status.timestamp)"
  }

  if ($Watch) { Start-Sleep -Seconds ([math]::Max(1, $IntervalSeconds)) }
} while ($Watch)

if ($FailOnLowDisk -and $SawLowSpace) {
  exit 2
}
