[CmdletBinding()]
param(
  [switch]$SkipPrivacyVerification
)

$ErrorActionPreference = "Stop"

. "$PSScriptRoot\common.ps1"

Set-Location $Script:RepoRoot

function Fail-PrivacyStart {
  param([Parameter(Mandatory = $true)][string]$Message)
  Write-Host ""
  Write-Host "PRIVACY VERIFICATION FAILED. DO NOT START DOWNLOADS."
  Write-Error $Message
  exit 1
}

function Wait-ContainerHealth {
  param(
    [Parameter(Mandatory = $true)][string]$ContainerName,
    [int]$TimeoutSec = 240
  )

  $Deadline = (Get-Date).AddSeconds($TimeoutSec)
  do {
    $InspectOutput = @(& $Docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' $ContainerName 2>$null)
    $InspectExit = $LASTEXITCODE
    $Health = $InspectOutput | Select-Object -First 1
    if ($InspectExit -eq 0 -and $Health -and $Health.Trim() -eq "healthy") {
      return $true
    }
    Start-Sleep -Seconds 2
  } while ((Get-Date) -lt $Deadline)
  return $false
}

function Test-TcpPort {
  param([string]$HostName, [int]$Port)
  $Client = New-Object System.Net.Sockets.TcpClient
  try {
    $Async = $Client.BeginConnect($HostName, $Port, $null, $null)
    if (-not $Async.AsyncWaitHandle.WaitOne(1000, $false)) {
      return $false
    }
    $Client.EndConnect($Async)
    return $true
  }
  catch {
    return $false
  }
  finally {
    $Client.Dispose()
  }
}

function Wait-TcpPort {
  param([string]$HostName, [int]$Port, [int]$TimeoutSec = 90)
  $Deadline = (Get-Date).AddSeconds($TimeoutSec)
  do {
    if (Test-TcpPort -HostName $HostName -Port $Port) {
      return $true
    }
    Start-Sleep -Seconds 2
  } while ((Get-Date) -lt $Deadline)
  return $false
}

function Invoke-RepositoryPowerShell {
  param([Parameter(Mandatory = $true)][string]$ScriptPath)

  $Executable = $null
  foreach ($Candidate in @(
    (Join-Path $PSHOME "powershell.exe"),
    (Join-Path $PSHOME "pwsh.exe")
  )) {
    if (Test-Path -LiteralPath $Candidate) {
      $Executable = $Candidate
      break
    }
  }
  if (-not $Executable) {
    throw "Could not locate a PowerShell executable under PSHOME."
  }

  & $Executable -NoProfile -ExecutionPolicy Bypass -File $ScriptPath | Out-Host
  $ChildExit = $LASTEXITCODE
  return [int]$ChildExit
}

if ($SkipPrivacyVerification) {
  Write-Host "WARNING: UNSAFE DIAGNOSTIC MODE"
  Write-Host "Privacy verification will be skipped after qBittorrent policy enforcement. Do not use this as the normal startup path."
}

if (!(Test-Path -LiteralPath ".env" -PathType Leaf)) {
  throw ".env not found. Run .\scripts\import-wireguard-config.ps1 or copy .env.example to .env first."
}

$EnvValues = Get-MediaServerEnv
$Root = Get-MediaServerRoot
if ($EnvValues["VPN_SERVICE_PROVIDER"] -eq "custom" -and $EnvValues["WIREGUARD_CONFIG_MODE"] -eq "file") {
  $WireGuardPath = Join-Path $Root "config\gluetun\wireguard\wg0.conf"
  if (-not (Test-Path -LiteralPath $WireGuardPath -PathType Leaf)) {
    throw "Required WireGuard profile not found at $WireGuardPath. Import a dedicated test/profile before starting."
  }
}

$PortForwardingEnabled = $EnvValues.ContainsKey("VPN_PORT_FORWARDING") -and $EnvValues["VPN_PORT_FORWARDING"].Trim().ToLowerInvariant() -eq "on"
$PortSyncAuthNeedsReload = $false
if ($PortForwardingEnabled) {
  $GluetunSecretRoot = Join-Path (Get-MediaServerSecretsRoot) "gluetun"
  $PortSyncKeyPath = Join-Path $GluetunSecretRoot "port-sync-api-key"
  $PortSyncCurlPath = Join-Path $GluetunSecretRoot "port-sync-curl.conf"
  $ControlAuthPath = Join-Path $GluetunSecretRoot "control-auth.toml"

  $PortSyncAuthNeedsReload = (-not (Test-Path -LiteralPath $PortSyncKeyPath -PathType Leaf)) -or
    (-not (Test-Path -LiteralPath $PortSyncCurlPath -PathType Leaf)) -or
    (-not (Test-Path -LiteralPath $ControlAuthPath -PathType Leaf))

  if (-not $PortSyncAuthNeedsReload) {
    $PortSyncKey = (Get-Content -LiteralPath $PortSyncKeyPath -Raw).Trim()
    $ControlAuthText = Get-Content -LiteralPath $ControlAuthPath -Raw
    $ExpectedKeyLine = "apikey = `"$PortSyncKey`""
    if ($ControlAuthText -notmatch '(?m)^name\s*=\s*"port-sync"\s*$' -or $ControlAuthText -notmatch [regex]::Escape($ExpectedKeyLine)) {
      $PortSyncAuthNeedsReload = $true
    }
    $PortSyncKey = $null
  }

  Write-Host "Port forwarding is enabled; ensuring a separate least-privilege Gluetun port-sync role exists..."
  & "$PSScriptRoot\setup-port-sync-auth.ps1"
}
else {
  $ControlAuthPath = Join-Path (Get-MediaServerSecretsRoot) "gluetun\control-auth.toml"
  $ControlCurlPath = Join-Path (Get-MediaServerSecretsRoot) "gluetun\privacy-test-curl.conf"
  if (-not (Test-Path -LiteralPath $ControlAuthPath -PathType Leaf) -or -not (Test-Path -LiteralPath $ControlCurlPath -PathType Leaf)) {
    Write-Host "Creating local least-privilege Gluetun privacy-test control credentials..."
    & "$PSScriptRoot\setup-gluetun-control-auth.ps1"
  }
}

$Docker = Get-DockerCommand
Write-Host "Validating Docker Compose configuration..."
& $Docker compose config | Out-Null
if ($LASTEXITCODE -ne 0) {
  throw "docker compose config failed."
}

# The Docker Plex instance is authoritative for this stack. A separately
# installed Windows Plex server can reclaim port 32400 and advertise a second
# server after login or an updater restart, causing LAN clients to use Relay.
if ([System.Environment]::OSVersion.Platform -eq [System.PlatformID]::Win32NT) {
  $NativePlexProcesses = @(Get-Process -ErrorAction SilentlyContinue | Where-Object {
    $_.ProcessName -in @("Plex Media Server", "PlexScriptHost", "Plex Tuner Service") -and
    $_.Path -and $_.Path.StartsWith((Join-Path $env:ProgramFiles "Plex"), [System.StringComparison]::OrdinalIgnoreCase)
  })
  if ($NativePlexProcesses.Count -gt 0) {
    Write-Host "Stopping competing native Windows Plex process(es)..."
    $NativePlexProcesses | Stop-Process -Force
  }

  $PlexBindIp = $EnvValues["PLEX_BIND_IP"]
  if ($PlexBindIp -and $PlexBindIp -notin @("127.0.0.1", "0.0.0.0")) {
    $PlexAddress = Get-NetIPAddress -AddressFamily IPv4 -IPAddress $PlexBindIp -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($PlexAddress) {
      $PlexProfile = Get-NetConnectionProfile -InterfaceIndex $PlexAddress.InterfaceIndex -ErrorAction SilentlyContinue
      $PlexFirewallRules = @(Get-NetFirewallRule -Enabled True -ErrorAction SilentlyContinue | Where-Object {
        $_.DisplayName -in @("Media Server Plex LAN TCP", "Media Server Plex LAN Discovery") -and $_.Profile -match "Private"
      })
      if ($PlexProfile.NetworkCategory -eq "Private" -and $PlexFirewallRules.Count -lt 2) {
        Write-Warning "Plex is bound to a Private network without the scoped LAN firewall rules. Run scripts/configure-plex-lan-firewall.ps1 from an elevated PowerShell session."
      }
    }
  }
}

if ($PortForwardingEnabled -and $PortSyncAuthNeedsReload) {
  Write-Host "Port-sync authorization changed; recreating Gluetun/qBittorrent so Gluetun reloads the control policy..."
  & $Docker compose up -d --force-recreate gluetun qbittorrent
  if ($LASTEXITCODE -ne 0) {
    throw "docker compose failed while recreating Gluetun/qBittorrent for the updated control policy."
  }
}

Write-Host "Starting containers..."
& $Docker compose up -d
if ($LASTEXITCODE -ne 0) {
  throw "docker compose up failed."
}

Write-Host "Waiting for Gluetun health..."
if (-not (Wait-ContainerHealth -ContainerName "gluetun" -TimeoutSec 240)) {
  Fail-PrivacyStart "Gluetun did not reach Docker healthy state within 240 seconds. Containers were left running for diagnosis."
}

$QbitPort = 8080
if ($EnvValues.ContainsKey("QBITTORRENT_WEBUI_PORT") -and $EnvValues["QBITTORRENT_WEBUI_PORT"] -match '^\d+$') {
  $QbitPort = [int]$EnvValues["QBITTORRENT_WEBUI_PORT"]
}
Write-Host "Waiting for qBittorrent Web API port..."
if (-not (Wait-TcpPort -HostName "127.0.0.1" -Port $QbitPort -TimeoutSec 90)) {
  Fail-PrivacyStart "qBittorrent Web API did not become reachable. Containers were left running for diagnosis."
}

$CredentialPath = Join-Path (Get-MediaServerSecretsRoot) "qbittorrent\credential.xml"
if (-not (Test-Path -LiteralPath $CredentialPath -PathType Leaf)) {
  Write-Host "qBittorrent is running but its protected automation credential has not been created yet."
  Write-Host "Read/change the temporary WebUI credential, then run .\scripts\save-qbittorrent-credential.ps1 and rerun start.ps1."
  Fail-PrivacyStart "Protected qBittorrent credential is required before the stack can be declared ready."
}

Write-Host "Enforcing qBittorrent security policy..."
$HardenExit = Invoke-RepositoryPowerShell -ScriptPath (Join-Path $PSScriptRoot "harden-qbittorrent.ps1")
if ($HardenExit -ne 0) {
  Fail-PrivacyStart "qBittorrent security policy enforcement failed. Containers were left running for diagnosis."
}

Write-Host "Enforcing qBittorrent low-storage admission policy..."
$QbitStorageGuardExit = Invoke-RepositoryPowerShell -ScriptPath (Join-Path $PSScriptRoot "enforce-qbittorrent-storage-guard.ps1")
if ($QbitStorageGuardExit -ne 0) {
  Fail-PrivacyStart "qBittorrent low-storage admission policy enforcement failed. Containers were left running for diagnosis."
}

if ($SkipPrivacyVerification) {
  Write-Host ""
  Write-Host "WARNING: UNSAFE DIAGNOSTIC MODE"
  Write-Host "The full privacy/kill-switch suite was NOT run. The stack is not privacy-gated for downloads."
  if ($PortForwardingEnabled) {
    Write-Host "Optional port synchronization was NOT started in unsafe diagnostic mode."
  }
}
else {
  Write-Host "Running authoritative privacy/kill-switch verification..."
  $VerifyExit = Invoke-RepositoryPowerShell -ScriptPath (Join-Path $PSScriptRoot "verify-privacy.ps1")
  if ($VerifyExit -ne 0) {
    Fail-PrivacyStart "Authoritative privacy verification failed. Containers were left running for diagnosis."
  }

  if ($PortForwardingEnabled) {
    Write-Host "Synchronizing the authenticated Gluetun forwarded port into qBittorrent..."
    $PortSyncExit = Invoke-RepositoryPowerShell -ScriptPath (Join-Path $PSScriptRoot "sync-qbittorrent-port.ps1")
    if ($PortSyncExit -ne 0) {
      Fail-PrivacyStart "Port forwarding is enabled but qBittorrent port synchronization failed. Containers were left running for diagnosis."
    }

    $PortLoopExit = Invoke-RepositoryPowerShell -ScriptPath (Join-Path $PSScriptRoot "start-port-sync.ps1")
    if ($PortLoopExit -ne 0) {
      Fail-PrivacyStart "Port forwarding is enabled but the bounded background reconciliation loop could not start."
    }
  }

  Write-Host ""
  Write-Host "PRIVACY GATE PASSED"
}

Write-Host "Enforcing Plex library-scan and private-access policy..."
$PlexPolicyExit = Invoke-RepositoryPowerShell -ScriptPath (Join-Path $PSScriptRoot "harden-plex-policy.ps1")
if ($PlexPolicyExit -ne 0) {
  throw "Plex library-scan and private-access policy enforcement failed. Containers were left running for diagnosis."
}

Write-Host "Validating Plex LAN and account connectivity..."
$PlexConnectivityExit = Invoke-RepositoryPowerShell -ScriptPath (Join-Path $PSScriptRoot "repair-plex-connectivity.ps1")
if ($PlexConnectivityExit -eq 1) {
  Write-Error "Plex connectivity validation failed. Run .\scripts\repair-plex-connectivity.ps1 -Repair (elevated if firewall repair is requested)."
  exit 1
}
if ($PlexConnectivityExit -eq 2) {
  Write-Warning "Plex connectivity is available but degraded. Run .\scripts\repair-plex-connectivity.ps1 for details."
}

Write-Host "qBittorrent:   http://localhost:$QbitPort"
Write-Host "SABnzbd:        http://localhost:8081"
Write-Host "Bindery:        http://localhost:8787"
Write-Host "Jellyfin:       http://localhost:8096"
$PlexHost = "127.0.0.1"
if ($EnvValues.ContainsKey("PLEX_BIND_IP") -and -not [string]::IsNullOrWhiteSpace($EnvValues["PLEX_BIND_IP"])) {
  $PlexHost = $EnvValues["PLEX_BIND_IP"].Trim()
}
Write-Host "Plex:           http://${PlexHost}:32400/web"
Write-Host "Radarr:         http://localhost:7878"
Write-Host "Sonarr:         http://localhost:8989"
Write-Host "Prowlarr:       http://localhost:19696"
Write-Host "Seerr-Jellyfin: http://localhost:5055"
Write-Host "Seerr-Plex:     http://localhost:5056"
Write-Host "Homepage:       http://localhost:3000"
Write-Host "Uptime Kuma:    http://localhost:3001"
