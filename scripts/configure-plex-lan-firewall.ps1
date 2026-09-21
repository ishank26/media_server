[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"

. "$PSScriptRoot\common.ps1"

$Principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $Principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
  throw "This script must be run from an elevated PowerShell session."
}

$PlexBindIp = (Get-MediaServerEnv)["PLEX_BIND_IP"]
if ([string]::IsNullOrWhiteSpace($PlexBindIp)) {
  throw "PLEX_BIND_IP is not configured."
}
if ($PlexBindIp -eq "0.0.0.0") {
  throw "Refusing to create a firewall rule for wildcard address 0.0.0.0. Configure a concrete LAN address."
}

$Address = Get-NetIPAddress -AddressFamily IPv4 -IPAddress $PlexBindIp -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $Address) {
  throw "PLEX_BIND_IP $PlexBindIp is not assigned to this host."
}

$Profile = Get-NetConnectionProfile -InterfaceIndex $Address.InterfaceIndex -ErrorAction Stop
if ($Profile.NetworkCategory -ne "Private") {
  throw "The interface for PLEX_BIND_IP $PlexBindIp is '$($Profile.NetworkCategory)', not Private. Refusing to expose Plex discovery on it."
}

$TcpRuleName = "Media Server Plex LAN TCP"
$DiscoveryRuleName = "Media Server Plex LAN Discovery"

Get-NetFirewallRule -DisplayName $TcpRuleName -ErrorAction SilentlyContinue | Remove-NetFirewallRule
Get-NetFirewallRule -DisplayName $DiscoveryRuleName -ErrorAction SilentlyContinue | Remove-NetFirewallRule

New-NetFirewallRule `
  -DisplayName $TcpRuleName `
  -Description "Allow the Docker Plex web/API port from the directly connected private LAN only." `
  -Direction Inbound `
  -Action Allow `
  -Profile Private `
  -Protocol TCP `
  -LocalAddress $PlexBindIp `
  -LocalPort 32400 `
  -RemoteAddress LocalSubnet | Out-Null

New-NetFirewallRule `
  -DisplayName $DiscoveryRuleName `
  -Description "Allow Plex GDM discovery for the Docker Plex server from the directly connected private LAN only." `
  -Direction Inbound `
  -Action Allow `
  -Profile Private `
  -Protocol UDP `
  -LocalAddress $PlexBindIp `
  -LocalPort 32410,32412,32413,32414 `
  -RemoteAddress LocalSubnet | Out-Null

Write-Host "Plex LAN firewall rules configured for $PlexBindIp on the Private profile."
