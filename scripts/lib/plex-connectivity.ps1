$ErrorActionPreference = 'Stop'

function Get-PreferredLanIPv4 {
  $Routes = @(Get-NetRoute -AddressFamily IPv4 -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue |
    Where-Object { $_.NextHop -ne '0.0.0.0' } | Sort-Object RouteMetric, InterfaceMetric)
  foreach ($Route in $Routes) {
    $Address = Get-NetIPAddress -AddressFamily IPv4 -InterfaceIndex $Route.InterfaceIndex -ErrorAction SilentlyContinue |
      Where-Object { $_.IPAddress -notmatch '^(127\.|169\.254\.|100\.)' } | Select-Object -First 1
    if ($Address) { return [string]$Address.IPAddress }
  }
  return $null
}

function Get-PlexAccountResource {
  param([string]$Token, [string]$MachineIdentifier)
  if ([string]::IsNullOrWhiteSpace($Token) -or [string]::IsNullOrWhiteSpace($MachineIdentifier)) { return $null }
  $Response = Invoke-RestMethod -Uri 'https://plex.tv/api/v2/resources?includeHttps=1&includeRelay=1' -Headers @{
    Accept = 'application/json'; 'X-Plex-Token' = $Token; 'X-Plex-Product' = 'Media Server Recovery'; 'X-Plex-Client-Identifier' = $MachineIdentifier
  } -TimeoutSec 20
  return @($Response | Where-Object { $_.provides -match 'server' -and $_.clientIdentifier -eq $MachineIdentifier } | Select-Object -First 1)[0]
}

function Resolve-PlexConnectivityState([string[]]$Issues) {
  $Errors = @($Issues | Where-Object { $_ -ne 'LOW_STORAGE' })
  if ($Errors.Count) { return 'ERROR' }
  if (@($Issues).Count) { return 'DEGRADED' }
  return 'READY'
}

function Get-PlexConnectivityState {
  param([int]$MinimumFreeGiB = 10, [switch]$SkipAccountCheck)
  $EnvValues = Get-MediaServerEnv
  $ConfiguredIp = [string]$EnvValues['PLEX_BIND_IP']
  $PreferredIp = Get-PreferredLanIPv4
  $Assigned = [bool](Get-NetIPAddress -AddressFamily IPv4 -IPAddress $ConfiguredIp -ErrorAction SilentlyContinue)
  $Profile = if ($Assigned) { Get-NetConnectionProfile -InterfaceIndex (Get-NetIPAddress -AddressFamily IPv4 -IPAddress $ConfiguredIp).InterfaceIndex -ErrorAction SilentlyContinue | Select-Object -First 1 } else { $null }
  $FirewallNames = @('Media Server Plex LAN TCP','Media Server Plex LAN Discovery')
  $FirewallReady = $true
  foreach ($Name in $FirewallNames) {
    $Rule = Get-NetFirewallRule -DisplayName $Name -ErrorAction SilentlyContinue | Where-Object { $_.Enabled -eq 'True' -and $_.Action -eq 'Allow' -and $_.Profile -match 'Private' } | Select-Object -First 1
    if (-not $Rule) { $FirewallReady = $false; continue }
    $Address = $Rule | Get-NetFirewallAddressFilter
    if ($Address.LocalAddress -notcontains $ConfiguredIp -or $Address.RemoteAddress -notcontains 'LocalSubnet') { $FirewallReady = $false }
  }
  $Native = @(Get-CimInstance Win32_Process -Filter "Name='Plex Media Server.exe'" -ErrorAction SilentlyContinue | Where-Object { $_.ExecutablePath -like 'C:\Program Files\Plex\*' })
  $LocalReady = $false; $MachineId = $null; $Token = $null; $AccountOnline = $null; $PublishedPortsReady = $false
  if ($Assigned) {
    try {
      [xml]$Identity = (Invoke-WebRequest -UseBasicParsing -Uri "http://${ConfiguredIp}:32400/identity" -TimeoutSec 8).Content
      $MachineId = [string]$Identity.MediaContainer.machineIdentifier
      $LocalReady = -not [string]::IsNullOrWhiteSpace($MachineId)
    } catch { }
  }
  try {
    $Docker = Get-DockerCommand
    $Published = ((& $Docker port plex 2>$null) -join "`n")
    $ExpectedPorts = @('32400/tcp','32410/udp','32412/udp','32413/udp','32414/udp')
    $PublishedPortsReady = -not [bool]($ExpectedPorts | Where-Object { $Published -notmatch "(?m)^$([regex]::Escape($_)) -> $([regex]::Escape($ConfiguredIp))" })
    $Preferences = ((& $Docker exec plex sh -lc 'cat /config/Library/Application\ Support/Plex\ Media\ Server/Preferences.xml' 2>$null) -join "`n")
    $TokenMatch = [regex]::Match($Preferences, 'PlexOnlineToken="(?<v>[^"]+)"')
    if ($TokenMatch.Success) { $Token = $TokenMatch.Groups['v'].Value }
    if (-not $MachineId) {
      $IdMatch = [regex]::Match($Preferences, 'ProcessedMachineIdentifier="(?<v>[^"]+)"')
      if ($IdMatch.Success) { $MachineId = $IdMatch.Groups['v'].Value }
    }
    if (-not $SkipAccountCheck -and $Token -and $MachineId) {
      $Resource = Get-PlexAccountResource -Token $Token -MachineIdentifier $MachineId
      $Presence = if ($Resource) { ([string]$Resource.presence).Trim().ToLowerInvariant() } else { '' }
      $AccountOnline = $Presence -in @('1','true')
    }
  } catch { if (-not $SkipAccountCheck) { $AccountOnline = $false } }
  $Drive = [System.IO.DriveInfo]::new([System.IO.Path]::GetPathRoot([System.IO.Path]::GetFullPath((Get-MediaServerRoot))))
  $Issues = [System.Collections.Generic.List[string]]::new()
  if (-not $Assigned) { $Issues.Add('STALE_BIND_IP') }
  if ($Assigned -and $Profile.NetworkCategory -ne 'Private') { $Issues.Add('NETWORK_NOT_PRIVATE') }
  if (-not $FirewallReady) { $Issues.Add('FIREWALL_RULES_MISSING_OR_STALE') }
  if ($Native.Count -gt 0) { $Issues.Add('NATIVE_PLEX_COMPETING') }
  if (-not $PublishedPortsReady) { $Issues.Add('PLEX_PORT_BINDINGS_STALE') }
  if (-not $LocalReady) { $Issues.Add('PLEX_LAN_UNREACHABLE') }
  if ($AccountOnline -eq $false) { $Issues.Add('PLEX_ACCOUNT_OFFLINE') }
  if ($Drive.AvailableFreeSpace -lt ([int64]$MinimumFreeGiB * 1GB)) { $Issues.Add('LOW_STORAGE') }
  [pscustomobject]@{
    state = Resolve-PlexConnectivityState -Issues @($Issues); configuredBindIp = $ConfiguredIp; preferredLanIp = $PreferredIp
    bindIpAssigned = $Assigned; networkPrivate = [bool]($Profile -and $Profile.NetworkCategory -eq 'Private'); firewallReady = $FirewallReady
    nativePlexRunning = $Native.Count -gt 0; publishedPortsReady = $PublishedPortsReady; localEndpointReady = $LocalReady; accountPresence = $AccountOnline
    machineIdentifier = $MachineId; freeBytes = [int64]$Drive.AvailableFreeSpace; issues = @($Issues)
  }
}
