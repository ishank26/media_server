[CmdletBinding()]
param(
  [switch]$RotatePrivacyKey
)

$ErrorActionPreference = "Stop"

. "$PSScriptRoot\common.ps1"

$SecretRoot = Join-Path (Get-MediaServerSecretsRoot) "gluetun"
$KeyPath = Join-Path $SecretRoot "privacy-test-api-key"
$AuthPath = Join-Path $SecretRoot "control-auth.toml"
$CurlConfigPath = Join-Path $SecretRoot "privacy-test-curl.conf"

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

if ($RotatePrivacyKey -or -not (Test-Path -LiteralPath $KeyPath -PathType Leaf)) {
  $PrivacyKey = New-Base58Key
  Set-Content -LiteralPath $KeyPath -Value $PrivacyKey -NoNewline
}
else {
  $PrivacyKey = (Get-Content -LiteralPath $KeyPath -Raw).Trim()
  if ([string]::IsNullOrWhiteSpace($PrivacyKey)) {
    throw "Existing privacy-test API key file is empty: $KeyPath"
  }
}

$AuthConfig = @"
[[roles]]
name = "privacy-test"
routes = ["GET /v1/vpn/status", "PUT /v1/vpn/status", "GET /v1/publicip/ip"]
auth = "apikey"
apikey = "$PrivacyKey"
"@
Set-Content -LiteralPath $AuthPath -Value $AuthConfig -NoNewline

$CurlConfig = @"
header = "X-API-Key: $PrivacyKey"
"@
Set-Content -LiteralPath $CurlConfigPath -Value $CurlConfig -NoNewline

$Identity = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$Icacls = Get-Command icacls.exe -ErrorAction SilentlyContinue
if ($Icacls) {
  foreach ($Path in @($KeyPath, $AuthPath, $CurlConfigPath)) {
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
Write-Host "Configured least-privilege Gluetun privacy-test control authentication under $SecretRoot"
Write-Host "Control port 8000 remains internal-only and is not published by Compose."
