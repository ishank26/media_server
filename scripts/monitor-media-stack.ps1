[CmdletBinding()]
param(
  [switch]$Json,
  [ValidateRange(1, 1048576)]
  [int]$MinimumFreeGiB = 10,
  [switch]$FailOnDegraded
)

$ErrorActionPreference = 'Stop'

. "$PSScriptRoot\common.ps1"
. "$PSScriptRoot\lib\qbittorrent-api.ps1"
. "$PSScriptRoot\lib\plex-connectivity.ps1"

function Get-ContainerStatus([string]$Docker, [string]$Name) {
  $Raw = @(& $Docker inspect -f '{{.State.Status}}|{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' $Name 2>$null) | Select-Object -First 1
  if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($Raw)) {
    return [pscustomobject]@{ state = 'ERROR'; running = $false; health = 'missing' }
  }
  $Parts = ([string]$Raw).Trim().Split('|', 2)
  $Running = $Parts[0] -eq 'running'
  $Health = if ($Parts.Count -gt 1) { $Parts[1] } else { 'none' }
  $State = if ($Running -and $Health -in @('none', 'healthy')) { 'READY' } else { 'ERROR' }
  return [pscustomobject]@{ state = $State; running = $Running; health = $Health }
}

function Get-SabQueueState {
  $IniPath = Join-Path (Get-MediaServerRoot) 'config\sabnzbd\sabnzbd.ini'
  if (-not (Test-Path -LiteralPath $IniPath -PathType Leaf)) {
    return [pscustomobject]@{ state = 'ERROR'; queuePaused = $null }
  }
  $ApiKey = $null
  foreach ($Line in Get-Content -LiteralPath $IniPath) {
    if ($Line -match '^\s*api_key\s*=\s*(?<value>.+?)\s*$') {
      $ApiKey = $Matches.value.Trim()
      break
    }
  }
  if ([string]::IsNullOrWhiteSpace($ApiKey)) {
    return [pscustomobject]@{ state = 'ERROR'; queuePaused = $null }
  }
  try {
    $Queue = Invoke-RestMethod -Uri "http://127.0.0.1:8081/api?output=json&mode=queue&apikey=$([uri]::EscapeDataString($ApiKey))" -TimeoutSec 15
    return [pscustomobject]@{ state = 'READY'; queuePaused = [bool]$Queue.queue.paused }
  }
  catch {
    return [pscustomobject]@{ state = 'ERROR'; queuePaused = $null }
  }
}

function Get-PlexState {
  $PlexHost = (Get-MediaServerEnv)['PLEX_BIND_IP']
  if ([string]::IsNullOrWhiteSpace($PlexHost)) {
    return 'ERROR'
  }
  try {
    $Response = Invoke-WebRequest -UseBasicParsing -Uri "http://${PlexHost}:32400/identity" -TimeoutSec 10
    if ($Response.StatusCode -eq 200) { return 'READY' }
  }
  catch { }
  return 'ERROR'
}

function Get-TailscaleState([string]$PlexHost) {
  $Tailscale = Get-Command tailscale -ErrorAction SilentlyContinue
  if (-not $Tailscale) {
    return [pscustomobject]@{ state = 'ERROR'; plexTcpForwardConfigured = $false }
  }
  try {
    $Status = (& $Tailscale.Source status --json | ConvertFrom-Json)
    $Serve = (& $Tailscale.Source serve status --json | ConvertFrom-Json)
    $TcpProperty = $Serve.TCP.PSObject.Properties['32400']
    $Forwarded = [bool]($TcpProperty -and $TcpProperty.Value.TCPForward -eq "${PlexHost}:32400")
    $Ready = $Status.BackendState -eq 'Running' -and [bool]$Status.Self.Online -and $Forwarded
    return [pscustomobject]@{ state = $(if ($Ready) { 'READY' } else { 'ERROR' }); plexTcpForwardConfigured = $Forwarded }
  }
  catch {
    return [pscustomobject]@{ state = 'ERROR'; plexTcpForwardConfigured = $false }
  }
}

try {
  $Root = Get-MediaServerRoot
  $DriveRoot = [System.IO.Path]::GetPathRoot([System.IO.Path]::GetFullPath($Root))
  $Drive = New-Object System.IO.DriveInfo($DriveRoot)
  $LowStorage = $Drive.AvailableFreeSpace -lt ([int64]$MinimumFreeGiB * 1GB)
  $Docker = Get-DockerCommand

  $Gluetun = Get-ContainerStatus -Docker $Docker -Name 'gluetun'
  if ($Gluetun.state -eq 'READY') {
    & $Docker exec gluetun sh -c 'test -d /sys/class/net/tun0' 2>$null
    if ($LASTEXITCODE -ne 0) { $Gluetun.state = 'ERROR' }
  }
  $QbitContainer = Get-ContainerStatus -Docker $Docker -Name 'qbittorrent'
  $Qbit = [pscustomobject]@{ state = $QbitContainer.state; newTorrentAdmissionPaused = $null }
  try {
    $Credential = Resolve-QbittorrentCredential
    $Session = Connect-QbittorrentWebApi -Credential $Credential
    $Preferences = Get-QbittorrentPreferences -Session $Session
    $Qbit.newTorrentAdmissionPaused = [bool]$Preferences.add_stopped_enabled
    if ($LowStorage -and -not $Qbit.newTorrentAdmissionPaused) { $Qbit.state = 'ERROR' }
  }
  catch { $Qbit.state = 'ERROR' }

  $SabContainer = Get-ContainerStatus -Docker $Docker -Name 'sabnzbd'
  $SabQueue = Get-SabQueueState
  $Sab = [pscustomobject]@{ state = $(if ($SabContainer.state -eq 'READY' -and $SabQueue.state -eq 'READY') { 'READY' } else { 'ERROR' }); queuePaused = $SabQueue.queuePaused }
  if ($LowStorage -and $Sab.queuePaused -ne $true) { $Sab.state = 'ERROR' }

  $PlexContainer = Get-ContainerStatus -Docker $Docker -Name 'plex'
  $PlexHost = (Get-MediaServerEnv)['PLEX_BIND_IP']
  $PlexConnectivity = Get-PlexConnectivityState -MinimumFreeGiB $MinimumFreeGiB
  $Plex = [pscustomobject]@{
    state = $(if ($PlexContainer.state -ne 'READY') { 'ERROR' } else { $PlexConnectivity.state })
    bindIpAssigned = $PlexConnectivity.bindIpAssigned; networkPrivate = $PlexConnectivity.networkPrivate
    firewallReady = $PlexConnectivity.firewallReady; nativePlexRunning = $PlexConnectivity.nativePlexRunning
    publishedPortsReady = $PlexConnectivity.publishedPortsReady
    localEndpointReady = $PlexConnectivity.localEndpointReady; accountPresence = $PlexConnectivity.accountPresence
    issues = $PlexConnectivity.issues
  }
  $Tailscale = Get-TailscaleState -PlexHost $PlexHost

  $CriticalStates = @($Gluetun.state, $Qbit.state, $Sab.state, $Plex.state, $Tailscale.state)
  $Overall = if ($CriticalStates -contains 'ERROR') { 'ERROR' } elseif ($LowStorage -or $PlexConnectivity.state -eq 'DEGRADED') { 'DEGRADED' } else { 'READY' }
  $Status = [pscustomobject]@{
    timestamp = (Get-Date).ToString('o')
    overallState = $Overall
    disk = [pscustomobject]@{ state = $(if ($LowStorage) { 'LOW_STORAGE' } else { 'READY' }); freeBytes = [int64]$Drive.AvailableFreeSpace; minimumFreeGiB = $MinimumFreeGiB }
    vpn = [pscustomobject]@{ state = $Gluetun.state; tunnelInterface = 'tun0' }
    qbittorrent = $Qbit
    sabnzbd = $Sab
    plex = $Plex
    tailscale = $Tailscale
  }
  if ($Json) {
    $Status | ConvertTo-Json -Depth 5 -Compress
  }
  else {
    $Status | Format-List | Out-Host
  }
  if ($FailOnDegraded -and $Overall -ne 'READY') { exit 2 }
  exit 0
}
catch {
  Write-Error "Media-stack monitor failed: $($_.Exception.Message)"
  exit 1
}
