param(
  [string]$Source = "C:\Users\neo\Downloads\media_server_wireguard-US-FREE-57.conf",
  [switch]$EnablePortForwarding
)

$ErrorActionPreference = "Stop"

. "$PSScriptRoot\common.ps1"

Set-Location $Script:RepoRoot

if (!(Test-Path -LiteralPath $Source)) {
  throw "WireGuard config not found: $Source"
}

$ConfigText = Get-Content -LiteralPath $Source -Raw
foreach ($Required in @("[Interface]", "PrivateKey", "[Peer]", "PublicKey", "Endpoint", "AllowedIPs")) {
  if ($ConfigText -notmatch [regex]::Escape($Required)) {
    throw "WireGuard config is missing required field or section: $Required"
  }
}

$EnvPath = Join-Path $Script:RepoRoot ".env"
if (!(Test-Path -LiteralPath $EnvPath)) {
  Copy-Item -LiteralPath (Join-Path $Script:RepoRoot ".env.example") -Destination $EnvPath
}

$Lines = [System.Collections.Generic.List[string]]::new()
$Lines.AddRange([string[]](Get-Content -LiteralPath $EnvPath))

function Set-EnvLine {
  param(
    [Parameter(Mandatory = $true)]
    [string]$Key,
    [string]$Value
  )

  $Pattern = "^\s*#?\s*$([regex]::Escape($Key))="
  for ($Index = 0; $Index -lt $Lines.Count; $Index++) {
    if ($Lines[$Index] -match $Pattern) {
      $Lines[$Index] = "$Key=$Value"
      return
    }
  }

  $Lines.Add("$Key=$Value")
}

$Root = Get-MediaServerRoot
$WireGuardDir = Join-Path $Root "config\gluetun\wireguard"
$WireGuardDest = Join-Path $WireGuardDir "wg0.conf"

New-Item -ItemType Directory -Force -Path $WireGuardDir | Out-Null

$SanitizedLines = foreach ($Line in Get-Content -LiteralPath $Source) {
  if ($Line -match '^\s*(Address|AllowedIPs|DNS)\s*=\s*(.+)$') {
    $Key = $Matches[1]
    $Values = $Matches[2] -split ',' |
      ForEach-Object { $_.Trim() } |
      Where-Object { $_ -and $_ -notmatch ':' }

    if ($Values.Count -gt 0) {
      "$Key = $($Values -join ', ')"
    }

    continue
  }

  $Line
}

Set-Content -LiteralPath $WireGuardDest -Value $SanitizedLines

Set-EnvLine "MEDIA_SERVER_ROOT" ($Root.Replace("\", "/"))
Set-EnvLine "VPN_SERVICE_PROVIDER" "custom"
Set-EnvLine "VPN_TYPE" "wireguard"
Set-EnvLine "WIREGUARD_PRIVATE_KEY" ""
Set-EnvLine "VPN_PORT_FORWARDING" ($(if ($EnablePortForwarding) { "on" } else { "off" }))
Set-EnvLine "VPN_PORT_FORWARDING_PROVIDER" ($(if ($EnablePortForwarding) { "protonvpn" } else { "" }))
Set-EnvLine "SERVER_COUNTRIES" ""
Set-EnvLine "QBITTORRENT_BIND_IP" "127.0.0.1"
Set-EnvLine "APP_BIND_IP" "127.0.0.1"
Set-EnvLine "JELLYFIN_BIND_IP" "127.0.0.1"
Set-EnvLine "WIREGUARD_CONFIG_MODE" "file"

Set-Content -LiteralPath $EnvPath -Value $Lines

Write-Host "Imported WireGuard config to $WireGuardDest"
Write-Host "Cleared WIREGUARD_PRIVATE_KEY from .env so the imported full profile remains authoritative."
Write-Host "Updated .env for private local bindings. No broad LAN egress exception is configured for Gluetun."
Write-Host "VPN port forwarding is $($(if ($EnablePortForwarding) { "enabled with Proton VPN provider handling" } else { "disabled" }))."
