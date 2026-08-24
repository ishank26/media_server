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
  $Policy = [ordered]@{}
  foreach ($Entry in (Get-QbittorrentSecurityPolicy -InterfaceName $InterfaceName).GetEnumerator()) {
    $Policy[$Entry.Key] = $Entry.Value
  }
  foreach ($Entry in (Get-QbittorrentDownloadPathPolicy).GetEnumerator()) {
    $Policy[$Entry.Key] = $Entry.Value
  }
  $Preferences = Get-QbittorrentPreferences -Session $Session -BaseUri $BaseUri
  Assert-QbittorrentPolicySupported -Preferences $Preferences -Policy $Policy

  $Drift = @(Get-QbittorrentPolicyDrift -Preferences $Preferences -Policy $Policy)
  foreach ($Key in $Policy.Keys) {
    $Mismatch = @($Drift | Where-Object { $_.Key -eq $Key })
    if ($Mismatch.Count -eq 0) {
      Write-Host "[PASS] $Key"
    }
    else {
      Write-Host "[FAIL] $Key"
    }
  }

  if ($Drift.Count -gt 0) {
    Write-Error "qBittorrent security or download-path policy drift detected: $($Drift.Key -join ', ')"
    exit 1
  }

  Write-Host "ALL QBITTORRENT SECURITY AND DOWNLOAD-PATH POLICY CHECKS PASSED"
  exit 0
}
catch {
  Write-Error "qBittorrent policy test failed: $($_.Exception.Message)"
  exit 1
}
