[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"

. "$PSScriptRoot\common.ps1"

$StateDir = Join-Path (Get-MediaServerRoot) "config\port-sync"
$PidPath = Join-Path $StateDir "port-sync.pid"
if (-not (Test-Path -LiteralPath $PidPath -PathType Leaf)) {
  Write-Host "No background port synchronization PID file is present."
  exit 0
}

$PidText = (Get-Content -LiteralPath $PidPath -Raw).Trim()
$ProcessId = 0
if (-not [int]::TryParse($PidText, [ref]$ProcessId)) {
  Remove-Item -LiteralPath $PidPath -Force
  Write-Warning "Removed invalid port synchronization PID file."
  exit 0
}

$Process = Get-Process -Id $ProcessId -ErrorAction SilentlyContinue
if (-not $Process) {
  Remove-Item -LiteralPath $PidPath -Force
  Write-Host "Port synchronization process was already stopped."
  exit 0
}

$ProcessInfo = Get-CimInstance Win32_Process -Filter "ProcessId=$ProcessId" -ErrorAction SilentlyContinue
if (-not $ProcessInfo -or $ProcessInfo.CommandLine -notmatch 'port-sync-loop\.ps1') {
  Remove-Item -LiteralPath $PidPath -Force
  Write-Warning "PID $ProcessId does not belong to the repository port-sync loop; it was not terminated."
  exit 0
}

Stop-Process -Id $ProcessId -Force
Remove-Item -LiteralPath $PidPath -Force
Write-Host "Stopped background qBittorrent port synchronization loop."
