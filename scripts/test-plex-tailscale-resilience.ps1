[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"

try {
  # A non-existent command deterministically exercises the Tailscale-unavailable
  # branch without disconnecting an authorized remote client or changing routing.
  & "$PSScriptRoot\harden-plex-policy.ps1" -TailscaleCommand "__media_server_missing_tailscale__"
  if ($LASTEXITCODE -ne 0) {
    throw "Plex policy hardening failed when Tailscale was unavailable."
  }

  & "$PSScriptRoot\test-plex-library-policy.ps1" -SkipTailscaleValidation
  if ($LASTEXITCODE -ne 0) {
    throw "Plex local/LAN validation failed when Tailscale validation was skipped."
  }

  Write-Host "[PASS] PLEX_TAILSCALE_FAILURE_DEGRADES_REMOTE_ONLY"
  Write-Host "ALL PLEX TAILSCALE RESILIENCE CHECKS PASSED"
  exit 0
}
catch {
  Write-Error "Plex Tailscale resilience test failed: $($_.Exception.Message)"
  exit 1
}
