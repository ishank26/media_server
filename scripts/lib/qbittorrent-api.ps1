Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Assert-QbittorrentRuntimeReady {
  param(
    [string]$ContainerName = "qbittorrent",
    [string]$InterfaceName = "tun0"
  )

  $Docker = Get-DockerCommand

  $Running = (& $Docker inspect -f '{{.State.Running}}' $ContainerName 2>$null | Select-Object -First 1).Trim()
  if ($LASTEXITCODE -ne 0 -or $Running -ne "true") {
    throw "qBittorrent container '$ContainerName' is not running."
  }

  & $Docker exec $ContainerName sh -c "test -d /sys/class/net/$InterfaceName"
  if ($LASTEXITCODE -ne 0) {
    throw "Required VPN interface '$InterfaceName' is not present in qBittorrent's network namespace."
  }
}

function Connect-QbittorrentWebApi {
  param(
    [Parameter(Mandatory = $true)]
    [PSCredential]$Credential,
    [string]$BaseUri = "http://127.0.0.1:8080"
  )

  $Session = New-Object Microsoft.PowerShell.Commands.WebRequestSession
  $PlainPassword = $Credential.GetNetworkCredential().Password

  try {
    $Response = Invoke-WebRequest \
      -Uri "$($BaseUri.TrimEnd('/'))/api/v2/auth/login" \
      -Method Post \
      -Body @{ username = $Credential.UserName; password = $PlainPassword } \
      -ContentType "application/x-www-form-urlencoded" \
      -WebSession $Session \
      -Headers @{ Referer = "$($BaseUri.TrimEnd('/'))/" } \
      -TimeoutSec 15
  }
  finally {
    $PlainPassword = $null
  }

  if ($Response.StatusCode -ne 200 -or $Response.Content.Trim() -ne "Ok.") {
    throw "qBittorrent Web API authentication failed."
  }

  return $Session
}

function Get-QbittorrentPreferences {
  param(
    [Parameter(Mandatory = $true)]
    [Microsoft.PowerShell.Commands.WebRequestSession]$Session,
    [string]$BaseUri = "http://127.0.0.1:8080"
  )

  return Invoke-RestMethod \
    -Uri "$($BaseUri.TrimEnd('/'))/api/v2/app/preferences" \
    -Method Get \
    -WebSession $Session \
    -Headers @{ Referer = "$($BaseUri.TrimEnd('/'))/" } \
    -TimeoutSec 15
}

function Set-QbittorrentPreferences {
  param(
    [Parameter(Mandatory = $true)]
    [Microsoft.PowerShell.Commands.WebRequestSession]$Session,
    [Parameter(Mandatory = $true)]
    [hashtable]$Preferences,
    [string]$BaseUri = "http://127.0.0.1:8080"
  )

  $Json = $Preferences | ConvertTo-Json -Compress
  Invoke-WebRequest \
    -Uri "$($BaseUri.TrimEnd('/'))/api/v2/app/setPreferences" \
    -Method Post \
    -Body @{ json = $Json } \
    -ContentType "application/x-www-form-urlencoded" \
    -WebSession $Session \
    -Headers @{ Referer = "$($BaseUri.TrimEnd('/'))/" } \
    -TimeoutSec 15 | Out-Null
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
