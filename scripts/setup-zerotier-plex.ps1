[CmdletBinding()]
param(
  [string]$ZeroTierIp,
  [switch]$Remove
)

$ErrorActionPreference = "Stop"

. "$PSScriptRoot\common.ps1"

Set-Location $Script:RepoRoot

$ListenPort = 32400
$ConnectPort = 32400
$FirewallGroup = "MediaServer Plex ZeroTier"
$StateRoot = Join-Path (Get-MediaServerRoot) "config"
$StatePath = Join-Path $StateRoot "plex-zerotier.json"
$Netsh = Join-Path $env:SystemRoot "System32\netsh.exe"

function Assert-Administrator {
  $Identity = [Security.Principal.WindowsIdentity]::GetCurrent()
  $Principal = New-Object Security.Principal.WindowsPrincipal($Identity)
  if (-not $Principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw "Run this script from an elevated PowerShell window (Run as administrator)."
  }
}

function Get-ZeroTierIPv4 {
  param([string]$RequestedAddress)

  if (-not [string]::IsNullOrWhiteSpace($RequestedAddress)) {
    $Parsed = $null
    if (-not [System.Net.IPAddress]::TryParse($RequestedAddress, [ref]$Parsed) -or
        $Parsed.AddressFamily -ne [System.Net.Sockets.AddressFamily]::InterNetwork) {
      throw "'$RequestedAddress' is not a valid IPv4 address."
    }

    $Assigned = Get-NetIPAddress -AddressFamily IPv4 -IPAddress $RequestedAddress -ErrorAction SilentlyContinue
    if (-not $Assigned) {
      throw "ZeroTier IP $RequestedAddress is not currently assigned to this Windows host. Join/authorize the ZeroTier network first."
    }

    return $RequestedAddress
  }

  $Adapters = @(Get-NetAdapter -ErrorAction Stop | Where-Object {
    $_.Status -eq "Up" -and ($_.Name -match "ZeroTier" -or $_.InterfaceDescription -match "ZeroTier")
  })

  $Addresses = @(
    foreach ($Adapter in $Adapters) {
      Get-NetIPAddress -InterfaceIndex $Adapter.ifIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue |
        Where-Object { $_.IPAddress -notlike "169.254.*" -and $_.IPAddress -ne "127.0.0.1" } |
        Select-Object -ExpandProperty IPAddress
    }
  ) | Sort-Object -Unique

  if ($Addresses.Count -eq 0) {
    throw "No active ZeroTier IPv4 address was found. Install ZeroTier, join the network, and authorize this machine first."
  }

  if ($Addresses.Count -gt 1) {
    throw "Multiple ZeroTier IPv4 addresses were found: $($Addresses -join ', '). Rerun with -ZeroTierIp <address>."
  }

  return $Addresses[0]
}

function Resolve-PlexConnectAddress {
  $EnvValues = Get-MediaServerEnv
  $PlexBindIp = "127.0.0.1"
  if ($EnvValues.ContainsKey("PLEX_BIND_IP") -and -not [string]::IsNullOrWhiteSpace($EnvValues["PLEX_BIND_IP"])) {
    $PlexBindIp = $EnvValues["PLEX_BIND_IP"].Trim()
  }

  $Parsed = $null
  if (-not [System.Net.IPAddress]::TryParse($PlexBindIp, [ref]$Parsed) -or
      $Parsed.AddressFamily -ne [System.Net.Sockets.AddressFamily]::InterNetwork) {
    throw "PLEX_BIND_IP '$PlexBindIp' is not a valid IPv4 address."
  }

  if ($PlexBindIp -eq "0.0.0.0") {
    throw "PLEX_BIND_IP=0.0.0.0 is intentionally unsupported by this private-access helper. Use a concrete loopback or LAN address."
  }

  if ($PlexBindIp -ne "127.0.0.1") {
    $Assigned = Get-NetIPAddress -AddressFamily IPv4 -IPAddress $PlexBindIp -ErrorAction SilentlyContinue
    if (-not $Assigned) {
      throw "PLEX_BIND_IP $PlexBindIp is not currently assigned to this Windows host. Fix .env or the host network before continuing."
    }
  }

  return $PlexBindIp
}

function Remove-PortProxy {
  param([string]$ListenAddress)

  if ([string]::IsNullOrWhiteSpace($ListenAddress)) {
    return
  }

  & $Netsh interface portproxy delete v4tov4 "listenaddress=$ListenAddress" "listenport=$ListenPort" | Out-Null
}

function Remove-FirewallRules {
  Get-NetFirewallRule -Group $FirewallGroup -ErrorAction SilentlyContinue |
    Remove-NetFirewallRule -ErrorAction SilentlyContinue
}

# Tailscale Serve is the single supported private-access plane. Leaving this
# legacy setup path executable would let a routine run create a second private
# listener alongside it, making Plex client routing and incident response
# ambiguous. Retain only the explicit -Remove path below for cleanup of an
# already-existing legacy deployment.
if (-not $Remove) {
  throw "ZeroTier Plex activation is retired. Tailscale Serve is authoritative; use scripts/test-tailscale-access.ps1 to validate it. Run this script only with -Remove to clean up an existing legacy ZeroTier forwarding rule."
}

Assert-Administrator

$PreviousState = $null
if (Test-Path -LiteralPath $StatePath -PathType Leaf) {
  try {
    $PreviousState = Get-Content -LiteralPath $StatePath -Raw | ConvertFrom-Json
  }
  catch {
    Write-Warning "Could not parse existing ZeroTier Plex state at $StatePath; continuing without it."
  }
}

if ($Remove) {
  $AddressToRemove = $ZeroTierIp
  if ([string]::IsNullOrWhiteSpace($AddressToRemove) -and $PreviousState -and $PreviousState.listenAddress) {
    $AddressToRemove = [string]$PreviousState.listenAddress
  }

  if ([string]::IsNullOrWhiteSpace($AddressToRemove)) {
    try {
      $AddressToRemove = Get-ZeroTierIPv4
    }
    catch {
      Write-Warning $_.Exception.Message
    }
  }

  Remove-PortProxy -ListenAddress $AddressToRemove
  Remove-FirewallRules

  if (Test-Path -LiteralPath $StatePath -PathType Leaf) {
    Remove-Item -LiteralPath $StatePath -Force
  }

  Write-Host "ZeroTier Plex private-access forwarding removed."
  exit 0
}

$ConnectAddress = Resolve-PlexConnectAddress
$ResolvedIp = Get-ZeroTierIPv4 -RequestedAddress $ZeroTierIp

if ($PreviousState -and $PreviousState.listenAddress -and [string]$PreviousState.listenAddress -ne $ResolvedIp) {
  Write-Host "Removing stale Plex forwarding from $($PreviousState.listenAddress):$ListenPort..."
  Remove-PortProxy -ListenAddress ([string]$PreviousState.listenAddress)
}

Write-Host "Plex currently listens on ${ConnectAddress}:$ConnectPort."
Write-Host "Configuring private Plex forwarding on ZeroTier address ${ResolvedIp}:$ListenPort..."
Remove-PortProxy -ListenAddress $ResolvedIp
& $Netsh interface portproxy add v4tov4 "listenaddress=$ResolvedIp" "listenport=$ListenPort" "connectaddress=$ConnectAddress" "connectport=$ConnectPort"
if ($LASTEXITCODE -ne 0) {
  throw "netsh failed to create the ZeroTier-to-Plex port proxy."
}

Remove-FirewallRules
New-NetFirewallRule `
  -DisplayName "MediaServer Plex ZeroTier ($ResolvedIp)" `
  -Group $FirewallGroup `
  -Direction Inbound `
  -Action Allow `
  -Protocol TCP `
  -LocalAddress $ResolvedIp `
  -LocalPort $ListenPort `
  -Profile Any | Out-Null

New-Item -ItemType Directory -Path $StateRoot -Force | Out-Null
@{
  listenAddress = $ResolvedIp
  listenPort = $ListenPort
  connectAddress = $ConnectAddress
  connectPort = $ConnectPort
} | ConvertTo-Json | Set-Content -LiteralPath $StatePath -Encoding UTF8

$PlexUp = $false
try {
  $Probe = Test-NetConnection -ComputerName $ConnectAddress -Port $ConnectPort -WarningAction SilentlyContinue
  $PlexUp = [bool]$Probe.TcpTestSucceeded
}
catch {
  $PlexUp = $false
}

Write-Host ""
Write-Host "ZEROTIER PLEX ACCESS READY"
Write-Host "Private URL: http://${ResolvedIp}:$ListenPort/web"
Write-Host "Plex target: http://${ConnectAddress}:$ConnectPort/web"
Write-Host ""
Write-Host "Next in Plex: Settings > Network > Show Advanced > Custom server access URLs"
Write-Host "Add: http://${ResolvedIp}:$ListenPort"
Write-Host "Then restart/reopen the Plex client while it is connected to the same ZeroTier network."

if (-not $PlexUp) {
  Write-Warning "Plex is not currently answering on ${ConnectAddress}:$ConnectPort. Start/restart the media stack before testing remote playback."
}
