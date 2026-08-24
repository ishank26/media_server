[CmdletBinding()]
param(
  [ValidateRange(1, 1048576)]
  [int]$MinimumDownloadFreeGiB = 200
)

$ErrorActionPreference = "Stop"

. "$PSScriptRoot\common.ps1"

function Convert-SabSizeToBytes([string]$Value) {
  if ($Value -notmatch '^\s*(?<number>[0-9]+(?:\.[0-9]+)?)\s*(?<unit>B|K|KB|M|MB|G|GB|T|TB)\s*$') {
    throw "Unexpected SABnzbd size format '$Value'."
  }

  $Factor = switch ($Matches.unit.ToUpperInvariant()) {
    'B'  { 1 }
    'K'  { 1KB }
    'KB' { 1KB }
    'M'  { 1MB }
    'MB' { 1MB }
    'G'  { 1GB }
    'GB' { 1GB }
    'T'  { 1TB }
    'TB' { 1TB }
    default { throw "Unsupported SABnzbd size unit '$($Matches.unit)'." }
  }

  return [int64]([double]$Matches.number * $Factor)
}

try {
  $Root = Get-MediaServerRoot
  $IniPath = Join-Path $Root "config\sabnzbd\sabnzbd.ini"
  if (-not (Test-Path -LiteralPath $IniPath -PathType Leaf)) {
    throw "SABnzbd configuration is missing: $IniPath"
  }

  $Settings = @{}
  $ApiKey = $null
  foreach ($Line in Get-Content -LiteralPath $IniPath) {
    if ($Line -match '^\s*api_key\s*=\s*(?<value>.+?)\s*$') {
      $ApiKey = $Matches.value.Trim()
      continue
    }
    if ($Line -match '^\s*(?<key>download_dir|complete_dir|download_free|complete_free|fulldisk_autoresume)\s*=\s*(?<value>.+?)\s*$') {
      $Settings[$Matches.key] = $Matches.value.Trim()
    }
  }

  if ([string]::IsNullOrWhiteSpace($ApiKey)) {
    throw "SABnzbd API key is missing from protected configuration."
  }
  if ($Settings['download_dir'] -ne '/data/downloads/incomplete') {
    throw "SABnzbd download_dir must be exactly /data/downloads/incomplete."
  }
  Write-Host "[PASS] SAB_INCOMPLETE_DIRECTORY_CANONICAL"
  if ($Settings['complete_dir'] -ne '/data/downloads/complete') {
    throw "SABnzbd complete_dir must be exactly /data/downloads/complete."
  }
  Write-Host "[PASS] SAB_COMPLETE_DIRECTORY_CANONICAL"
  if (-not $Settings.ContainsKey('download_free')) {
    throw "SABnzbd download_free is not configured."
  }

  $ConfiguredGuardBytes = Convert-SabSizeToBytes $Settings['download_free']
  $RequiredGuardBytes = [int64]$MinimumDownloadFreeGiB * 1GB
  if ($ConfiguredGuardBytes -lt $RequiredGuardBytes) {
    throw "SABnzbd download_free is below the $MinimumDownloadFreeGiB GiB policy minimum."
  }
  Write-Host "[PASS] SAB_DOWNLOAD_FREE_GUARD"

  if (-not $Settings.ContainsKey('complete_free')) {
    throw "SABnzbd complete_free is not configured."
  }
  $ConfiguredCompleteGuardBytes = Convert-SabSizeToBytes $Settings['complete_free']
  if ($ConfiguredCompleteGuardBytes -lt $RequiredGuardBytes) {
    throw "SABnzbd complete_free is below the $MinimumDownloadFreeGiB GiB policy minimum."
  }
  Write-Host "[PASS] SAB_COMPLETE_UNPACK_FREE_GUARD"

  if ($Settings['fulldisk_autoresume'] -ne '1') {
    throw "SABnzbd full-disk auto-resume is disabled."
  }
  Write-Host "[PASS] SAB_FULL_DISK_AUTO_RESUME"

  $ApiBase = "http://127.0.0.1:8081/api?output=json&apikey=$([uri]::EscapeDataString($ApiKey))"
  $Queue = Invoke-RestMethod -Uri "$ApiBase&mode=queue"
  $Categories = Invoke-RestMethod -Uri "$ApiBase&mode=get_cats"
  $RequiredCategories = @('radarr', 'sonarr', 'books')
  $MissingCategories = @($RequiredCategories | Where-Object { $_ -notin @($Categories.categories) })
  if ($MissingCategories.Count -gt 0) {
    throw "SABnzbd category configuration is missing: $($MissingCategories -join ', ')"
  }
  Write-Host "[PASS] SAB_REQUIRED_CATEGORIES"

  $DriveRoot = [System.IO.Path]::GetPathRoot([System.IO.Path]::GetFullPath($Root))
  $Drive = New-Object System.IO.DriveInfo($DriveRoot)
  if ($Drive.AvailableFreeSpace -lt $ConfiguredGuardBytes -and -not [bool]$Queue.queue.paused) {
    throw "SABnzbd queue is running below its configured free-space guard."
  }
  if ($Drive.AvailableFreeSpace -lt $ConfiguredGuardBytes) {
    Write-Host "[PASS] SAB_QUEUE_PAUSED_BELOW_GUARD"
  }
  else {
    Write-Host "[PASS] SAB_DISK_SPACE_ABOVE_GUARD"
  }

  Write-Host "ALL SABNZBD STORAGE POLICY CHECKS PASSED"
  exit 0
}
catch {
  Write-Error "SABnzbd storage policy test failed: $($_.Exception.Message)"
  exit 1
}
