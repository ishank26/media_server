[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"

. "$PSScriptRoot\common.ps1"

$Docker = Get-DockerCommand
$Failed = $false

function Check {
  param([string]$Name, [scriptblock]$Test)
  try { $Passed = [bool](& $Test) } catch { $Passed = $false }
  if ($Passed) { Write-Host "[PASS] $Name" } else { Write-Host "[FAIL] $Name"; $script:Failed = $true }
}

function Get-Mounts([string]$Container) {
  $Json = @(& $Docker inspect -f '{{json .Mounts}}' $Container 2>$null) | Select-Object -First 1
  if ($LASTEXITCODE -ne 0 -or -not $Json) { throw "Could not inspect $Container mounts" }
  # Windows PowerShell can return a JSON array as one array-valued pipeline
  # object. Enumerate it explicitly so every caller receives mount objects.
  $Decoded = ConvertFrom-Json -InputObject $Json
  foreach ($Mount in $Decoded) {
    Write-Output $Mount
  }
}

function Get-Networks([string]$Container) {
  $Json = @(& $Docker inspect -f '{{json .NetworkSettings.Networks}}' $Container 2>$null) | Select-Object -First 1
  if ($LASTEXITCODE -ne 0 -or -not $Json) { throw "Could not inspect $Container networks" }
  $Obj = $Json | ConvertFrom-Json
  return @($Obj.PSObject.Properties.Name)
}

Check "HOMEPAGE_NO_DOCKER_SOCKET" {
  $Mounts = Get-Mounts "homepage"
  return -not [bool]($Mounts | Where-Object { $_.Destination -eq '/var/run/docker.sock' })
}

Check "HOMEPAGE_MEDIA_DATA_READ_ONLY" {
  $Mount = (Get-Mounts "homepage" | Where-Object { $_.Destination -eq '/media-data' } | Select-Object -First 1)
  return ($null -ne $Mount -and -not [bool]$Mount.RW)
}

Check "HOMEPAGE_SECRETS_READ_ONLY" {
  $Mount = (Get-Mounts "homepage" | Where-Object { $_.Destination -eq '/run/media-server-secrets/homepage' } | Select-Object -First 1)
  return ($null -ne $Mount -and -not [bool]$Mount.RW)
}

Check "HOMEPAGE_NO_DOWNLOAD_OR_LIBRARY_WRITE_MOUNTS" {
  $Mounts = Get-Mounts "homepage"
  $Bad = @($Mounts | Where-Object {
    [bool]$_.RW -and ($_.Destination -like '/data/downloads*' -or $_.Destination -like '/data/media*')
  })
  return ($Bad.Count -eq 0)
}

Check "UPTIME_KUMA_NO_DOCKER_SOCKET" {
  $Mounts = Get-Mounts "uptime-kuma"
  return -not [bool]($Mounts | Where-Object { $_.Destination -eq '/var/run/docker.sock' })
}

Check "UPTIME_KUMA_ONLY_APP_DATA_MOUNT" {
  $Mounts = @(Get-Mounts "uptime-kuma")
  return ($Mounts.Count -eq 1 -and $Mounts[0].Destination -eq '/app/data')
}

Check "MONITORING_NETWORK_REACHABILITY_IS_EXPLICIT" {
  $RequiredSuffixes = @('monitoring_net','download_control','arr_control','usenet_control','book_usenet','jellyfin_net','plex_net')
  foreach ($Container in @('homepage','uptime-kuma')) {
    $Networks = @(Get-Networks $Container)
    foreach ($Suffix in $RequiredSuffixes) {
      if (-not [bool]($Networks | Where-Object { $_ -match "(^|_)$([regex]::Escape($Suffix))$" })) { return $false }
    }
  }
  return $true
}

if ($Failed) {
  Write-Host "MONITORING CONTAINMENT TESTS FAILED"
  exit 1
}

Write-Host "ALL MONITORING CONTAINMENT TESTS PASSED"
exit 0
