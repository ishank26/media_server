[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"

. "$PSScriptRoot\common.ps1"
. "$PSScriptRoot\lib\qbittorrent-api.ps1"
. "$PSScriptRoot\lib\port-sync.ps1"

$Failed = $false

function Assert-Contract {
  param([string]$Name, [scriptblock]$Test)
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

Assert-Contract "PORTFORWARD_JSON_VALID" {
  return ((Get-ForwardedPortFromJson -JsonText '{"port":5914}') -eq 5914)
}

Assert-Contract "PORTFORWARD_JSON_REJECTS_ZERO" {
  try {
    [void](Get-ForwardedPortFromJson -JsonText '{"port":0}')
    return $false
  }
  catch {
    return $true
  }
}

Assert-Contract "PORTFORWARD_JSON_REJECTS_OUT_OF_RANGE" {
  try {
    [void](Get-ForwardedPortFromJson -JsonText '{"port":70000}')
    return $false
  }
  catch {
    return $true
  }
}

Assert-Contract "PORTFORWARD_JSON_REJECTS_INVALID" {
  try {
    [void](Get-ForwardedPortFromJson -JsonText 'not-json')
    return $false
  }
  catch {
    return $true
  }
}

$Policy = Get-QbittorrentSecurityPolicy
Assert-Contract "PORT_SYNC_SECURITY_POLICY_RETAINS_UPNP_OFF" {
  return ($Policy.upnp -eq $false -and $Policy.web_ui_upnp -eq $false -and $Policy.random_port -eq $false)
}

if ($Failed) {
  Write-Host "PORT SYNC CONTRACT TESTS FAILED"
  exit 1
}

Write-Host "ALL PORT SYNC CONTRACT TESTS PASSED"
exit 0
