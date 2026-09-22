[CmdletBinding()]
param(
  [switch]$Repair,
  [switch]$Json,
  [switch]$SkipAccountCheck,
  [ValidateRange(1,1048576)][int]$MinimumFreeGiB = 10
)
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot\common.ps1"
. "$PSScriptRoot\lib\plex-connectivity.ps1"

function Set-EnvValue([string]$Name, [string]$Value) {
  $Path = Join-Path (Split-Path -Parent $PSScriptRoot) '.env'
  $Lines = @($(if (Test-Path -LiteralPath $Path) { Get-Content -LiteralPath $Path } else { @() }))
  $Found = $false
  $Lines = @($Lines | ForEach-Object { if ($_ -match "^\s*$([regex]::Escape($Name))=") { $Found = $true; "$Name=$Value" } else { $_ } })
  if (-not $Found) { $Lines += "$Name=$Value" }
  [IO.File]::WriteAllLines($Path, $Lines, [Text.UTF8Encoding]::new($false))
}

function Refresh-PlexClaim {
  param([Parameter(Mandatory=$true)][string]$MachineIdentifier)
  $Docker = Get-DockerCommand
  $Preferences = ((& $Docker exec plex sh -lc 'cat /config/Library/Application\ Support/Plex\ Media\ Server/Preferences.xml') -join "`n")
  $TokenMatch = [regex]::Match($Preferences, 'PlexOnlineToken="(?<v>[^"]+)"')
  if (-not $TokenMatch.Success) { throw 'Cannot refresh the Plex claim because the existing account token is unavailable.' }
  $ClaimResponse = Invoke-RestMethod -Method Get -Uri 'https://plex.tv/api/claim/token.json' -Headers @{
    Accept='application/json'; 'X-Plex-Token'=$TokenMatch.Groups['v'].Value; 'X-Plex-Product'='Media Server Recovery'; 'X-Plex-Client-Identifier'=$MachineIdentifier
  } -TimeoutSec 20
  $ClaimToken = [string]$ClaimResponse.token
  if ([string]::IsNullOrWhiteSpace($ClaimToken)) { throw 'Plex did not issue a bounded claim token.' }
  $Image = ((& $Docker inspect -f '{{.Config.Image}}' plex) | Select-Object -First 1).Trim()
  if (-not $Image) { throw 'Could not determine the Plex container image.' }
  & $Docker exec plex sh -lc 'cp "/config/Library/Application Support/Plex Media Server/Preferences.xml" "/config/Library/Application Support/Plex Media Server/Preferences.xml.pre-reclaim"'
  if ($LASTEXITCODE -ne 0) { throw 'Could not create the Plex preference backup.' }
  & $Docker stop plex | Out-Null
  try {
    & $Docker run --rm --volumes-from plex --entrypoint /bin/sh $Image -lc 'xmlstarlet ed -L -d "/Preferences/@PlexOnlineToken" -d "/Preferences/@PlexOnlineUsername" -d "/Preferences/@PlexOnlineMail" -d "/Preferences/@PlexOnlineHome" "/config/Library/Application Support/Plex Media Server/Preferences.xml"' | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Could not clear stale Plex account attributes.' }
    & $Docker rm -f media-server-plex-reclaim 2>$null | Out-Null
    $ReclaimId = ((& $Docker run -d --name media-server-plex-reclaim --volumes-from plex -e "PLEX_CLAIM=$ClaimToken" $Image) | Select-Object -First 1).Trim()
    if ($LASTEXITCODE -ne 0 -or -not $ReclaimId) { throw 'Could not start the temporary Plex claim helper.' }
    $Deadline = (Get-Date).AddSeconds(90); $Claimed = $false
    do {
      $Logs = ((& $Docker logs media-server-plex-reclaim 2>&1) -join "`n")
      if ($Logs -match 'Token obtained successfully') { $Claimed = $true; break }
      Start-Sleep -Seconds 2
    } while ((Get-Date) -lt $Deadline)
    if (-not $Claimed) { throw 'Plex claim refresh did not complete within 90 seconds.' }
  }
  finally {
    & $Docker rm -f media-server-plex-reclaim 2>$null | Out-Null
    & $Docker compose up -d plex | Out-Null
  }
}

try {
  $Before = Get-PlexConnectivityState -MinimumFreeGiB $MinimumFreeGiB -SkipAccountCheck:$SkipAccountCheck
  $Actions = [System.Collections.Generic.List[string]]::new()
  if ($Repair) {
    if ($Before.issues -contains 'LOW_STORAGE') {
      & "$PSScriptRoot\enforce-qbittorrent-storage-guard.ps1" -MinimumFreeGiB $MinimumFreeGiB
      if ($LASTEXITCODE -ne 0) { throw 'Low-storage download admission repair failed.' }
      $Actions.Add('Paused new qBittorrent admission and active incomplete downloads until storage recovers.')
    }
    if ($Before.nativePlexRunning) {
      Get-CimInstance Win32_Process -Filter "Name='Plex Media Server.exe'" | Where-Object { $_.ExecutablePath -like 'C:\Program Files\Plex\*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
      $Actions.Add('Stopped competing native Plex process.')
    }
    if (-not $Before.bindIpAssigned -and $Before.preferredLanIp) {
      Set-EnvValue -Name 'PLEX_BIND_IP' -Value $Before.preferredLanIp
      $Actions.Add("Updated PLEX_BIND_IP to $($Before.preferredLanIp).")
      $Docker = Get-DockerCommand
      & $Docker compose up -d --force-recreate plex | Out-Host
      if ($LASTEXITCODE -ne 0) { throw 'Plex container recreation failed.' }
      $Deadline = (Get-Date).AddSeconds(120)
      do {
        try { $Ready = (Invoke-WebRequest -UseBasicParsing -Uri "http://$($Before.preferredLanIp):32400/identity" -TimeoutSec 5).StatusCode -eq 200 } catch { $Ready = $false }
        if (-not $Ready) { Start-Sleep -Seconds 2 }
      } while (-not $Ready -and (Get-Date) -lt $Deadline)
      if (-not $Ready) { throw 'Recreated Plex did not become ready within 120 seconds.' }
    }
    $Current = Get-PlexConnectivityState -MinimumFreeGiB $MinimumFreeGiB -SkipAccountCheck:$SkipAccountCheck
    if (-not $Current.networkPrivate -or -not $Current.firewallReady) {
      $Admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
      if ($Admin -and $Current.networkPrivate) {
        & "$PSScriptRoot\configure-plex-lan-firewall.ps1"
        if ($LASTEXITCODE -ne 0) { throw 'Plex firewall repair failed.' }
        $Actions.Add('Rebuilt scoped Plex LAN firewall rules.')
      } else {
        $Actions.Add('Administrator action required: make the active LAN Private, then run scripts\configure-plex-lan-firewall.ps1 from elevated PowerShell.')
      }
    }
    if ($Current.localEndpointReady -and $Current.accountPresence -eq $false -and $Current.machineIdentifier) {
      Refresh-PlexClaim -MachineIdentifier $Current.machineIdentifier
      $Actions.Add('Refreshed the existing Plex server claim without changing its machine identity or libraries.')
      Start-Sleep -Seconds 5
    }
    & "$PSScriptRoot\harden-plex-policy.ps1"
    if ($LASTEXITCODE -eq 0) { $Actions.Add('Reconciled Plex LAN and Tailscale policy.') }
  }
  $After = Get-PlexConnectivityState -MinimumFreeGiB $MinimumFreeGiB -SkipAccountCheck:$SkipAccountCheck
  $Result = [pscustomobject]@{ timestamp=(Get-Date).ToString('o'); before=$Before; actions=@($Actions); after=$After }
  if ($Json) { $Result | ConvertTo-Json -Depth 6 -Compress } else { $Result | Format-List | Out-Host; $Actions | ForEach-Object { Write-Host "[ACTION] $_" }; $After.issues | ForEach-Object { Write-Warning $_ } }
  if ($After.state -eq 'ERROR') { exit 1 }
  if ($After.state -eq 'DEGRADED') { exit 2 }
  exit 0
} catch { Write-Error "Plex connectivity recovery failed: $($_.Exception.Message)"; exit 1 }
