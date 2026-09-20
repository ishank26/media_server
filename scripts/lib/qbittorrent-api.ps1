Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Assert-QbittorrentRuntimeReady {
  param(
    [string]$ContainerName = "qbittorrent",
    [string]$InterfaceName = "tun0"
  )

  $Docker = Get-DockerCommand
  $InspectOutput = @(& $Docker inspect -f '{{.State.Running}}' $ContainerName 2>$null)
  $InspectExitCode = $LASTEXITCODE
  $Running = $InspectOutput | Select-Object -First 1
  if ($InspectExitCode -ne 0 -or -not $Running -or ([string]$Running).Trim() -ne "true") {
    throw "qBittorrent container '$ContainerName' is not running."
  }

  & $Docker exec $ContainerName sh -c "test -d /sys/class/net/$InterfaceName"
  if ($LASTEXITCODE -ne 0) {
    throw "Required VPN interface '$InterfaceName' is not present in qBittorrent's network namespace."
  }
}

function Resolve-QbittorrentCredential {
  param(
    [PSCredential]$Credential,
    [string]$CredentialPath
  )

  if ($Credential) {
    return $Credential
  }

  if (-not $CredentialPath) {
    $CredentialPath = Join-Path (Get-MediaServerSecretsRoot) "qbittorrent\credential.xml"
  }

  if (-not (Test-Path -LiteralPath $CredentialPath -PathType Leaf)) {
    throw "qBittorrent credential file not found at '$CredentialPath'. Run scripts/save-qbittorrent-credential.ps1 or pass -Credential."
  }

  $Imported = Import-Clixml -LiteralPath $CredentialPath
  if ($Imported -isnot [PSCredential]) {
    throw "Credential file '$CredentialPath' did not contain a PSCredential."
  }

  return $Imported
}

function Connect-QbittorrentWebApi {
  param(
    [Parameter(Mandatory = $true)]
    [PSCredential]$Credential,
    [string]$BaseUri = "http://127.0.0.1:8080",
    [ValidateRange(0, 300)]
    [int]$StartupRetrySeconds = 45,
    [ValidateRange(1, 30)]
    [int]$RetryIntervalSeconds = 2
  )

  $NormalizedBaseUri = $BaseUri.TrimEnd('/')
  $PlainPassword = $Credential.GetNetworkCredential().Password
  $Deadline = (Get-Date).AddSeconds($StartupRetrySeconds)
  $LastConnectionError = $null

  try {
    do {
      # A newly started qBittorrent can accept TCP connections before the Web API
      # is ready and reset the first HTTP request. Use a fresh session for each
      # transient retry so a half-open connection or cookie is never reused.
      $Session = New-Object Microsoft.PowerShell.Commands.WebRequestSession
      $Request = @{
        Uri = "$NormalizedBaseUri/api/v2/auth/login"
        Method = "Post"
        Body = @{ username = $Credential.UserName; password = $PlainPassword }
        ContentType = "application/x-www-form-urlencoded"
        WebSession = $Session
        Headers = @{ Referer = "$NormalizedBaseUri/" }
        TimeoutSec = 15
        UseBasicParsing = $true
      }

      try {
        $Response = Invoke-WebRequest @Request
      }
      catch {
        # HTTP responses are definitive (for example bad credentials or a host
        # validation rejection). Retry only transport failures seen during boot.
        if ($_.Exception.Response) {
          throw
        }
        $LastConnectionError = $_.Exception.Message
        if ((Get-Date) -ge $Deadline) {
          break
        }
        Start-Sleep -Seconds $RetryIntervalSeconds
        continue
      }

      $LegacyOk = ($Response.StatusCode -eq 200 -and $Response.Content -and $Response.Content.Trim() -eq "Ok.")
      $NoContentOk = ($Response.StatusCode -eq 204)
      if (-not ($LegacyOk -or $NoContentOk)) {
        throw "qBittorrent Web API authentication failed."
      }
      return $Session
    } while ($true)

    if ($StartupRetrySeconds -gt 0) {
      throw "qBittorrent Web API did not become ready within $StartupRetrySeconds seconds. Last connection error: $LastConnectionError"
    }
    throw $LastConnectionError
  }
  finally {
    $PlainPassword = $null
  }
}

function Get-QbittorrentPreferences {
  param(
    [Parameter(Mandatory = $true)]
    [Microsoft.PowerShell.Commands.WebRequestSession]$Session,
    [string]$BaseUri = "http://127.0.0.1:8080"
  )

  $NormalizedBaseUri = $BaseUri.TrimEnd('/')
  $Request = @{
    Uri = "$NormalizedBaseUri/api/v2/app/preferences"
    Method = "Get"
    WebSession = $Session
    Headers = @{ Referer = "$NormalizedBaseUri/" }
    TimeoutSec = 15
  }
  return Invoke-RestMethod @Request
}

function Set-QbittorrentPreferences {
  param(
    [Parameter(Mandatory = $true)]
    [Microsoft.PowerShell.Commands.WebRequestSession]$Session,
    [Parameter(Mandatory = $true)]
    [hashtable]$Preferences,
    [string]$BaseUri = "http://127.0.0.1:8080"
  )

  $NormalizedBaseUri = $BaseUri.TrimEnd('/')
  $Json = $Preferences | ConvertTo-Json -Compress
  $Request = @{
    Uri = "$NormalizedBaseUri/api/v2/app/setPreferences"
    Method = "Post"
    Body = @{ json = $Json }
    ContentType = "application/x-www-form-urlencoded"
    WebSession = $Session
    Headers = @{ Referer = "$NormalizedBaseUri/" }
    TimeoutSec = 15
    UseBasicParsing = $true
  }
  Invoke-WebRequest @Request | Out-Null
}

function Get-QbittorrentTorrents {
  param(
    [Parameter(Mandatory = $true)]
    [Microsoft.PowerShell.Commands.WebRequestSession]$Session,
    [string]$BaseUri = "http://127.0.0.1:8080"
  )

  $NormalizedBaseUri = $BaseUri.TrimEnd('/')
  $Request = @{
    Uri = "$NormalizedBaseUri/api/v2/torrents/info"
    Method = "Get"
    WebSession = $Session
    Headers = @{ Referer = "$NormalizedBaseUri/" }
    TimeoutSec = 15
  }
  $Result = Invoke-RestMethod @Request
  if ($Result -is [System.Array]) {
    return $Result
  }
  if ($null -eq $Result) {
    return @()
  }
  return @($Result)
}

function Invoke-QbittorrentTorrentAction {
  param(
    [Parameter(Mandatory = $true)]
    [Microsoft.PowerShell.Commands.WebRequestSession]$Session,
    [Parameter(Mandatory = $true)]
    [ValidateSet("stop", "start", "addTags", "removeTags")]
    [string]$Action,
    [Parameter(Mandatory = $true)]
    [string[]]$Hashes,
    [string]$Tag,
    [string]$BaseUri = "http://127.0.0.1:8080"
  )

  $Hashes = @($Hashes | Where-Object { -not [string]::IsNullOrWhiteSpace($_) })
  if ($Hashes.Count -eq 0) {
    return
  }

  $NormalizedBaseUri = $BaseUri.TrimEnd('/')
  $Body = @{ hashes = ($Hashes -join '|') }
  if ($Action -in @("addTags", "removeTags")) {
    if ([string]::IsNullOrWhiteSpace($Tag)) {
      throw "qBittorrent torrent tag action requires a tag."
    }
    $Body.tags = $Tag
  }

  $Request = @{
    Uri = "$NormalizedBaseUri/api/v2/torrents/$Action"
    Method = "Post"
    Body = $Body
    ContentType = "application/x-www-form-urlencoded"
    WebSession = $Session
    Headers = @{ Referer = "$NormalizedBaseUri/" }
    TimeoutSec = 15
    UseBasicParsing = $true
  }
  Invoke-WebRequest @Request | Out-Null
}

function Test-QbittorrentActiveIncompleteTorrent {
  param([Parameter(Mandatory = $true)]$Torrent)

  if ([double]$Torrent.progress -ge 1) {
    return $false
  }

  return ([string]$Torrent.state -notin @("pausedDL", "stoppedDL", "error", "missingFiles"))
}

function Test-QbittorrentTorrentHasTag {
  param(
    [Parameter(Mandatory = $true)]$Torrent,
    [Parameter(Mandatory = $true)][string]$Tag
  )

  return $Tag -in @(([string]$Torrent.tags -split ',' | ForEach-Object { $_.Trim() } | Where-Object { $_ }))
}

function Get-QbittorrentStorageGuardTransition {
  param(
    [Parameter(Mandatory = $true)][AllowEmptyCollection()][object[]]$Torrents,
    [Parameter(Mandatory = $true)]
    [ValidateSet("LowStorage", "Recovery")]
    [string]$Mode,
    [Parameter(Mandatory = $true)][string]$GuardTag
  )

  if ($Mode -eq "LowStorage") {
    $Selected = @($Torrents | Where-Object { Test-QbittorrentActiveIncompleteTorrent $_ })
    return [pscustomobject]@{
      Hashes = @($Selected | ForEach-Object { [string]$_.hash })
      Actions = @("addTags", "stop")
    }
  }

  # Only a partially complete torrent tagged by this guard may be restarted.
  # Completed/seeding work is deliberately excluded even if it has the tag.
  $Selected = @($Torrents | Where-Object {
    [double]$_.progress -lt 1 -and (Test-QbittorrentTorrentHasTag -Torrent $_ -Tag $GuardTag)
  })
  return [pscustomobject]@{
    Hashes = @($Selected | ForEach-Object { [string]$_.hash })
    Actions = @("start", "removeTags")
  }
}

function Get-QbittorrentSecurityPolicy {
  param([string]$InterfaceName = "tun0")

  return [ordered]@{
    current_network_interface = $InterfaceName
    upnp = $false
    random_port = $false
    web_ui_upnp = $false
    bypass_local_auth = $false
    bypass_auth_subnet_whitelist_enabled = $false
    web_ui_csrf_protection_enabled = $true
    web_ui_clickjacking_protection_enabled = $true
    web_ui_host_header_validation_enabled = $true
  }
}

function Get-QbittorrentDownloadPathPolicy {
  return [ordered]@{
    save_path = "/data/downloads/complete"
    temp_path_enabled = $true
    temp_path = "/data/downloads/incomplete"
  }
}

function Assert-QbittorrentPolicySupported {
  param(
    [Parameter(Mandatory = $true)]$Preferences,
    [Parameter(Mandatory = $true)][System.Collections.IDictionary]$Policy
  )

  $Available = @($Preferences.PSObject.Properties.Name)
  foreach ($Key in $Policy.Keys) {
    if ($Available -notcontains $Key) {
      throw "Required qBittorrent preference '$Key' is not supported by this client version."
    }
  }
}

function Get-QbittorrentPolicyDrift {
  param(
    [Parameter(Mandatory = $true)]$Preferences,
    [Parameter(Mandatory = $true)][System.Collections.IDictionary]$Policy
  )

  $Drift = New-Object System.Collections.Generic.List[object]
  foreach ($Key in $Policy.Keys) {
    $Actual = $Preferences.$Key
    $Expected = $Policy[$Key]
    if ($Actual -ne $Expected) {
      $Drift.Add([pscustomobject]@{
        Key = $Key
        Expected = $Expected
        Actual = $Actual
      })
    }
  }

  return $Drift
}
