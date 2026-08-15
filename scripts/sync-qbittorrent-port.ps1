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
. "$PSScriptRoot\lib\port-sync.ps1"

try {
  [void](Invoke-QbittorrentPortSync -Credential $Credential -CredentialPath $CredentialPath -BaseUri $BaseUri -InterfaceName $InterfaceName)
  exit 0
}
catch {
  Write-Error "qBittorrent port synchronization failed: $($_.Exception.Message)"
  exit 1
}
