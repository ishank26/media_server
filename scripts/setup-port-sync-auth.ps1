[CmdletBinding()]
param(
  [switch]$RotatePortSyncKey
)

$ErrorActionPreference = "Stop"

. "$PSScriptRoot\common.ps1"

$SecretRoot = Join-Path (Get-MediaServerSecretsRoot) "gluetun"
$PortSyncKeyPath = Join-Path $SecretRoot "port-sync-api-key"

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

if ($RotatePortSyncKey -or -not (Test-Path -LiteralPath $PortSyncKeyPath -PathType Leaf)) {
  $PortSyncKey = New-Base58Key
  Set-Content -LiteralPath $PortSyncKeyPath -Value $PortSyncKey -NoNewline
  $PortSyncKey = $null
}

# This is an in-process PowerShell script; terminating errors propagate under
# ErrorActionPreference=Stop, so a stale native LASTEXITCODE is not used here.
& "$PSScriptRoot\setup-gluetun-control-auth.ps1"

Write-Host "Configured a distinct least-privilege Gluetun port-sync credential."
Write-Host "Restart/recreate Gluetun after rotating control credentials so the auth configuration is reloaded."
