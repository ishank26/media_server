[CmdletBinding()]
param(
  [ValidateRange(300, 86400)]
  [int]$PeriodicScanIntervalSeconds = 1800,
  [ValidateRange(5, 300)]
  [int]$StartupTimeoutSeconds = 120,
  [string]$TailscaleCommand = "tailscale",
  [switch]$SkipTailscaleReconciliation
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

function Get-TailnetPlexUrl {
  param(
    [Parameter(Mandatory = $true)][string]$CommandName,
    [Parameter(Mandatory = $true)][string]$ForwardTarget,
    [switch]$SkipReconciliation
  )

  if ($SkipReconciliation) {
    Write-Warning "Tailscale reconciliation was intentionally skipped; local/LAN Plex remains available and remote Plex is not reconciled."
    return $null
  }

  $Tailscale = Get-Command $CommandName -ErrorAction SilentlyContinue
  if (-not $Tailscale) {
    Write-Warning "Tailscale CLI is unavailable; local/LAN Plex remains available and only remote Plex is degraded."
    return $null
  }

  try {
    & $Tailscale.Source serve --bg --tcp 32400 "tcp://$ForwardTarget" 2>$null | Out-Null
    if ($LASTEXITCODE -ne 0) {
      throw "Tailscale Serve rejected the Plex TCP forwarding target."
    }
    $Status = ((& $Tailscale.Source status --json 2>$null) -join "`n") | ConvertFrom-Json
    $TailnetDnsName = ([string]$Status.Self.DNSName).Trim().TrimEnd('.')
    if ($LASTEXITCODE -eq 0 -and -not [string]::IsNullOrWhiteSpace($TailnetDnsName)) {
      return "http://$TailnetDnsName`:32400"
    }
    $TailnetIp = ((& $Tailscale.Source ip -4 2>$null | Select-Object -First 1) | Out-String).Trim()
    if ($LASTEXITCODE -ne 0 -or $TailnetIp -notmatch '^100\.') {
      Write-Warning "Tailscale IPv4 address is unavailable; local/LAN Plex remains available and only remote Plex is degraded."
      return $null
    }
    return "http://$TailnetIp`:32400"
  }
  catch {
    Write-Warning "Tailscale status could not be read; local/LAN Plex remains available and only remote Plex is degraded."
    return $null
  }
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

  $TailnetUrl = Get-TailnetPlexUrl -CommandName $TailscaleCommand -ForwardTarget "$PlexHost`:32400" -SkipReconciliation:$SkipTailscaleReconciliation

  $TokenQuery = [uri]::EscapeDataString($Token)
  $Headers = @{ Accept = 'application/json'; 'X-Plex-Token' = $Token }
  $Parameters = @{
    'X-Plex-Token' = $Token
    FSEventLibraryUpdatesEnabled = '1'
    FSEventLibraryPartialScanEnabled = '1'
    ScheduledLibraryUpdatesEnabled = '1'
    ScheduledLibraryUpdateInterval = [string]$PeriodicScanIntervalSeconds
  }
  $CustomConnectionsUri = $null
  if ($TailnetUrl) {
    $CustomConnectionsUri = "$BaseUri/:/prefs"
    $CurrentCustomConnections = [string](@((Invoke-RestMethod -Headers $Headers -Uri $CustomConnectionsUri).MediaContainer.Setting | Where-Object { $_.id -eq 'customConnections' } | Select-Object -First 1)[0].value)
    $CustomUrls = New-Object System.Collections.Generic.List[string]
    foreach ($Url in @($CurrentCustomConnections -split ',' | ForEach-Object { $_.Trim() } | Where-Object { $_ })) {
      $NormalizedUrl = $Url.TrimEnd('/')
      # A Tailscale node IP can change. Plex treats stale custom URLs as viable
      # connection candidates, which causes needless indirect/relay fallbacks.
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
    $Parameters.customConnections = ($CustomUrls -join ',')
  }
  $Query = ($Parameters.GetEnumerator() | ForEach-Object { "$([uri]::EscapeDataString([string]$_.Key))=$([uri]::EscapeDataString([string]$_.Value))" }) -join '&'
  $Response = Invoke-WebRequest -UseBasicParsing -Method Put -Headers $Headers -Uri "$BaseUri/:/prefs?$Query"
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

  if ($TailnetUrl) {
    $VerifiedCustomConnections = [string](@((Invoke-RestMethod -Headers $Headers -Uri $CustomConnectionsUri).MediaContainer.Setting | Where-Object { $_.id -eq 'customConnections' } | Select-Object -First 1)[0].value)
    if (@($VerifiedCustomConnections -split ',' | ForEach-Object { $_.Trim().TrimEnd('/') }) -notcontains $TailnetUrl) {
      throw "Plex policy did not persist the Tailscale custom access URL."
    }
    Write-Host "Plex library-scan and private-access policy enforced and verified."
  }
  else {
    Write-Host "Plex library-scan policy enforced and verified; local/LAN Plex remains ready while Tailscale remote access is degraded."
  }
  exit 0
}
catch {
  Write-Error "Plex policy hardening failed: $($_.Exception.Message)"
  exit 1
}
