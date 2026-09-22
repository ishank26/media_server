[CmdletBinding()]
param(
  [string]$TailscaleCommand = "tailscale",
  [switch]$SkipTailscaleValidation
)

$ErrorActionPreference = "Stop"

. "$PSScriptRoot\common.ps1"

function Get-DockerPlexPreferences([string]$Docker) {
  $Preferences = & $Docker exec plex sh -lc 'cat /config/Library/Application\ Support/Plex\ Media\ Server/Preferences.xml'
  if ($LASTEXITCODE -ne 0) {
    throw "Could not read Docker Plex preferences."
  }
  return ($Preferences -join "`n")
}

try {
  $Docker = Get-DockerCommand
  $PlexHost = (Get-MediaServerEnv)['PLEX_BIND_IP']
  if ([string]::IsNullOrWhiteSpace($PlexHost)) {
    throw "PLEX_BIND_IP is not configured."
  }

  $PreferencesText = Get-DockerPlexPreferences -Docker $Docker
  $TokenMatch = [regex]::Match($PreferencesText, 'PlexOnlineToken="(?<token>[^"]+)"')
  if (-not $TokenMatch.Success) {
    throw "Docker Plex has no server token available for local validation."
  }
  $Token = $TokenMatch.Groups['token'].Value
  $TokenQuery = [uri]::EscapeDataString($Token)
  $BaseUri = "http://$PlexHost`:32400"

  $TailnetUrl = $null
  if (-not $SkipTailscaleValidation) {
    $Tailscale = Get-Command $TailscaleCommand -ErrorAction SilentlyContinue
    if (-not $Tailscale) {
      throw "Tailscale CLI is required to validate Plex's private custom access URL."
    }
    $Status = ((& $Tailscale.Source status --json 2>$null) -join "`n") | ConvertFrom-Json
    $TailnetDnsName = ([string]$Status.Self.DNSName).Trim().TrimEnd('.')
    if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($TailnetDnsName)) {
      throw "Tailscale MagicDNS name is unavailable."
    }
    $TailnetUrl = "http://$TailnetDnsName`:32400"
  }

  $Identity = Invoke-WebRequest -UseBasicParsing -Uri "$BaseUri/identity"
  if ($Identity.StatusCode -ne 200) {
    throw "Plex identity endpoint did not return HTTP 200."
  }
  Write-Host "[PASS] PLEX_IDENTITY_RESPONDS"

  [xml]$PreferencesXml = $PreferencesText
  $ExpectedPreferences = @{
    FSEventLibraryUpdatesEnabled = '1'
    FSEventLibraryPartialScanEnabled = '1'
    ScheduledLibraryUpdatesEnabled = '1'
    ScheduledLibraryUpdateInterval = '1800'
  }
  $PreferenceMismatches = @($ExpectedPreferences.Keys | Where-Object { $PreferencesXml.Preferences.GetAttribute($_) -ne $ExpectedPreferences[$_] })
  if ($PreferenceMismatches.Count -gt 0) {
    throw "Plex automatic/periodic library scan policy drifted: $($PreferenceMismatches -join ', ')."
  }
  Write-Host "[PASS] PLEX_AUTOMATIC_LIBRARY_SCANS_ENABLED"
  Write-Host "[PASS] PLEX_PERIODIC_LIBRARY_SCAN_FALLBACK_ENABLED"

  if ($TailnetUrl) {
    $CustomConnectionsUri = "$BaseUri/:/prefs"
    $CustomConnections = [string](@((Invoke-RestMethod -Headers @{ Accept = 'application/json'; 'X-Plex-Token' = $Token } -Uri $CustomConnectionsUri).MediaContainer.Setting | Where-Object { $_.id -eq 'customConnections' } | Select-Object -First 1)[0].value)
    if (@($CustomConnections -split ',' | ForEach-Object { $_.Trim().TrimEnd('/') }) -notcontains $TailnetUrl) {
      throw "Plex has not published its current Tailscale custom access URL."
    }
    Write-Host "[PASS] PLEX_TAILNET_CUSTOM_ACCESS_URL"
    $StaleTailnetUrls = @($CustomConnections -split ',' | ForEach-Object { $_.Trim().TrimEnd('/') } | Where-Object {
      $_ -match '^http://100\.(?:\d{1,3}\.){2}\d{1,3}:32400$' -and $_ -ne $TailnetUrl
    })
    if ($StaleTailnetUrls.Count -gt 0) {
      throw "Plex retains $($StaleTailnetUrls.Count) stale Tailscale custom access URL(s)."
    }
    Write-Host "[PASS] PLEX_NO_STALE_TAILNET_CUSTOM_ACCESS_URLS"

    # A locally persisted customConnections value is insufficient: Plex clients
    # discover remote endpoints from plex.tv. Verify that the current server
    # registration actually publishes the private Tailnet URL before treating
    # direct remote access as healthy.
    [xml]$IdentityXml = $Identity.Content
    $MachineIdentifier = [string]$IdentityXml.MediaContainer.machineIdentifier
    if ([string]::IsNullOrWhiteSpace($MachineIdentifier)) {
      throw "Plex identity response did not include a machine identifier."
    }

    $DiscoveryResponse = Invoke-WebRequest `
      -UseBasicParsing `
      -Uri "https://plex.tv/api/resources?includeRelay=1" `
      -Headers @{ "X-Plex-Token" = $Token; "X-Plex-Client-Identifier" = "media-server-policy-test" } `
      -TimeoutSec 15
    [xml]$DiscoveryXml = $DiscoveryResponse.Content
    $RegisteredServer = @($DiscoveryXml.MediaContainer.Device | Where-Object {
      [string]$_.clientIdentifier -eq $MachineIdentifier
    } | Select-Object -First 1)
    if ($RegisteredServer.Count -ne 1) {
      throw "Plex account discovery did not return the current server registration."
    }
    $AccountPresence = ([string]$RegisteredServer[0].presence).Trim().ToLowerInvariant()
    if ($AccountPresence -notin @("1", "true")) {
      throw "Plex account discovery returned the current server registration, but marked it offline. Refresh the server claim before trusting published connection URLs."
    }
    Write-Host "[PASS] PLEX_ACCOUNT_SERVER_ONLINE"
    $PublishedUrls = @($RegisteredServer[0].Connection | ForEach-Object {
      ([string]$_.uri).TrimEnd('/')
    })
    if ($PublishedUrls -notcontains $TailnetUrl) {
      throw "Plex account discovery has not published the current Tailscale custom access URL."
    }
    Write-Host "[PASS] PLEX_TAILNET_CUSTOM_ACCESS_URL_PUBLISHED"
  }
  else {
    Write-Host "[PASS] PLEX_LOCAL_LAN_POLICY_INDEPENDENT_OF_TAILSCALE"
  }

  [xml]$Sections = (Invoke-WebRequest -UseBasicParsing -Uri "$BaseUri/library/sections?X-Plex-Token=$TokenQuery").Content
  $MoviePaths = @($Sections.MediaContainer.Directory | Where-Object { $_.type -eq 'movie' } | ForEach-Object { $_.Location | ForEach-Object { $_.path } })
  $TvPaths = @($Sections.MediaContainer.Directory | Where-Object { $_.type -eq 'show' } | ForEach-Object { $_.Location | ForEach-Object { $_.path } })
  if ('/data/media/movies' -notin $MoviePaths) {
    throw "Docker Plex movie library does not include /data/media/movies."
  }
  Write-Host "[PASS] PLEX_MOVIE_LIBRARY_ROOT"
  if ('/data/media/tv' -notin $TvPaths) {
    throw "Docker Plex TV library does not include /data/media/tv."
  }
  Write-Host "[PASS] PLEX_TV_LIBRARY_ROOT"

  Write-Host "ALL PLEX LIBRARY POLICY CHECKS PASSED"
  exit 0
}
catch {
  Write-Error "Plex library policy test failed: $($_.Exception.Message)"
  exit 1
}
