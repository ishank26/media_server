[CmdletBinding()]
param(
  [Parameter(Mandatory = $true)]
  [ValidateSet("qbittorrent-api-key", "sabnzbd-api-key", "radarr-api-key", "sonarr-api-key")]
  [string]$Name
)

$ErrorActionPreference = "Stop"

. "$PSScriptRoot\common.ps1"

$SecretDirectory = Join-Path (Get-MediaServerSecretsRoot) "homepage"
New-Item -ItemType Directory -Force -Path $SecretDirectory | Out-Null

$SecureValue = Read-Host "Enter $Name" -AsSecureString
$Credential = New-Object System.Management.Automation.PSCredential("monitoring", $SecureValue)
$PlainValue = $Credential.GetNetworkCredential().Password
if ([string]::IsNullOrWhiteSpace($PlainValue)) {
  throw "Secret value cannot be empty."
}

$Path = Join-Path $SecretDirectory $Name
Set-Content -LiteralPath $Path -Value $PlainValue -NoNewline
$PlainValue = $null
$Credential = $null
$SecureValue = $null

$Identity = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$Icacls = Get-Command icacls.exe -ErrorAction SilentlyContinue
if ($Icacls) {
  & $Icacls.Source $Path /inheritance:r /grant:r "${Identity}:F" "SYSTEM:F" | Out-Null
  if ($LASTEXITCODE -ne 0) {
    throw "Failed to apply restrictive ACLs to $Path"
  }
}

Write-Host "Saved protected monitoring secret: $Name"
