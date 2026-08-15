$ErrorActionPreference = "Stop"

$Script:RepoRoot = Split-Path -Parent $PSScriptRoot

function ConvertTo-WindowsPath {
  param(
    [Parameter(Mandatory = $true)]
    [string]$PathValue
  )

  return $PathValue.Trim().Trim('"').Trim("'").Replace("/", "\")
}

function Get-MediaServerEnv {
  $EnvPath = Join-Path $Script:RepoRoot ".env"
  $Values = @{}

  if (Test-Path -LiteralPath $EnvPath) {
    foreach ($Line in Get-Content -LiteralPath $EnvPath) {
      if ($Line -match '^\s*#' -or $Line -notmatch '=') {
        continue
      }

      $Parts = $Line -split '=', 2
      $Key = $Parts[0].Trim()
      $Value = $Parts[1].Trim().Trim('"').Trim("'")

      if ($Key) {
        $Values[$Key] = $Value
      }
    }
  }

  if (-not $Values.ContainsKey("MEDIA_SERVER_ROOT") -or [string]::IsNullOrWhiteSpace($Values["MEDIA_SERVER_ROOT"])) {
    $Values["MEDIA_SERVER_ROOT"] = "C:/MediaServer"
  }

  return $Values
}

function Get-MediaServerRoot {
  $Values = Get-MediaServerEnv
  return ConvertTo-WindowsPath $Values["MEDIA_SERVER_ROOT"]
}

function Get-MediaServerSecretsRoot {
  return Join-Path (Get-MediaServerRoot) "secrets"
}

function Get-DockerCommand {
  $DefaultDockerDir = "C:\Program Files\Docker\Docker\resources\bin"
  if (Test-Path -LiteralPath $DefaultDockerDir) {
    $PathParts = $env:PATH -split ';' | Where-Object { $_ }
    if ($PathParts -notcontains $DefaultDockerDir) {
      $env:PATH = "$DefaultDockerDir;$env:PATH"
    }
  }

  $Command = Get-Command docker -ErrorAction SilentlyContinue
  if ($Command) {
    return $Command.Source
  }

  $DefaultDocker = Join-Path $DefaultDockerDir "docker.exe"
  if (Test-Path -LiteralPath $DefaultDocker) {
    return $DefaultDocker
  }

  throw "Docker was not found on PATH or at $DefaultDocker. Install/start Docker Desktop, then reopen PowerShell."
}
