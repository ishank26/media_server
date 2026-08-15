[CmdletBinding()]
param(
  [ValidateRange(30, 3600)]
  [int]$IntervalSeconds = 60
)

$ErrorActionPreference = "Stop"

. "$PSScriptRoot\common.ps1"
. "$PSScriptRoot\lib\qbittorrent-api.ps1"
. "$PSScriptRoot\lib\port-sync.ps1"

$StateDir = Join-Path (Get-MediaServerRoot) "config\port-sync"
$LogPath = Join-Path $StateDir "port-sync.log"
New-Item -ItemType Directory -Force -Path $StateDir | Out-Null

function Write-PortSyncLog {
  param([string]$Level, [string]$Message)
  $Timestamp = (Get-Date).ToUniversalTime().ToString("o")
  Add-Content -LiteralPath $LogPath -Value "$Timestamp [$Level] $Message"
}

Write-PortSyncLog "INFO" "Port synchronization loop started with interval ${IntervalSeconds}s."

while ($true) {
  try {
    $Result = Invoke-QbittorrentPortSync
    if (-not $Result.enabled) {
      Write-PortSyncLog "INFO" "Port forwarding is disabled; stopping synchronization loop."
      break
    }

    if ($Result.changed) {
      Write-PortSyncLog "INFO" "qBittorrent listen port synchronized to the current Gluetun forwarded port."
    }
  }
  catch {
    Write-PortSyncLog "WARN" "Reconciliation failed; no unsafe fallback was applied. $($_.Exception.Message)"
  }

  Start-Sleep -Seconds $IntervalSeconds
}

Write-PortSyncLog "INFO" "Port synchronization loop stopped."
