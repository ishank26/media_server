[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"

. "$PSScriptRoot\lib\qbittorrent-api.ps1"

function Assert-Equal {
  param(
    [Parameter(Mandatory = $true)]$Actual,
    [Parameter(Mandatory = $true)]$Expected,
    [Parameter(Mandatory = $true)][string]$Name
  )

  $ActualText = @($Actual) -join ','
  $ExpectedText = @($Expected) -join ','
  if ($ActualText -ne $ExpectedText) {
    throw "$Name expected '$ExpectedText' but was '$ActualText'."
  }
  Write-Host "[PASS] $Name"
}

try {
  $GuardTag = "media-server-low-storage-guard"
  $Torrents = @(
    [pscustomobject]@{ hash = 'active-incomplete'; progress = 0.50; state = 'downloading'; tags = '' },
    [pscustomobject]@{ hash = 'completed-seeding'; progress = 1.00; state = 'uploading'; tags = $GuardTag },
    [pscustomobject]@{ hash = 'completed-stalled-seeding'; progress = 1.00; state = 'stalledUP'; tags = $GuardTag },
    [pscustomobject]@{ hash = 'already-stopped'; progress = 0.25; state = 'stoppedDL'; tags = $GuardTag },
    [pscustomobject]@{ hash = 'already-paused'; progress = 0.25; state = 'pausedDL'; tags = '' },
    [pscustomobject]@{ hash = 'failed-incomplete'; progress = 0.25; state = 'error'; tags = '' }
  )

  $LowStorage = Get-QbittorrentStorageGuardTransition -Torrents $Torrents -Mode LowStorage -GuardTag $GuardTag
  Assert-Equal -Actual $LowStorage.Actions -Expected @('addTags', 'stop') -Name 'QBIT_LOW_STORAGE_USES_STOP'
  Assert-Equal -Actual $LowStorage.Hashes -Expected @('active-incomplete') -Name 'QBIT_LOW_STORAGE_STOPS_ONLY_ACTIVE_INCOMPLETE'

  $Recovery = Get-QbittorrentStorageGuardTransition -Torrents $Torrents -Mode Recovery -GuardTag $GuardTag
  Assert-Equal -Actual $Recovery.Actions -Expected @('start', 'removeTags') -Name 'QBIT_RECOVERY_USES_START'
  Assert-Equal -Actual $Recovery.Hashes -Expected @('already-stopped') -Name 'QBIT_RECOVERY_STARTS_ONLY_GUARD_TAGGED_INCOMPLETE'
  Write-Host '[PASS] QBIT_COMPLETED_AND_SEEDING_TORRENTS_NEVER_SELECTED'

  Write-Host 'ALL QBITTORRENT STORAGE GUARD TRANSITION CHECKS PASSED'
  exit 0
}
catch {
  Write-Error "qBittorrent storage guard transition test failed: $($_.Exception.Message)"
  exit 1
}
