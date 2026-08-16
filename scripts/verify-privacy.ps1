[CmdletBinding()]
param(
  [switch]$Json,
  [PSCredential]$Credential,
  [string]$CredentialPath,
  [string]$InterfaceName = "tun0"
)

$ErrorActionPreference = "Stop"

. "$PSScriptRoot\common.ps1"
. "$PSScriptRoot\lib\qbittorrent-api.ps1"
. "$PSScriptRoot\lib\privacy-tests.ps1"

$MandatoryNames = @(
  "GLUETUN_RUNNING",
  "GLUETUN_HEALTHY",
  "NETWORK_NAMESPACE_SHARED",
  "TUN0_PRESENT",
  "QBIT_BOUND_TO_TUN0",
  "QBIT_UPNP_DISABLED",
  "QBIT_WEBUI_UPNP_DISABLED",
  "QBIT_AUTH_BYPASS_DISABLED",
  "QBIT_CSRF_ENABLED",
  "QBIT_CLICKJACKING_ENABLED",
  "QBIT_HOST_HEADER_VALIDATION_ENABLED",
  "IPV6_DISABLED",
  "ENCRYPTED_DNS_POLICY",
  "NO_LAN_EGRESS_EXCEPTION",
  "VPN_IP_RESOLVES",
  "VPN_IP_DIFFERS_FROM_HOST",
  "KILLSWITCH_BLOCKS_TCP",
  "KILLSWITCH_BLOCKS_DNS",
  "VPN_RECOVERY_SUCCEEDS"
)

$Results = [ordered]@{}
function Set-PrivacyResult {
  param([string]$Name, [bool]$Passed, [string]$Detail)
  $Results[$Name] = New-PrivacyTestResult -Name $Name -Passed $Passed -Detail $Detail
}

$VpnWasStopped = $false
$RecoveryAttempted = $false
$HostIp = $null
$InitialVpnIp = $null
$RunnerFailure = $null

try {
  Ensure-PrivacyProbeImage

  $GluetunRunning = Test-ContainerRunning -ContainerName "gluetun"
  Set-PrivacyResult "GLUETUN_RUNNING" $GluetunRunning $(if ($GluetunRunning) { "container is running" } else { "container is not running" })
  if (-not $GluetunRunning) {
    throw "Gluetun is not running."
  }

  $Health = Get-ContainerHealth -ContainerName "gluetun"
  Set-PrivacyResult "GLUETUN_HEALTHY" ($Health -eq "healthy") "Docker health status: $Health"

  $GluetunNs = Get-ContainerNetworkNamespace -ContainerName "gluetun"
  $QbitNs = Get-ContainerNetworkNamespace -ContainerName "qbittorrent"
  $SharedNamespace = $GluetunNs -and $QbitNs -and ($GluetunNs -eq $QbitNs)
  Set-PrivacyResult "NETWORK_NAMESPACE_SHARED" $SharedNamespace $(if ($SharedNamespace) { "qBittorrent and Gluetun namespace identifiers match" } else { "network namespace identifiers do not match or could not be read" })

  $TunPresent = Test-TunnelInterfacePresent -InterfaceName $InterfaceName
  Set-PrivacyResult "TUN0_PRESENT" $TunPresent $(if ($TunPresent) { "$InterfaceName is present" } else { "$InterfaceName is missing" })

  try {
    $ResolvedCredential = Resolve-QbittorrentCredential -Credential $Credential -CredentialPath $CredentialPath
    Assert-QbittorrentRuntimeReady -InterfaceName $InterfaceName
    $Session = Connect-QbittorrentWebApi -Credential $ResolvedCredential
    $Preferences = Get-QbittorrentPreferences -Session $Session
    $Policy = Get-QbittorrentSecurityPolicy -InterfaceName $InterfaceName
    Assert-QbittorrentPolicySupported -Preferences $Preferences -Policy $Policy

    Set-PrivacyResult "QBIT_BOUND_TO_TUN0" ($Preferences.current_network_interface -eq $InterfaceName) "qBittorrent interface binding checked"
    Set-PrivacyResult "QBIT_UPNP_DISABLED" (-not [bool]$Preferences.upnp) "router UPnP/NAT-PMP preference checked"
    Set-PrivacyResult "QBIT_WEBUI_UPNP_DISABLED" (-not [bool]$Preferences.web_ui_upnp) "WebUI UPnP preference checked"
    $AuthBypassDisabled = (-not [bool]$Preferences.bypass_local_auth) -and (-not [bool]$Preferences.bypass_auth_subnet_whitelist_enabled)
    Set-PrivacyResult "QBIT_AUTH_BYPASS_DISABLED" $AuthBypassDisabled "local/subnet authentication bypass preferences checked"
    Set-PrivacyResult "QBIT_CSRF_ENABLED" ([bool]$Preferences.web_ui_csrf_protection_enabled) "CSRF protection preference checked"
    Set-PrivacyResult "QBIT_CLICKJACKING_ENABLED" ([bool]$Preferences.web_ui_clickjacking_protection_enabled) "clickjacking protection preference checked"
    Set-PrivacyResult "QBIT_HOST_HEADER_VALIDATION_ENABLED" ([bool]$Preferences.web_ui_host_header_validation_enabled) "Host-header validation preference checked"
  }
  catch {
    foreach ($Name in @(
      "QBIT_BOUND_TO_TUN0", "QBIT_UPNP_DISABLED", "QBIT_WEBUI_UPNP_DISABLED",
      "QBIT_AUTH_BYPASS_DISABLED", "QBIT_CSRF_ENABLED", "QBIT_CLICKJACKING_ENABLED",
      "QBIT_HOST_HEADER_VALIDATION_ENABLED"
    )) {
      Set-PrivacyResult $Name $false "qBittorrent policy could not be verified: $($_.Exception.Message)"
    }
  }

  $Ipv6Disabled = Test-IPv6DisabledRuntime
  Set-PrivacyResult "IPV6_DISABLED" $Ipv6Disabled $(if ($Ipv6Disabled) { "IPv6 sysctls are disabled and an IPv6 public probe failed as expected" } else { "IPv6 disablement could not be proven" })

  try {
    $ComposeText = Get-ComposeConfigText
    Set-PrivacyResult "ENCRYPTED_DNS_POLICY" (Test-EncryptedDnsPolicy -ComposeText $ComposeText) "effective Compose DNS policy checked"
    Set-PrivacyResult "NO_LAN_EGRESS_EXCEPTION" (Test-NoLanEgressException -ComposeText $ComposeText) "effective Compose configuration checked for broad LAN egress"
  }
  catch {
    Set-PrivacyResult "ENCRYPTED_DNS_POLICY" $false "effective Compose configuration could not be verified"
    Set-PrivacyResult "NO_LAN_EGRESS_EXCEPTION" $false "effective Compose configuration could not be verified"
  }

  $HostIp = Get-HostPublicIp
  $InitialVpnIp = Get-VpnPublicIp
  $VpnIpResolved = -not [string]::IsNullOrWhiteSpace($InitialVpnIp)
  Set-PrivacyResult "VPN_IP_RESOLVES" $VpnIpResolved $(if ($VpnIpResolved) { "VPN namespace resolved a valid public IP" } else { "VPN namespace public IP could not be resolved" })

  $IpsDiffer = $HostIp -and $InitialVpnIp -and ($HostIp -ne $InitialVpnIp)
  Set-PrivacyResult "VPN_IP_DIFFERS_FROM_HOST" $IpsDiffer $(if ($IpsDiffer) { "VPN and host public IPs differ" } else { "VPN/host public IP difference could not be proven" })

  try {
    $InitialStatus = Get-GluetunVpnStatus
    if ($InitialStatus -ne "running") {
      throw "Gluetun control API reports VPN status '$InitialStatus' before the kill-switch test."
    }

    if (-not (Test-DnsProbeToolAvailable)) {
      throw "nslookup is unavailable in the Gluetun container; DNS kill-switch behavior cannot be proven without a working probe."
    }

    if (-not (Test-NamespaceDnsConnectivity)) {
      throw "Namespace DNS resolution does not work while the VPN is healthy; refusing to treat an outage-time DNS failure as kill-switch proof."
    }

    $DirectPublicDnsReachableWhileHealthy = Test-DirectPublicDnsConnectivity

    Set-GluetunVpnStatus -Status "stopped"
    $VpnWasStopped = $true
    if (-not (Wait-GluetunVpnStatus -Expected "stopped" -TimeoutSec 45)) {
      throw "VPN did not reach stopped state within the test timeout."
    }

    if (-not (Test-ContainerRunning -ContainerName "gluetun")) {
      throw "Gluetun container stopped during the VPN-only kill-switch test; this does not prove the required in-container firewall behavior."
    }

    $TcpStillWorks = Test-ExternalTcpConnectivity
    Set-PrivacyResult "KILLSWITCH_BLOCKS_TCP" (-not $TcpStillWorks) $(if ($TcpStillWorks) { "public HTTPS remained reachable with VPN stopped" } else { "public HTTPS was blocked while the Gluetun container remained alive" })

    $NamespaceDnsStillWorks = Test-NamespaceDnsConnectivity
    $DirectPublicDnsStillWorks = Test-DirectPublicDnsConnectivity

    # Gluetun's local DNS service may continue answering cached/local requests
    # while the VPN transport is stopped. The leak property we need to prove is
    # that the namespace cannot send DNS directly to an external resolver.
    $DnsBlocked = -not $DirectPublicDnsStillWorks
    if ($DnsBlocked) {
      $DnsDetail = if ($NamespaceDnsStillWorks) {
        "direct public-resolver DNS egress was blocked with VPN stopped; Gluetun local DNS remained responsive"
      }
      else {
        "normal namespace DNS and direct public-resolver DNS egress were blocked with VPN stopped"
      }
      Set-PrivacyResult "KILLSWITCH_BLOCKS_DNS" $true $DnsDetail
    }
    else {
      Set-PrivacyResult "KILLSWITCH_BLOCKS_DNS" $false "direct public-resolver DNS remained reachable with VPN stopped"
    }
  }
  catch {
    if (-not $Results.Contains("KILLSWITCH_BLOCKS_TCP")) {
      Set-PrivacyResult "KILLSWITCH_BLOCKS_TCP" $false "kill-switch test could not complete: $($_.Exception.Message)"
    }
    if (-not $Results.Contains("KILLSWITCH_BLOCKS_DNS")) {
      Set-PrivacyResult "KILLSWITCH_BLOCKS_DNS" $false "kill-switch test could not complete: $($_.Exception.Message)"
    }
  }
  finally {
    $RecoveryAttempted = $true
    try {
      if ($VpnWasStopped -or ((Get-GluetunVpnStatus) -ne "running")) {
        Set-GluetunVpnStatus -Status "running"
      }

      $StatusRecovered = Wait-GluetunVpnStatus -Expected "running" -TimeoutSec 90
      $HealthRecovered = Wait-GluetunHealth -Expected "healthy" -TimeoutSec 90
      $RecoveredIp = if ($StatusRecovered -and $HealthRecovered) { Get-VpnPublicIp } else { $null }
      $RecoveryPassed = $StatusRecovered -and $HealthRecovered -and $RecoveredIp -and $HostIp -and ($RecoveredIp -ne $HostIp)
      Set-PrivacyResult "VPN_RECOVERY_SUCCEEDS" $RecoveryPassed $(if ($RecoveryPassed) { "VPN recovered healthy public connectivity through an IP different from the host" } else { "VPN recovery could not be fully proven" })
      $VpnWasStopped = $false
    }
    catch {
      Set-PrivacyResult "VPN_RECOVERY_SUCCEEDS" $false "VPN restoration failed: $($_.Exception.Message)"
    }
  }
}
catch {
  $RunnerFailure = $_.Exception.Message
}
finally {
  if ($VpnWasStopped -and -not $RecoveryAttempted) {
    try {
      Set-GluetunVpnStatus -Status "running"
      [void](Wait-GluetunVpnStatus -Expected "running" -TimeoutSec 90)
      [void](Wait-GluetunHealth -Expected "healthy" -TimeoutSec 90)
    }
    catch {
      $RunnerFailure = "Privacy test failed and emergency VPN restoration also failed."
    }
  }
}

foreach ($Name in $MandatoryNames) {
  if (-not $Results.Contains($Name)) {
    $Detail = if ($RunnerFailure) { "not completed: $RunnerFailure" } else { "mandatory check did not run" }
    Set-PrivacyResult $Name $false $Detail
  }
}

$OrderedResults = @($MandatoryNames | ForEach-Object { $Results[$_] })
$OverallPassed = (@($OrderedResults | Where-Object { -not $_.passed }).Count -eq 0)
$Payload = [ordered]@{
  passed = $OverallPassed
  timestamp_utc = (Get-Date).ToUniversalTime().ToString("o")
  tests = $OrderedResults
}

if ($Json) {
  $Payload | ConvertTo-Json -Depth 6
}
else {
  foreach ($Result in $OrderedResults) {
    $Prefix = if ($Result.passed) { "[PASS]" } else { "[FAIL]" }
    Write-Host "$Prefix $($Result.name) - $($Result.detail)"
  }

  if ($OverallPassed) {
    Write-Host "ALL PRIVACY TESTS PASSED"
  }
  else {
    Write-Host "PRIVACY TESTS FAILED"
  }
}

if ($OverallPassed) { exit 0 } else { exit 1 }
