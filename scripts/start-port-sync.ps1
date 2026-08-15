[CmdletBinding()]
param(
  [ValidateRange(30, 3600)]
  [int]$IntervalSeconds = 60
)

$ErrorActionPreference = "Stop"

. "$PSScriptRoot\common.ps1"
. "$PSScriptRoot\lib\port-sync.ps1"

if (-not (Test-PortForwardingEnabled)) {
  Write-Host "Port forwarding is disabled; background port synchronization was not started."
  exit 0
}

$SecretRoot = Join-Path (Get-MediaServerSecretsRoot) "gluetun"
foreach ($Required in @("port-sync-api-key", "port-sync-curl.conf", "control-auth.toml")) {
  $Path = Join-Path $SecretRoot $Required
  if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
    throw "Required port-sync control file is missing: $Path"
  }
}

$StateDir = Join-Path (Get-MediaServerRoot) "config\port-sync"
$PidPath = Join-Path $StateDir "port-sync.pid"
New-Item -ItemType Directory -Force -Path $StateDir | Out-Null

if (Test-Path -LiteralPath $PidPath -PathType Leaf) {
  $ExistingPidText = (Get-Content -LiteralPath $PidPath -Raw).Trim()
  $ExistingPid = 0
  if ([int]::TryParse($ExistingPidText, [ref]$ExistingPid)) {
    $Existing = Get-Process -Id $ExistingPid -ErrorAction SilentlyContinue
    if ($Existing) {
      $ProcessInfo = Get-CimInstance Win32_Process -Filter "ProcessId=$ExistingPid" -ErrorAction SilentlyContinue
      if ($ProcessInfo -and $ProcessInfo.CommandLine -match 'port-sync-loop\.ps1') {
        Write-Host "Port synchronization loop is already running with PID $ExistingPid."
        exit 0
      }
    }
  }
  Remove-Item -LiteralPath $PidPath -Force -ErrorAction SilentlyContinue
}

$PowerShellExe = $null
foreach ($Candidate in @(
  (Join-Path $PSHOME "powershell.exe"),
  (Join-Path $PSHOME "pwsh.exe")
)) {
  if (Test-Path -LiteralPath $Candidate -PathType Leaf) {
    $PowerShellExe = $Candidate
    break
  }
}
if (-not $PowerShellExe) {
  $Command = Get-Command powershell.exe -ErrorAction SilentlyContinue
  if (-not $Command) { $Command = Get-Command pwsh.exe -ErrorAction SilentlyContinue }
  if ($Command) { $PowerShellExe = $Command.Source }
}
if (-not $PowerShellExe) {
  throw "Could not locate PowerShell to start the background port synchronization loop."
}

$LoopPath = Join-Path $PSScriptRoot "port-sync-loop.ps1"
$ArgumentLine = "-NoProfile -ExecutionPolicy Bypass -File `"$LoopPath`" -IntervalSeconds $IntervalSeconds"
$Process = Start-Process -FilePath $PowerShellExe -ArgumentList $ArgumentLine -WindowStyle Hidden -PassThru
Start-Sleep -Milliseconds 750
if ($Process.HasExited) {
  throw "Port synchronization loop exited immediately with code $($Process.ExitCode)."
}

Set-Content -LiteralPath $PidPath -Value $Process.Id -NoNewline
Write-Host "Started background qBittorrent port synchronization loop with PID $($Process.Id)."
