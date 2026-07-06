$ErrorActionPreference = "Stop"

. "$PSScriptRoot\common.ps1"

Set-Location (Split-Path -Parent $PSScriptRoot)
$Docker = Get-DockerCommand

if ($args.Count -gt 0) {
  & $Docker compose logs -f $args[0]
} else {
  & $Docker compose logs -f
}
