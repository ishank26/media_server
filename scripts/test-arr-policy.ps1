[CmdletBinding()]
param(
  [ValidateRange(0, 1048576)]
  [int]$MinimumImportFreeMiB = 100
)

$ErrorActionPreference = "Stop"

. "$PSScriptRoot\common.ps1"

$Failures = New-Object System.Collections.Generic.List[string]

function Test-ArrInvariant([string]$Name, [bool]$Passed, [string]$FailureMessage) {
  if ($Passed) {
    Write-Host "[PASS] $Name"
  }
  else {
    Write-Host "[FAIL] $Name"
    $script:Failures.Add($FailureMessage)
  }
}

function Get-ArrApiKey([string]$Service) {
  $ConfigPath = Join-Path (Get-MediaServerRoot) "config\$Service\config.xml"
  if (-not (Test-Path -LiteralPath $ConfigPath -PathType Leaf)) {
    throw "$Service configuration is missing."
  }

  [xml]$Config = Get-Content -LiteralPath $ConfigPath
  $ApiKey = [string]$Config.Config.ApiKey
  if ([string]::IsNullOrWhiteSpace($ApiKey)) {
    throw "$Service API key is missing."
  }
  return $ApiKey
}

function Invoke-ArrApi([string]$Service, [int]$Port, [string]$Path) {
  $Headers = @{ 'X-Api-Key' = Get-ArrApiKey $Service }
  return Invoke-RestMethod -Headers $Headers -Uri "http://127.0.0.1:$Port/api/v3/$Path"
}

function Invoke-ProwlarrApi([string]$Path) {
  $Headers = @{ 'X-Api-Key' = Get-ArrApiKey 'prowlarr' }
  return Invoke-RestMethod -Headers $Headers -Uri "http://127.0.0.1:19696/api/v1/$Path"
}

function ConvertTo-ApiArray($Value) {
  if ($Value -is [System.Array]) {
    return @($Value)
  }
  return @($Value)
}

function Get-DownloadClientFieldValue($Client, [string]$Name) {
  $Field = @($Client.fields | Where-Object { $_.name -eq $Name } | Select-Object -First 1)
  if ($Field.Count -eq 0) {
    return $null
  }
  return $Field[0].value
}

function Get-AllowedQualityResolutions($Items) {
  $Resolutions = @()
  foreach ($Item in @($Items)) {
    if (@($Item.items).Count -gt 0) {
      $Resolutions += Get-AllowedQualityResolutions $Item.items
    }
    elseif ($Item.allowed -eq $true -and $null -ne $Item.quality) {
      $Resolutions += [int]$Item.quality.resolution
    }
  }
  return @($Resolutions)
}

function Test-ArrServicePolicy {
  param(
    [Parameter(Mandatory = $true)]
    [string]$Service,
    [Parameter(Mandatory = $true)]
    [int]$Port,
    [Parameter(Mandatory = $true)]
    [string]$LibraryEndpoint,
    [Parameter(Mandatory = $true)]
    [hashtable[]]$RequiredClients
  )

  $Indexers = ConvertTo-ApiArray (Invoke-ArrApi -Service $Service -Port $Port -Path 'indexer')
  $MediaManagement = Invoke-ArrApi -Service $Service -Port $Port -Path 'config/mediamanagement'
  $DownloadConfiguration = Invoke-ArrApi -Service $Service -Port $Port -Path 'config/downloadclient'
  $DownloadClients = ConvertTo-ApiArray (Invoke-ArrApi -Service $Service -Port $Port -Path 'downloadclient')
  $Profiles = ConvertTo-ApiArray (Invoke-ArrApi -Service $Service -Port $Port -Path 'qualityprofile')
  $Library = ConvertTo-ApiArray (Invoke-ArrApi -Service $Service -Port $Port -Path $LibraryEndpoint)

  $SearchCapableIndexer = @($Indexers | Where-Object {
    $_.enableRss -eq $true -and $_.enableAutomaticSearch -eq $true -and $_.enableInteractiveSearch -eq $true
  })
  Test-ArrInvariant "$($Service.ToUpperInvariant())_SEARCH_INDEXER_ENABLED" ($SearchCapableIndexer.Count -gt 0) "$Service has no enabled RSS/automatic/interactive search indexer."

  Test-ArrInvariant "$($Service.ToUpperInvariant())_COMPLETED_DOWNLOAD_HANDLING_ENABLED" ($DownloadConfiguration.enableCompletedDownloadHandling -eq $true) "$Service completed-download handling is disabled."
  Test-ArrInvariant "$($Service.ToUpperInvariant())_HARDLINK_IMPORTS_ENABLED" ($MediaManagement.copyUsingHardlinks -eq $true) "$Service hardlink imports are disabled."
  Test-ArrInvariant "$($Service.ToUpperInvariant())_IMPORT_FREE_SPACE_CHECK_ENABLED" ($MediaManagement.skipFreeSpaceCheckWhenImporting -ne $true) "$Service is skipping import free-space checks."
  Test-ArrInvariant "$($Service.ToUpperInvariant())_IMPORT_FREE_SPACE_MINIMUM" ([int]$MediaManagement.minimumFreeSpaceWhenImporting -ge $MinimumImportFreeMiB) "$Service import free-space minimum is below $MinimumImportFreeMiB MiB."

  foreach ($RequiredClient in $RequiredClients) {
    $Client = @($DownloadClients | Where-Object { $_.implementation -eq $RequiredClient.Implementation -and $_.enable -eq $true } | Select-Object -First 1)
    $ClientName = "$($Service.ToUpperInvariant())_$($RequiredClient.Implementation.ToUpperInvariant())_CLIENT_ENABLED"
    Test-ArrInvariant $ClientName ($Client.Count -eq 1) "$Service has no enabled $($RequiredClient.Implementation) client."
    if ($Client.Count -eq 1) {
      $Category = Get-DownloadClientFieldValue -Client $Client[0] -Name $RequiredClient.FieldName
      $CategoryName = "$($Service.ToUpperInvariant())_$($RequiredClient.Implementation.ToUpperInvariant())_CATEGORY"
      Test-ArrInvariant $CategoryName ($Category -eq $RequiredClient.Category) "$Service $($RequiredClient.Implementation) category is not '$($RequiredClient.Category)'."
    }
  }

  $ProfileById = @{}
  foreach ($Profile in $Profiles) {
    $ProfileById[[int]$Profile.id] = $Profile
  }
  $AssignedProfileIds = @($Library | ForEach-Object { [int]$_.qualityProfileId } | Sort-Object -Unique)
  Test-ArrInvariant "$($Service.ToUpperInvariant())_LIBRARY_QUALITY_PROFILE_ASSIGNED" ($AssignedProfileIds.Count -gt 0) "$Service has no library items with a quality profile assigned."
  foreach ($ProfileId in $AssignedProfileIds) {
    $Profile = $ProfileById[$ProfileId]
    Test-ArrInvariant "$($Service.ToUpperInvariant())_PROFILE_${ProfileId}_PRESENT" ($null -ne $Profile) "$Service library references a missing quality profile."
    if ($null -eq $Profile) {
      continue
    }
    Test-ArrInvariant "$($Service.ToUpperInvariant())_PROFILE_${ProfileId}_NO_UPGRADE_LOOP" ($Profile.upgradeAllowed -ne $true) "$Service active quality profile '$($Profile.name)' allows upgrades."
    $AllowedResolutions = @(Get-AllowedQualityResolutions $Profile.items)
    Test-ArrInvariant "$($Service.ToUpperInvariant())_PROFILE_${ProfileId}_HD_OR_BETTER" ($AllowedResolutions.Count -gt 0 -and @($AllowedResolutions | Where-Object { $_ -lt 1080 }).Count -eq 0) "$Service active quality profile '$($Profile.name)' permits sub-1080p releases."
  }
}

try {
  $ProwlarrIndexers = ConvertTo-ApiArray (Invoke-ProwlarrApi 'indexer')
  $ProwlarrApps = ConvertTo-ApiArray (Invoke-ProwlarrApi 'applications')
  Test-ArrInvariant 'PROWLARR_ENABLED_INDEXER_PRESENT' (@($ProwlarrIndexers | Where-Object { $_.enable -eq $true }).Count -gt 0) 'Prowlarr has no enabled indexer.'
  foreach ($Name in @('Radarr', 'Sonarr')) {
    $App = @($ProwlarrApps | Where-Object { $_.name -eq $Name -and $_.enable -eq $true } | Select-Object -First 1)
    Test-ArrInvariant "PROWLARR_$($Name.ToUpperInvariant())_FULL_SYNC" ($App.Count -eq 1 -and $App[0].syncLevel -eq 'fullSync') "Prowlarr $Name application is not enabled with full sync."
  }

  Test-ArrServicePolicy -Service 'radarr' -Port 7878 -LibraryEndpoint 'movie' -RequiredClients @(
    @{ Implementation = 'QBittorrent'; FieldName = 'movieCategory'; Category = 'radarr' },
    @{ Implementation = 'Sabnzbd'; FieldName = 'movieCategory'; Category = 'radarr' }
  )
  Test-ArrServicePolicy -Service 'sonarr' -Port 8989 -LibraryEndpoint 'series' -RequiredClients @(
    @{ Implementation = 'QBittorrent'; FieldName = 'tvCategory'; Category = 'sonarr' },
    @{ Implementation = 'Sabnzbd'; FieldName = 'tvCategory'; Category = 'sonarr' }
  )

  if ($Failures.Count -gt 0) {
    throw "Arr policy validation failed: $($Failures -join ' ' )"
  }

  Write-Host "ALL ARR POLICY CHECKS PASSED"
  exit 0
}
catch {
  Write-Error "Arr policy test failed: $($_.Exception.Message)"
  exit 1
}
