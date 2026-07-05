$ErrorActionPreference = "Stop"

Set-Location (Split-Path -Parent $PSScriptRoot)

if ($args.Count -gt 0) {
  docker compose logs -f $args[0]
} else {
  docker compose logs -f
}
