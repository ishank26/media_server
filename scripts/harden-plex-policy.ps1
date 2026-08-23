[CmdletBinding()]
param(
  [ValidateRange(300, 86400)]
  [int]$PeriodicScanIntervalSeconds = 1800,
  [ValidateRange(5, 300)]
  [int]$StartupTimeoutSeconds = 120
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

function Wait-PlexIdentity([string]$BaseUri, [int]$TimeoutSeconds) {
  $Deadline = (Get-Date).AddSeconds($TimeoutSeconds)
  do {
    try {
      $Response = Invoke-WebRequest -UseBasicParsing -Uri "$BaseUri/identity" -TimeoutSec 5
      if ($Response.StatusCode -eq 200) {
        return
      }
    }
    catch {
      # The container may still be starting; wait until the bounded deadline.
    }
    Start-Sleep -Seconds 2
  } while ((Get-Date) -lt $Deadline)

  throw "Plex identity endpoint did not become ready within $TimeoutSeconds seconds."
}

try {
  $Docker = Get-DockerCommand
  $PlexHost = (Get-MediaServerEnv)['PLEX_BIND_IP']
  if ([string]::IsNullOrWhiteSpace($PlexHost)) {
    throw "PLEX_BIND_IP is not configured."
  }
  $BaseUri = "http://$PlexHost`:32400"
  Wait-PlexIdentity -BaseUri $BaseUri -TimeoutSeconds $StartupTimeoutSeconds

  $PreferencesText = Get-DockerPlexPreferences -Docker $Docker
  $TokenMatch = [regex]::Match($PreferencesText, 'PlexOnlineToken="(?<token>[^"]+)"')
  if (-not $TokenMatch.Success) {
    throw "Docker Plex has no server token available for policy enforcement."
  }
  $Token = $TokenMatch.Groups['token'].Value

  $Tailscale = Get-Command tailscale -ErrorAction SilentlyContinue
  if (-not $Tailscale) {
    throw "Tailscale CLI is required to reconcile Plex's private custom access URL."
  }
  $TailnetIp = ((& $Tailscale.Source ip -4 | Select-Object -First 1) | Out-String).Trim()
  if ($TailnetIp -notmatch '^100\.') {
    throw "Tailscale IPv4 address is unavailable."
  }
  $TailnetUrl = "http://$TailnetIp`:32400"

  $TokenQuery = [uri]::EscapeDataString($Token)
  $Headers = @{ Accept = 'application/json' }
  $CustomConnectionsUri = "$BaseUri/:/prefs/get?id=customConnections&X-Plex-Token=$TokenQuery"
  $CurrentCustomConnections = [string](@((Invoke-RestMethod -Headers $Headers -Uri $CustomConnectionsUri).MediaContainer.Setting | Select-Object -First 1)[0].value)
  $CustomUrls = New-Object System.Collections.Generic.List[string]
  foreach ($Url in @($CurrentCustomConnections -split ',' | ForEach-Object { $_.Trim() } | Where-Object { $_ })) {
    $NormalizedUrl = $Url.TrimEnd('/')
    # A Tailscale node IP can change.  Plex treats stale custom URLs as viable
    # connection candidates, which causes needless indirect/relay fallbacks.
    # Preserve all non-tailnet entries and only retain the active 100.x:32400
    # Tailscale endpoint managed by this stack.
    if ($NormalizedUrl -match '^http://100\.(?:\d{1,3}\.){2}\d{1,3}:32400$' -and $NormalizedUrl -ne $TailnetUrl) {
      continue
    }
    if ($CustomUrls -notcontains $NormalizedUrl) {
      $CustomUrls.Add($NormalizedUrl)
    }
  }
  if (@($CustomUrls | ForEach-Object { $_.TrimEnd('/') }) -notcontains $TailnetUrl) {
    $CustomUrls.Add($TailnetUrl)
  }

  $Parameters = @{
    'X-Plex-Token' = $Token
    FSEventLibraryUpdatesEnabled = '1'
    FSEventLibraryPartialScanEnabled = '1'
    ScheduledLibraryUpdatesEnabled = '1'
    ScheduledLibraryUpdateInterval = [string]$PeriodicScanIntervalSeconds
    customConnections = ($CustomUrls -join ',')
  }
  $Query = ($Parameters.GetEnumerator() | ForEach-Object { "$([uri]::EscapeDataString([string]$_.Key))=$([uri]::EscapeDataString([string]$_.Value))" }) -join '&'
  $Response = Invoke-WebRequest -UseBasicParsing -Method Put -Uri "$BaseUri/:/prefs?$Query"
  if ($Response.StatusCode -ne 200) {
    throw "Plex policy update returned HTTP $($Response.StatusCode)."
  }

  [xml]$UpdatedPreferences = Get-DockerPlexPreferences -Docker $Docker
  $ExpectedPreferences = @{
    FSEventLibraryUpdatesEnabled = '1'
    FSEventLibraryPartialScanEnabled = '1'
    ScheduledLibraryUpdatesEnabled = '1'
    ScheduledLibraryUpdateInterval = [string]$PeriodicScanIntervalSeconds
  }
  $Mismatches = @($ExpectedPreferences.Keys | Where-Object { $UpdatedPreferences.Preferences.GetAttribute($_) -ne $ExpectedPreferences[$_] })
  if ($Mismatches.Count -gt 0) {
    throw "Plex policy did not persist scan settings: $($Mismatches -join ', ')."
  }

  $VerifiedCustomConnections = [string](@((Invoke-RestMethod -Headers $Headers -Uri $CustomConnectionsUri).MediaContainer.Setting | Select-Object -First 1)[0].value)
  if (@($VerifiedCustomConnections -split ',' | ForEach-Object { $_.Trim().TrimEnd('/') }) -notcontains $TailnetUrl) {
    throw "Plex policy did not persist the Tailscale custom access URL."
  }

  Write-Host "Plex library-scan and private-access policy enforced and verified."
  exit 0
}
catch {
  Write-Error "Plex policy hardening failed: $($_.Exception.Message)"
  exit 1
}
