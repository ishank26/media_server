[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$ComposePath = Join-Path $RepoRoot "docker-compose.yml"
$VersionsPath = Join-Path $RepoRoot "docs\container-versions.md"

if (-not (Test-Path -LiteralPath $ComposePath -PathType Leaf)) {
  throw "docker-compose.yml was not found."
}
if (-not (Test-Path -LiteralPath $VersionsPath -PathType Leaf)) {
  throw "docs/container-versions.md was not found."
}

$Images = @{}
$CurrentService = $null
foreach ($Line in Get-Content -LiteralPath $ComposePath) {
  if ($Line -match '^  ([A-Za-z0-9_-]+):\s*$') {
    $CurrentService = $Matches[1]
    continue
  }

  if ($CurrentService -and $Line -match '^    image:\s*(\S+)\s*$') {
    $Images[$CurrentService] = $Matches[1]
  }
}

$Required = @("gluetun", "qbittorrent")
$VersionsText = Get-Content -LiteralPath $VersionsPath -Raw
$Failed = $false

foreach ($Service in $Required) {
  if (-not $Images.ContainsKey($Service)) {
    Write-Host "[FAIL] $Service image reference is missing"
    $Failed = $true
    continue
  }

  $Reference = [string]$Images[$Service]
  if ($Reference -match '(^|:)latest($|@)' -or $Reference -notmatch '@sha256:[0-9a-f]{64}$') {
    Write-Host "[FAIL] $Service image is not pinned to an immutable sha256 digest"
    $Failed = $true
    continue
  }

  if ($VersionsText -notmatch [regex]::Escape($Reference)) {
    Write-Host "[FAIL] $Service pinned image is not recorded in docs/container-versions.md"
    $Failed = $true
    continue
  }

  Write-Host "[PASS] $Service immutable image pin recorded"
}

if ($Failed) {
  Write-Host "IMAGE PINNING TESTS FAILED"
  exit 1
}

Write-Host "ALL SECURITY-CRITICAL IMAGE PINNING TESTS PASSED"
exit 0
