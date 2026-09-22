[CmdletBinding()]param()
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot\common.ps1"
. "$PSScriptRoot\lib\plex-connectivity.ps1"
$Cases = @(
  @{ issues=@(); expected='READY' },
  @{ issues=@('LOW_STORAGE'); expected='DEGRADED' },
  @{ issues=@('STALE_BIND_IP'); expected='ERROR' },
  @{ issues=@('PLEX_ACCOUNT_OFFLINE'); expected='ERROR' },
  @{ issues=@('LOW_STORAGE','PLEX_LAN_UNREACHABLE'); expected='ERROR' }
)
foreach ($Case in $Cases) {
  $Actual = Resolve-PlexConnectivityState -Issues $Case.issues
  if ($Actual -ne $Case.expected) { Write-Error "Expected $($Case.expected), got $Actual for $($Case.issues -join ',')."; exit 1 }
}
$Text = Get-Content -Raw "$PSScriptRoot\lib\plex-connectivity.ps1"
$Required = @('STALE_BIND_IP','NETWORK_NOT_PRIVATE','FIREWALL_RULES_MISSING_OR_STALE','NATIVE_PLEX_COMPETING','PLEX_PORT_BINDINGS_STALE','PLEX_LAN_UNREACHABLE','PLEX_ACCOUNT_OFFLINE','LOW_STORAGE')
$Missing = @($Required | Where-Object { $Text -notmatch [regex]::Escape($_) })
if ($Missing.Count) { Write-Error "Missing recovery classifications: $($Missing -join ', ')"; exit 1 }
Write-Host '[PASS] Plex recovery classifications and severity transitions are complete.'
exit 0
