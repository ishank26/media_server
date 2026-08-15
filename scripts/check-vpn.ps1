[CmdletBinding()]
param(
  [switch]$Json,
  [PSCredential]$Credential,
  [string]$CredentialPath
)

$ErrorActionPreference = "Stop"

Write-Warning "scripts/check-vpn.ps1 is a compatibility wrapper. The authoritative security check is scripts/verify-privacy.ps1."

$Arguments = @{}
if ($Json) { $Arguments.Json = $true }
if ($Credential) { $Arguments.Credential = $Credential }
if ($CredentialPath) { $Arguments.CredentialPath = $CredentialPath }

& "$PSScriptRoot\verify-privacy.ps1" @Arguments
exit $LASTEXITCODE
