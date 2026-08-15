[CmdletBinding()]
param(
  [switch]$RotatePrivacyKey
)

$ErrorActionPreference = "Stop"

. "$PSScriptRoot\common.ps1"

$SecretRoot = Join-Path (Get-MediaServerSecretsRoot) "gluetun"
$PrivacyKeyPath = Join-Path $SecretRoot "privacy-test-api-key"
$PortSyncKeyPath = Join-Path $SecretRoot "port-sync-api-key"
$AuthPath = Join-Path $SecretRoot "control-auth.toml"
$PrivacyCurlConfigPath = Join-Path $SecretRoot "privacy-test-curl.conf"
$PortSyncCurlConfigPath = Join-Path $SecretRoot "port-sync-curl.conf"

New-Item -ItemType Directory -Force -Path $SecretRoot | Out-Null

function New-Base58Key {
  $Alphabet = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
  $Bytes = New-Object byte[] 32
  $Rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
  try {
    $Rng.GetBytes($Bytes)
  }
  finally {
    $Rng.Dispose()
  }

  $Builder = New-Object System.Text.StringBuilder
  foreach ($Byte in $Bytes) {
    [void]$Builder.Append($Alphabet[$Byte % $Alphabet.Length])
  }
  return $Builder.ToString()
}

if ($RotatePrivacyKey -or -not (Test-Path -LiteralPath $PrivacyKeyPath -PathType Leaf)) {
  $PrivacyKey = New-Base58Key
  Set-Content -LiteralPath $PrivacyKeyPath -Value $PrivacyKey -NoNewline
}
else {
  $PrivacyKey = (Get-Content -LiteralPath $PrivacyKeyPath -Raw).Trim()
  if ([string]::IsNullOrWhiteSpace($PrivacyKey)) {
    throw "Existing privacy-test API key file is empty: $PrivacyKeyPath"
  }
}

$AuthLines = [System.Collections.Generic.List[string]]::new()
$AuthLines.Add('[[roles]]')
$AuthLines.Add('name = "privacy-test"')
$AuthLines.Add('routes = ["GET /v1/vpn/status", "PUT /v1/vpn/status", "GET /v1/publicip/ip"]')
$AuthLines.Add('auth = "apikey"')
$AuthLines.Add("apikey = `"$PrivacyKey`"")

$CurlLines = @("header = `"X-API-Key: $PrivacyKey`"")
Set-Content -LiteralPath $PrivacyCurlConfigPath -Value $CurlLines -NoNewline

$PortSyncKey = $null
if (Test-Path -LiteralPath $PortSyncKeyPath -PathType Leaf) {
  $PortSyncKey = (Get-Content -LiteralPath $PortSyncKeyPath -Raw).Trim()
  if ([string]::IsNullOrWhiteSpace($PortSyncKey)) {
    throw "Existing port-sync API key file is empty: $PortSyncKeyPath"
  }
  if ($PortSyncKey -eq $PrivacyKey) {
    throw "Privacy-test and port-sync API keys must be distinct. Rotate one of the credentials."
  }

  $AuthLines.Add('')
  $AuthLines.Add('[[roles]]')
  $AuthLines.Add('name = "port-sync"')
  $AuthLines.Add('routes = ["GET /v1/portforward"]')
  $AuthLines.Add('auth = "apikey"')
  $AuthLines.Add("apikey = `"$PortSyncKey`"")

  $PortCurlLines = @("header = `"X-API-Key: $PortSyncKey`"")
  Set-Content -LiteralPath $PortSyncCurlConfigPath -Value $PortCurlLines -NoNewline
}
elseif (Test-Path -LiteralPath $PortSyncCurlConfigPath) {
  Remove-Item -LiteralPath $PortSyncCurlConfigPath -Force
}

Set-Content -LiteralPath $AuthPath -Value $AuthLines

$Identity = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$Icacls = Get-Command icacls.exe -ErrorAction SilentlyContinue
if ($Icacls) {
  $ProtectedPaths = @($PrivacyKeyPath, $AuthPath, $PrivacyCurlConfigPath, $PortSyncKeyPath, $PortSyncCurlConfigPath) |
    Where-Object { Test-Path -LiteralPath $_ -PathType Leaf }
  foreach ($Path in $ProtectedPaths) {
    & $Icacls.Source $Path /inheritance:r /grant:r "${Identity}:F" "SYSTEM:F" | Out-Null
    if ($LASTEXITCODE -ne 0) {
      throw "Failed to apply restrictive ACLs to Gluetun control secret file: $Path"
    }
  }
}
else {
  Write-Warning "icacls.exe was not found; verify restrictive ACLs manually on $SecretRoot before starting Gluetun."
}

$PrivacyKey = $null
$PortSyncKey = $null
Write-Host "Configured least-privilege Gluetun control authentication under $SecretRoot"
Write-Host "Privacy-test role: VPN status read/write and public-IP read only."
if (Test-Path -LiteralPath $PortSyncKeyPath -PathType Leaf) {
  Write-Host "Port-sync role: GET /v1/portforward only."
}
Write-Host "Control port 8000 remains internal-only and is not published by Compose."
