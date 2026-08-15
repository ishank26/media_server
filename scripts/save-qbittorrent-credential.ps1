[CmdletBinding()]
param(
  [PSCredential]$Credential,
  [string]$Path
)

$ErrorActionPreference = "Stop"

. "$PSScriptRoot\common.ps1"

if (-not $Path) {
  $Path = Join-Path (Get-MediaServerSecretsRoot) "qbittorrent\credential.xml"
}

if (-not $Credential) {
  $Credential = Get-Credential -UserName "admin" -Message "qBittorrent Web UI credential"
}

$Parent = Split-Path -Parent $Path
New-Item -ItemType Directory -Force -Path $Parent | Out-Null

$Credential | Export-Clixml -LiteralPath $Path

$Identity = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$Icacls = Get-Command icacls.exe -ErrorAction SilentlyContinue
if ($Icacls) {
  & $Icacls.Source $Path /inheritance:r /grant:r "${Identity}:F" "SYSTEM:F" | Out-Null
  if ($LASTEXITCODE -ne 0) {
    Remove-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
    throw "Failed to apply restrictive ACLs to qBittorrent credential file."
  }
}
else {
  Write-Warning "icacls.exe was not found; verify the credential file ACL manually before use."
}

Write-Host "Saved DPAPI-protected qBittorrent credential to $Path"
Write-Host "The file is bound to the Windows user/computer context that created it."
