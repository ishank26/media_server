[CmdletBinding()]
param(
  [PSCredential]$Credential,
  [string]$CredentialPath,
  [string]$BaseUri = "http://127.0.0.1:8080",
  [string]$InterfaceName = "tun0"
)

$ErrorActionPreference = "Stop"

. "$PSScriptRoot\common.ps1"
. "$PSScriptRoot\lib\qbittorrent-api.ps1"

try {
  $ResolvedCredential = Resolve-QbittorrentCredential -Credential $Credential -CredentialPath $CredentialPath
  Assert-QbittorrentRuntimeReady -InterfaceName $InterfaceName
  $Session = Connect-QbittorrentWebApi -Credential $ResolvedCredential -BaseUri $BaseUri
  $Policy = Get-QbittorrentSecurityPolicy -InterfaceName $InterfaceName
  $Before = Get-QbittorrentPreferences -Session $Session -BaseUri $BaseUri
  Assert-QbittorrentPolicySupported -Preferences $Before -Policy $Policy

  $Drift = @(Get-QbittorrentPolicyDrift -Preferences $Before -Policy $Policy)
  if ($Drift.Count -eq 0) {
    Write-Host "qBittorrent security policy already compliant; no changes required."
    exit 0
  }

  $Patch = @{}
  foreach ($Item in $Drift) {
    $Patch[$Item.Key] = $Policy[$Item.Key]
  }

  Write-Host "Applying qBittorrent security policy to $($Drift.Count) drifted setting(s): $($Drift.Key -join ', ')"
  Set-QbittorrentPreferences -Session $Session -Preferences $Patch -BaseUri $BaseUri

  $After = Get-QbittorrentPreferences -Session $Session -BaseUri $BaseUri
  Assert-QbittorrentPolicySupported -Preferences $After -Policy $Policy
  $Remaining = @(Get-QbittorrentPolicyDrift -Preferences $After -Policy $Policy)
  if ($Remaining.Count -gt 0) {
    throw "qBittorrent security policy verification failed after update: $($Remaining.Key -join ', ')"
  }

  Write-Host "qBittorrent security policy enforced and verified."
  exit 0
}
catch {
  Write-Error "qBittorrent hardening failed: $($_.Exception.Message)"
  exit 1
}
