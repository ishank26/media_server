Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$Script:PrivacyProbeImage = "curlimages/curl:8.12.1"

function Invoke-DockerCaptured {
  param([Parameter(Mandatory = $true)][string[]]$Arguments)

  $Docker = Get-DockerCommand
  $PreviousErrorActionPreference = $ErrorActionPreference
  try {
    # Docker commands in the privacy harness intentionally fail during negative
    # checks (for example, an image-inspect cache miss and kill-switch probes).
    # Windows PowerShell can promote redirected native stderr to a terminating
    # NativeCommandError when the caller uses ErrorActionPreference=Stop. Capture
    # the native result under Continue and decide success exclusively from the
    # native exit code instead.
    $ErrorActionPreference = "Continue"
    $Output = @(& $Docker @Arguments 2>&1)
    $ExitCode = $LASTEXITCODE
  }
  finally {
    $ErrorActionPreference = $PreviousErrorActionPreference
  }

  $OutputText = @($Output | ForEach-Object { [string]$_ }) -join "`n"
  return [pscustomobject]@{
    ExitCode = $ExitCode
    Output = $OutputText.Trim()
  }
}

function New-PrivacyTestResult {
  param(
    [Parameter(Mandatory = $true)][string]$Name,
    [Parameter(Mandatory = $true)][bool]$Passed,
    [string]$Detail = ""
  )

  return [pscustomobject]@{
    name = $Name
    passed = $Passed
    detail = $Detail
  }
}

function Ensure-PrivacyProbeImage {
  $Inspect = Invoke-DockerCaptured -Arguments @("image", "inspect", $Script:PrivacyProbeImage)
  if ($Inspect.ExitCode -eq 0) {
    return
  }

  $Pull = Invoke-DockerCaptured -Arguments @("pull", $Script:PrivacyProbeImage)
  if ($Pull.ExitCode -ne 0) {
    throw "Could not pre-pull privacy probe image '$Script:PrivacyProbeImage'."
  }
}

function Get-GluetunSecretRoot {
  return Join-Path (Get-MediaServerSecretsRoot) "gluetun"
}

function Invoke-NamespaceCurl {
  param(
    [Parameter(Mandatory = $true)][string[]]$CurlArguments,
    [switch]$UsePrivacyAuth
  )

  $DockerArgs = @("run", "--rm", "--network", "container:gluetun")
  if ($UsePrivacyAuth) {
    $SecretRoot = Get-GluetunSecretRoot
    $CurlConfig = Join-Path $SecretRoot "privacy-test-curl.conf"
    if (-not (Test-Path -LiteralPath $CurlConfig -PathType Leaf)) {
      throw "Privacy-test curl credential file not found. Run scripts/setup-gluetun-control-auth.ps1."
    }

    $Mount = "type=bind,source=$SecretRoot,target=/run/media-server-secrets/gluetun,readonly"
    $DockerArgs += @("--mount", $Mount)
  }

  $DockerArgs += $Script:PrivacyProbeImage
  if ($UsePrivacyAuth) {
    $DockerArgs += @("--config", "/run/media-server-secrets/gluetun/privacy-test-curl.conf")
  }
  $DockerArgs += $CurlArguments

  return Invoke-DockerCaptured -Arguments $DockerArgs
}

function Test-ContainerRunning {
  param([Parameter(Mandatory = $true)][string]$ContainerName)

  $Result = Invoke-DockerCaptured -Arguments @("inspect", "-f", "{{.State.Running}}", $ContainerName)
  return ($Result.ExitCode -eq 0 -and $Result.Output.Trim() -eq "true")
}

function Get-ContainerHealth {
  param([Parameter(Mandatory = $true)][string]$ContainerName)

  $Result = Invoke-DockerCaptured -Arguments @("inspect", "-f", "{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}", $ContainerName)
  if ($Result.ExitCode -ne 0) {
    return $null
  }
  return $Result.Output.Trim()
}

function Wait-GluetunHealth {
  param(
    [string]$Expected = "healthy",
    [int]$TimeoutSec = 90
  )

  $Deadline = (Get-Date).AddSeconds($TimeoutSec)
  do {
    if ((Get-ContainerHealth -ContainerName "gluetun") -eq $Expected) {
      return $true
    }
    Start-Sleep -Seconds 2
  } while ((Get-Date) -lt $Deadline)

  return $false
}

function Get-ContainerNetworkNamespace {
  param([Parameter(Mandatory = $true)][string]$ContainerName)

  $Result = Invoke-DockerCaptured -Arguments @("exec", $ContainerName, "readlink", "/proc/1/ns/net")
  if ($Result.ExitCode -ne 0) {
    return $null
  }
  return $Result.Output.Trim()
}

function Test-TunnelInterfacePresent {
  param([string]$InterfaceName = "tun0")

  $Result = Invoke-DockerCaptured -Arguments @("exec", "gluetun", "sh", "-c", "test -d /sys/class/net/$InterfaceName")
  return ($Result.ExitCode -eq 0)
}

function Test-IPv6DisabledRuntime {
  # Read each sysctl directly instead of routing shell substitutions through
  # docker.exe. This avoids Windows PowerShell/native quoting differences.
  $All = Invoke-DockerCaptured -Arguments @("exec", "gluetun", "cat", "/proc/sys/net/ipv6/conf/all/disable_ipv6")
  $Default = Invoke-DockerCaptured -Arguments @("exec", "gluetun", "cat", "/proc/sys/net/ipv6/conf/default/disable_ipv6")
  if ($All.ExitCode -ne 0 -or $Default.ExitCode -ne 0 -or
      $All.Output.Trim() -ne "1" -or $Default.Output.Trim() -ne "1") {
    return $false
  }

  $Ipv6Probe = Invoke-NamespaceCurl -CurlArguments @("-6", "-fsS", "--connect-timeout", "3", "--max-time", "6", "https://api64.ipify.org")
  return ($Ipv6Probe.ExitCode -ne 0)
}

function Get-ComposeConfigText {
  $Docker = Get-DockerCommand
  Push-Location $Script:RepoRoot
  try {
    $Output = @(& $Docker compose config 2>&1)
    if ($LASTEXITCODE -ne 0) {
      throw "docker compose config failed."
    }
    return ($Output -join "`n")
  }
  finally {
    Pop-Location
  }
}

function Test-EncryptedDnsPolicy {
  param([Parameter(Mandatory = $true)][string]$ComposeText)

  $HasDot = $ComposeText -match '(?im)DNS_UPSTREAM_RESOLVER_TYPE(?:\s*[:=]\s*)["'']?dot["'']?'
  $HasNoIpv6 = $ComposeText -match '(?im)DNS_UPSTREAM_IPV6(?:\s*[:=]\s*)["'']?off["'']?'
  return ($HasDot -and $HasNoIpv6)
}

function Test-NoLanEgressException {
  param([Parameter(Mandatory = $true)][string]$ComposeText)
  return ($ComposeText -notmatch 'FIREWALL_OUTBOUND_SUBNETS')
}

function Test-IpLiteral {
  param([string]$Value)
  if ([string]::IsNullOrWhiteSpace($Value)) {
    return $false
  }
  $Address = $null
  return [System.Net.IPAddress]::TryParse($Value.Trim(), [ref]$Address)
}

function Get-VpnPublicIp {
  $Result = Invoke-NamespaceCurl -CurlArguments @("-fsS", "--connect-timeout", "5", "--max-time", "10", "https://api.ipify.org")
  if ($Result.ExitCode -ne 0 -or -not (Test-IpLiteral -Value $Result.Output)) {
    return $null
  }
  return $Result.Output.Trim()
}

function Get-HostPublicIp {
  try {
    $Response = Invoke-WebRequest -UseBasicParsing -Uri "https://api.ipify.org" -TimeoutSec 10
    $Value = $Response.Content.Trim()
    if (Test-IpLiteral -Value $Value) {
      return $Value
    }
  }
  catch {
  }
  return $null
}

function Get-GluetunVpnStatus {
  $Result = Invoke-NamespaceCurl -UsePrivacyAuth -CurlArguments @("-fsS", "--connect-timeout", "3", "--max-time", "8", "http://127.0.0.1:8000/v1/vpn/status")
  if ($Result.ExitCode -ne 0) {
    throw "Authenticated Gluetun VPN status request failed."
  }
  $Json = $Result.Output | ConvertFrom-Json
  return [string]$Json.status
}

function Set-GluetunVpnStatus {
  param([Parameter(Mandatory = $true)][ValidateSet("running", "stopped")][string]$Status)

  # Passing JSON directly through Windows PowerShell -> docker.exe -> curl can
  # strip/reshape quoting and make Gluetun receive invalid JSON. Put the tiny
  # non-secret request body in the already-mounted secret directory and let curl
  # read the bytes verbatim from the container-side bind mount.
  $SecretRoot = Get-GluetunSecretRoot
  $FileName = "vpn-status-$([guid]::NewGuid().ToString('N')).json"
  $HostPath = Join-Path $SecretRoot $FileName
  $ContainerPath = "/run/media-server-secrets/gluetun/$FileName"

  try {
    $Body = @{ status = $Status } | ConvertTo-Json -Compress
    Set-Content -LiteralPath $HostPath -Value $Body -NoNewline -Encoding ASCII

    $Result = Invoke-NamespaceCurl -UsePrivacyAuth -CurlArguments @(
      "-fsS", "--connect-timeout", "3", "--max-time", "10",
      "-X", "PUT", "-H", "Content-Type: application/json",
      "--data-binary", "@$ContainerPath",
      "http://127.0.0.1:8000/v1/vpn/status"
    )
    if ($Result.ExitCode -ne 0) {
      throw "Authenticated Gluetun VPN status update to '$Status' failed."
    }
  }
  finally {
    Remove-Item -LiteralPath $HostPath -Force -ErrorAction SilentlyContinue
  }
}

function Wait-GluetunVpnStatus {
  param(
    [Parameter(Mandatory = $true)][ValidateSet("running", "stopped")][string]$Expected,
    [int]$TimeoutSec = 60
  )

  $Deadline = (Get-Date).AddSeconds($TimeoutSec)
  do {
    try {
      if ((Get-GluetunVpnStatus) -eq $Expected) {
        return $true
      }
    }
    catch {
    }
    Start-Sleep -Seconds 2
  } while ((Get-Date) -lt $Deadline)
  return $false
}

function Test-ExternalTcpConnectivity {
  $Result = Invoke-NamespaceCurl -CurlArguments @("-fsS", "--connect-timeout", "3", "--max-time", "8", "https://example.com/")
  return ($Result.ExitCode -eq 0)
}

function Test-DnsProbeToolAvailable {
  $Result = Invoke-DockerCaptured -Arguments @("exec", "gluetun", "sh", "-c", "command -v nslookup >/dev/null 2>&1")
  return ($Result.ExitCode -eq 0)
}

function Test-NamespaceDnsConnectivity {
  $Result = Invoke-DockerCaptured -Arguments @("exec", "gluetun", "nslookup", "example.com")
  return ($Result.ExitCode -eq 0)
}

function Test-DirectPublicDnsConnectivity {
  $Result = Invoke-DockerCaptured -Arguments @("exec", "gluetun", "nslookup", "example.com", "1.1.1.1")
  return ($Result.ExitCode -eq 0)
}
