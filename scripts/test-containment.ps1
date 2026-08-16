[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"

. "$PSScriptRoot\common.ps1"

$Docker = Get-DockerCommand
$Failed = $false

function Invoke-ContainmentCheck {
  param(
    [Parameter(Mandatory = $true)][string]$Name,
    [Parameter(Mandatory = $true)][scriptblock]$Test
  )

  try {
    $Passed = [bool](& $Test)
  }
  catch {
    $Passed = $false
  }

  if ($Passed) {
    Write-Host "[PASS] $Name"
  }
  else {
    Write-Host "[FAIL] $Name"
    $script:Failed = $true
  }
}

Invoke-ContainmentCheck "QBIT_DOWNLOADS_RW" {
  & $Docker exec qbittorrent sh -c 'touch /data/downloads/.containment-test && rm -f /data/downloads/.containment-test' 2>$null
  return ($LASTEXITCODE -eq 0)
}

Invoke-ContainmentCheck "QBIT_FINAL_MEDIA_ABSENT" {
  & $Docker exec qbittorrent sh -c 'test ! -e /data/media' 2>$null
  return ($LASTEXITCODE -eq 0)
}

Invoke-ContainmentCheck "SAB_DOWNLOADS_RW" {
  & $Docker exec sabnzbd sh -c 'touch /data/downloads/.containment-test && rm -f /data/downloads/.containment-test' 2>$null
  return ($LASTEXITCODE -eq 0)
}

Invoke-ContainmentCheck "SAB_FINAL_MEDIA_ABSENT" {
  & $Docker exec sabnzbd sh -c 'test ! -e /data/media' 2>$null
  return ($LASTEXITCODE -eq 0)
}

Invoke-ContainmentCheck "JELLYFIN_MEDIA_READ_ONLY" {
  & $Docker exec jellyfin sh -c 'touch /data/media/movies/.containment-write-test >/dev/null 2>&1' 2>$null
  $WriteSucceeded = ($LASTEXITCODE -eq 0)
  if ($WriteSucceeded) {
    & $Docker exec jellyfin sh -c 'rm -f /data/media/movies/.containment-write-test' 2>$null | Out-Null
  }
  return (-not $WriteSucceeded)
}

Invoke-ContainmentCheck "PLEX_MEDIA_READ_ONLY" {
  & $Docker exec plex sh -c 'touch /data/media/movies/.containment-write-test >/dev/null 2>&1' 2>$null
  $WriteSucceeded = ($LASTEXITCODE -eq 0)
  if ($WriteSucceeded) {
    & $Docker exec plex sh -c 'rm -f /data/media/movies/.containment-write-test' 2>$null | Out-Null
  }
  return (-not $WriteSucceeded)
}

Invoke-ContainmentCheck "RADARR_CAN_RESOLVE_GLUETUN" {
  & $Docker exec radarr getent hosts gluetun 2>$null | Out-Null
  return ($LASTEXITCODE -eq 0)
}

Invoke-ContainmentCheck "SONARR_CAN_RESOLVE_GLUETUN" {
  & $Docker exec sonarr getent hosts gluetun 2>$null | Out-Null
  return ($LASTEXITCODE -eq 0)
}

Invoke-ContainmentCheck "RADARR_CAN_RESOLVE_SABNZBD" {
  & $Docker exec radarr getent hosts sabnzbd 2>$null | Out-Null
  return ($LASTEXITCODE -eq 0)
}

Invoke-ContainmentCheck "SONARR_CAN_RESOLVE_SABNZBD" {
  & $Docker exec sonarr getent hosts sabnzbd 2>$null | Out-Null
  return ($LASTEXITCODE -eq 0)
}

Invoke-ContainmentCheck "PROWLARR_CAN_RESOLVE_ARR" {
  & $Docker exec prowlarr getent hosts radarr 2>$null | Out-Null
  $RadarrOk = ($LASTEXITCODE -eq 0)
  & $Docker exec prowlarr getent hosts sonarr 2>$null | Out-Null
  $SonarrOk = ($LASTEXITCODE -eq 0)
  return ($RadarrOk -and $SonarrOk)
}

Invoke-ContainmentCheck "PROWLARR_CANNOT_RESOLVE_GLUETUN" {
  & $Docker exec prowlarr getent hosts gluetun 2>$null | Out-Null
  return ($LASTEXITCODE -ne 0)
}

Invoke-ContainmentCheck "PROWLARR_CANNOT_RESOLVE_SABNZBD" {
  & $Docker exec prowlarr getent hosts sabnzbd 2>$null | Out-Null
  return ($LASTEXITCODE -ne 0)
}

Invoke-ContainmentCheck "SEERR_CAN_RESOLVE_REQUIRED_APPS" {
  & $Docker exec seerr getent hosts jellyfin 2>$null | Out-Null
  $JellyfinOk = ($LASTEXITCODE -eq 0)
  & $Docker exec seerr getent hosts radarr 2>$null | Out-Null
  $RadarrOk = ($LASTEXITCODE -eq 0)
  & $Docker exec seerr getent hosts sonarr 2>$null | Out-Null
  $SonarrOk = ($LASTEXITCODE -eq 0)
  return ($JellyfinOk -and $RadarrOk -and $SonarrOk)
}

Invoke-ContainmentCheck "SEERR_CANNOT_RESOLVE_GLUETUN" {
  & $Docker exec seerr getent hosts gluetun 2>$null | Out-Null
  return ($LASTEXITCODE -ne 0)
}

Invoke-ContainmentCheck "SEERR_CANNOT_RESOLVE_SABNZBD" {
  & $Docker exec seerr getent hosts sabnzbd 2>$null | Out-Null
  return ($LASTEXITCODE -ne 0)
}

Invoke-ContainmentCheck "SEERR_CANNOT_RESOLVE_PLEX" {
  & $Docker exec seerr getent hosts plex 2>$null | Out-Null
  return ($LASTEXITCODE -ne 0)
}

Invoke-ContainmentCheck "SEERR_PLEX_CAN_RESOLVE_REQUIRED_APPS" {
  & $Docker exec seerr-plex getent hosts plex 2>$null | Out-Null
  $PlexOk = ($LASTEXITCODE -eq 0)
  & $Docker exec seerr-plex getent hosts radarr 2>$null | Out-Null
  $RadarrOk = ($LASTEXITCODE -eq 0)
  & $Docker exec seerr-plex getent hosts sonarr 2>$null | Out-Null
  $SonarrOk = ($LASTEXITCODE -eq 0)
  return ($PlexOk -and $RadarrOk -and $SonarrOk)
}

Invoke-ContainmentCheck "SEERR_PLEX_CANNOT_RESOLVE_DOWNLOAD_CLIENTS" {
  & $Docker exec seerr-plex getent hosts gluetun 2>$null | Out-Null
  $GluetunVisible = ($LASTEXITCODE -eq 0)
  & $Docker exec seerr-plex getent hosts sabnzbd 2>$null | Out-Null
  $SabVisible = ($LASTEXITCODE -eq 0)
  return (-not $GluetunVisible -and -not $SabVisible)
}

Invoke-ContainmentCheck "SEERR_PLEX_CANNOT_RESOLVE_JELLYFIN" {
  & $Docker exec seerr-plex getent hosts jellyfin 2>$null | Out-Null
  return ($LASTEXITCODE -ne 0)
}

Invoke-ContainmentCheck "PLEX_ISOLATED_FROM_ARR_AND_DOWNLOADS" {
  & $Docker exec plex getent hosts radarr 2>$null | Out-Null
  $RadarrVisible = ($LASTEXITCODE -eq 0)
  & $Docker exec plex getent hosts sonarr 2>$null | Out-Null
  $SonarrVisible = ($LASTEXITCODE -eq 0)
  & $Docker exec plex getent hosts gluetun 2>$null | Out-Null
  $GluetunVisible = ($LASTEXITCODE -eq 0)
  & $Docker exec plex getent hosts sabnzbd 2>$null | Out-Null
  $SabVisible = ($LASTEXITCODE -eq 0)
  return (-not $RadarrVisible -and -not $SonarrVisible -and -not $GluetunVisible -and -not $SabVisible)
}

Invoke-ContainmentCheck "JELLYFIN_ISOLATED_FROM_ARR" {
  & $Docker exec jellyfin getent hosts radarr 2>$null | Out-Null
  $RadarrVisible = ($LASTEXITCODE -eq 0)
  & $Docker exec jellyfin getent hosts sonarr 2>$null | Out-Null
  $SonarrVisible = ($LASTEXITCODE -eq 0)
  return (-not $RadarrVisible -and -not $SonarrVisible)
}

if ($Failed) {
  Write-Host "CONTAINMENT TESTS FAILED"
  exit 1
}

Write-Host "ALL CONTAINMENT TESTS PASSED"
exit 0
