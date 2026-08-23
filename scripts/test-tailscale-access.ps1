[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"

. "$PSScriptRoot\common.ps1"

$Failed = $false

function Check {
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

$Tailscale = Get-Command tailscale -ErrorAction SilentlyContinue
if (-not $Tailscale) {
  Write-Error "Tailscale CLI was not found. Install Tailscale and join the intended tailnet first."
  exit 1
}

try {
  $Status = (& $Tailscale.Source status --json | ConvertFrom-Json)
  $Serve = (& $Tailscale.Source serve status --json | ConvertFrom-Json)
  $TailnetIp = ((& $Tailscale.Source ip -4 | Select-Object -First 1) | Out-String).Trim()
}
catch {
  Write-Error "Could not read Tailscale status or Serve configuration."
  exit 1
}

$EnvValues = Get-MediaServerEnv
$PlexBindIp = if ($EnvValues.ContainsKey("PLEX_BIND_IP") -and -not [string]::IsNullOrWhiteSpace($EnvValues["PLEX_BIND_IP"])) {
  $EnvValues["PLEX_BIND_IP"].Trim()
}
else {
  "127.0.0.1"
}
$ExpectedPlexTarget = "${PlexBindIp}:32400"
$DnsName = ([string]$Status.Self.DNSName).TrimEnd('.')
$ServeHost = "{0}:443" -f $DnsName

Check "TAILSCALE_RUNNING" {
  return ($Status.BackendState -eq "Running" -and [bool]$Status.Self.Online)
}

Check "SEERR_HTTPS_SERVE_CONFIGURED" {
  $WebProperty = $Serve.Web.PSObject.Properties[$ServeHost]
  if (-not $WebProperty) {
    return $false
  }
  $RootHandler = $WebProperty.Value.Handlers.PSObject.Properties["/"]
  return ($RootHandler -and $RootHandler.Value.Proxy -eq "http://localhost:5055")
}

Check "PLEX_TAILNET_TCP_FORWARD_CONFIGURED" {
  $TcpProperty = $Serve.TCP.PSObject.Properties["32400"]
  return ($TcpProperty -and $TcpProperty.Value.TCPForward -eq $ExpectedPlexTarget)
}

Check "PLEX_TAILNET_TCP_RESPONDS" {
  if ([string]::IsNullOrWhiteSpace($TailnetIp)) {
    return $false
  }
  $Response = Invoke-WebRequest -Uri "http://${TailnetIp}:32400/identity" -UseBasicParsing -TimeoutSec 10
  return ($Response.StatusCode -eq 200)
}

if ($Failed) {
  Write-Host "TAILSCALE ACCESS TESTS FAILED"
  exit 1
}

Write-Host "ALL TAILSCALE ACCESS TESTS PASSED"
exit 0
