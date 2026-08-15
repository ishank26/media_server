Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$Script:PortSyncProbeImage = "curlimages/curl:8.12.1"

function Test-PortForwardingEnabled {
  $Values = Get-MediaServerEnv
  return ($Values.ContainsKey("VPN_PORT_FORWARDING") -and $Values["VPN_PORT_FORWARDING"].Trim().ToLowerInvariant() -eq "on")
}

function Get-ForwardedPortFromJson {
  param([Parameter(Mandatory = $true)][string]$JsonText)

  try {
    $Payload = $JsonText | ConvertFrom-Json
  }
  catch {
    throw "Gluetun port-forward response was not valid JSON."
  }

  $Port = 0
  if (-not [int]::TryParse([string]$Payload.port, [ref]$Port) -or $Port -lt 1 -or $Port -gt 65535) {
    throw "Gluetun port-forward response did not contain a valid forwarded port."
  }
  return $Port
}

function Get-GluetunForwardedPort {
  $Docker = Get-DockerCommand
  $SecretRoot = Join-Path (Get-MediaServerSecretsRoot) "gluetun"
  $CurlConfig = Join-Path $SecretRoot "port-sync-curl.conf"
  if (-not (Test-Path -LiteralPath $CurlConfig -PathType Leaf)) {
    throw "Port-sync control credential is missing. Run scripts/setup-port-sync-auth.ps1 before enabling synchronization."
  }

  $Mount = "type=bind,source=$SecretRoot,target=/run/media-server-secrets/gluetun,readonly"
  $Output = @(& $Docker run --rm --network container:gluetun --mount $Mount $Script:PortSyncProbeImage --config /run/media-server-secrets/gluetun/port-sync-curl.conf -fsS --connect-timeout 3 --max-time 8 http://127.0.0.1:8000/v1/portforward 2>&1)
  if ($LASTEXITCODE -ne 0) {
    throw "Authenticated Gluetun port-forward lookup failed."
  }

  return Get-ForwardedPortFromJson -JsonText ($Output -join "`n")
}

function Invoke-QbittorrentPortSync {
  param(
    [PSCredential]$Credential,
    [string]$CredentialPath,
    [string]$BaseUri = "http://127.0.0.1:8080",
    [string]$InterfaceName = "tun0"
  )

  if (-not (Test-PortForwardingEnabled)) {
    Write-Host "Port forwarding is disabled; qBittorrent listen port was not modified."
    return [pscustomobject]@{ enabled = $false; changed = $false; port = $null }
  }

  $ForwardedPort = Get-GluetunForwardedPort
  $ResolvedCredential = Resolve-QbittorrentCredential -Credential $Credential -CredentialPath $CredentialPath
  Assert-QbittorrentRuntimeReady -InterfaceName $InterfaceName
  $Session = Connect-QbittorrentWebApi -Credential $ResolvedCredential -BaseUri $BaseUri
  $Preferences = Get-QbittorrentPreferences -Session $Session -BaseUri $BaseUri
  $Policy = Get-QbittorrentSecurityPolicy -InterfaceName $InterfaceName
  Assert-QbittorrentPolicySupported -Preferences $Preferences -Policy $Policy

  $PolicyDrift = @(Get-QbittorrentPolicyDrift -Preferences $Preferences -Policy $Policy)
  if ($PolicyDrift.Count -gt 0) {
    throw "Refusing port synchronization while qBittorrent security policy is drifted: $($PolicyDrift.Key -join ', '). Run harden-qbittorrent.ps1 first."
  }

  if (@($Preferences.PSObject.Properties.Name) -notcontains "listen_port") {
    throw "qBittorrent does not expose the required listen_port preference."
  }

  $CurrentPort = [int]$Preferences.listen_port
  if ($CurrentPort -eq $ForwardedPort) {
    Write-Host "qBittorrent listen port already matches the current VPN forwarded port."
    return [pscustomobject]@{ enabled = $true; changed = $false; port = $ForwardedPort }
  }

  Set-QbittorrentPreferences -Session $Session -Preferences @{ listen_port = $ForwardedPort } -BaseUri $BaseUri
  $After = Get-QbittorrentPreferences -Session $Session -BaseUri $BaseUri
  if ([int]$After.listen_port -ne $ForwardedPort) {
    throw "qBittorrent listen_port did not converge to the VPN forwarded port."
  }

  $RemainingPolicyDrift = @(Get-QbittorrentPolicyDrift -Preferences $After -Policy $Policy)
  if ($RemainingPolicyDrift.Count -gt 0) {
    throw "qBittorrent security policy drifted during port synchronization: $($RemainingPolicyDrift.Key -join ', ')"
  }

  Write-Host "Synchronized qBittorrent listen port to the current VPN forwarded port."
  return [pscustomobject]@{ enabled = $true; changed = $true; port = $ForwardedPort }
}
