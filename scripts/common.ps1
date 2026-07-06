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

function Get-DetectedLanSubnet {
  $Address = Get-NetIPAddress -AddressFamily IPv4 |
    Where-Object {
      $_.IPAddress -ne "127.0.0.1" -and
      $_.IPAddress -notlike "169.254*" -and
      $_.InterfaceAlias -notmatch "vEthernet|Loopback|Docker|WSL"
    } |
    Sort-Object PrefixLength -Descending |
    Select-Object -First 1

  if (-not $Address) {
    return "192.168.1.0/24"
  }

  $Octets = $Address.IPAddress.Split(".")
  switch ($Address.PrefixLength) {
    8 { return "$($Octets[0]).0.0.0/8" }
    16 { return "$($Octets[0]).$($Octets[1]).0.0/16" }
    24 { return "$($Octets[0]).$($Octets[1]).$($Octets[2]).0/24" }
    default {
      if ($Address.IPAddress -like "10.*") {
        return "10.0.0.0/8"
      }
      return "$($Octets[0]).$($Octets[1]).$($Octets[2]).0/24"
    }
  }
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
