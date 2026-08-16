[CmdletBinding()]
param(
    [string]$CredentialPath = "C:\MediaServer\secrets\qbittorrent\credential.xml",
    [string]$BaseUri = "http://127.0.0.1:8080",
    [int]$LogTail = 80
)

$ErrorActionPreference = "Stop"

Write-Host "Testing qBittorrent Web API authentication..."
Write-Host ""

if (-not (Test-Path -LiteralPath $CredentialPath -PathType Leaf)) {
    Write-Error "Credential file not found: $CredentialPath"
    exit 1
}

try {
    $Credential = Import-Clixml -LiteralPath $CredentialPath

    if ($Credential -isnot [PSCredential]) {
        throw "Credential file does not contain a PSCredential."
    }

    Write-Host "Saved username: $($Credential.UserName)"

    $Session = New-Object Microsoft.PowerShell.Commands.WebRequestSession
    $Password = $Credential.GetNetworkCredential().Password
    $NormalizedBaseUri = $BaseUri.TrimEnd('/')

    try {
        $Response = Invoke-WebRequest `
            -Uri "$NormalizedBaseUri/api/v2/auth/login" `
            -Method Post `
            -Body @{
                username = $Credential.UserName
                password = $Password
            } `
            -ContentType "application/x-www-form-urlencoded" `
            -WebSession $Session `
            -Headers @{
                Referer = "$NormalizedBaseUri/"
            } `
            -TimeoutSec 15 `
            -UseBasicParsing

        Write-Host "HTTP status: $($Response.StatusCode)"
        Write-Host "Response: [$($Response.Content)]"

        if ($Response.StatusCode -eq 200 -and $Response.Content.Trim() -eq "Ok.") {
            Write-Host ""
            Write-Host "AUTHENTICATION PASSED"
            $AuthPassed = $true
        }
        else {
            Write-Warning "Authentication response was not successful."
            $AuthPassed = $false
        }
    }
    catch {
        Write-Host ""
        Write-Host "AUTHENTICATION FAILED"
        Write-Host "Error: $($_.Exception.Message)"

        if ($_.Exception.Response) {
            try {
                Write-Host "HTTP status: $([int]$_.Exception.Response.StatusCode)"
            }
            catch {
            }
        }

        $AuthPassed = $false
    }
    finally {
        $Password = $null
    }

    Write-Host ""
    Write-Host "Recent qBittorrent logs:"
    Write-Host "-------------------------"

    & docker logs qbittorrent --tail $LogTail 2>&1

    Write-Host ""
    Write-Host "IMPORTANT: Before sharing this output, remove any temporary password line."

    if ($AuthPassed) {
        exit 0
    }

    exit 1
}
catch {
    Write-Error "Diagnostic failed: $($_.Exception.Message)"
    exit 1
}