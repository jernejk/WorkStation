<#
.SYNOPSIS
  The bridge release: puts one version in the SharePoint folder WorkStation 0.8.0 and earlier check, so they update to a
  version that checks GitHub Releases from then on.

.DESCRIPTION
  Releases are made on GitHub now (.github/workflows/release.yml). Copies of WorkStation from before that look in a
  SharePoint folder instead, so the first version released on GitHub is also put there, once, with this script. Run
  after .\desktop\build.ps1 -Installer. Into -Folder (that SharePoint folder, synced by OneDrive) it copies the installer
  and the changelog PDF, moves older installers to "zPREVIOUS VERSIONS", copies the installer again as
  WorkStation-Setup.exe, adds the build's files to files\ with its manifest-<version>.json (desktop\release.py publish:
  the layout those copies' Update now reads), and writes latest.json last. Delete this script, and release.py's
  publish, once nobody is on 0.8.0.

.EXAMPLE
  .\desktop\publish.ps1 -Folder "D:\Synced\Site - Documents\WorkStation" -WhatIf
#>
[CmdletBinding(SupportsShouldProcess)]
param(
    [Parameter(Mandatory)][string]$Folder,
    [switch]$Full,
    [string]$AiModel,
    [string]$Cache = (Join-Path $env:LOCALAPPDATA "WorkStation-build")
)
$ErrorActionPreference = "Stop"
$Repo = Split-Path $PSScriptRoot
if (-not (Test-Path $Folder)) { throw "The folder isn't there: $Folder" }

# The AI model everyone's WorkStation should use (saw/model_keeper.py puts it in place): -AiModel, else the first line
# of config\ai_model.txt. Neither means it isn't set, and each WorkStation uses the best model it has quota for.
if (-not $AiModel) {
    $modelFile = Join-Path $Repo "config\ai_model.txt"
    if (Test-Path $modelFile) {
        $AiModel = Get-Content $modelFile | Where-Object { $_.Trim() -and -not $_.Trim().StartsWith("#") } | Select-Object -First 1
    }
}
$AiModel = "$AiModel".Trim()
if ($AiModel -and $AiModel -notmatch '^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$') { throw "The AI model should be a model name, like gpt-6.1-sol, not '$AiModel'." }

$version = (Select-String -Path (Join-Path $Repo "saw\__init__.py") -Pattern 'APP_VERSION\s*=\s*"([^"]+)"').Matches[0].Groups[1].Value
$setupName = "WorkStation-Setup-$version.exe"
$setup = Join-Path $PSScriptRoot "dist\$setupName"
if (-not (Test-Path $setup)) { throw "No installer for $version. Build it first: .\desktop\build.ps1 -Installer" }
# The app folder the installer was made from: its files are what Update now downloads.
$app = Join-Path $PSScriptRoot "dist\WorkStation"
$built = Join-Path $app "version.txt"
if (-not (Test-Path (Join-Path $app "manifest.json")) -or -not (Test-Path $built) -or (Get-Content $built -Raw).Trim() -ne $version) {
    throw "dist\WorkStation isn't the $version build (or has no manifest). Build it again: .\desktop\build.ps1 -Installer"
}
$pyExe, $pyArgs = (Join-Path $Cache "venv\Scripts\python.exe"), @()
if (-not (Test-Path $pyExe)) { $pyExe, $pyArgs = "py", @("-3") }

# This version's section of the changelog: its heading, and the bullets up to the next version.
$changelog = Get-Content (Join-Path $Repo "CHANGELOG.md") -Raw -Encoding UTF8
$m = [regex]::Match($changelog, "(?ms)^## ($([regex]::Escape($version))\b[^\r\n]*)\r?\n(.*?)(?=^## |\z)")
if (-not $m.Success) { throw "CHANGELOG.md has no section for $version." }
$title = $m.Groups[1].Value.Trim()
$notes = ($m.Groups[2].Value -replace "`r`n", "`n").Trim()
# The highlights WorkStation shows after an update ("What's new"): one to three, benefit-first.
if (-not (Select-String -Path (Join-Path $Repo "saw\data\whats_new.md") -Pattern "^## $([regex]::Escape($version))\s*$" -Quiet)) {
    Write-Warning "saw/data/whats_new.md has no highlights for $version, so people updating won't see what's new in it."
}

$files = @(
    $setup,
    (Join-Path $PSScriptRoot "dist\WorkStation-Changelog.pdf")
)
foreach ($f in $files) { if (-not (Test-Path $f)) { throw "Missing $f" } }

foreach ($f in $files) {
    if ($PSCmdlet.ShouldProcess((Split-Path $f -Leaf), "Copy to $Folder")) { Copy-Item $f $Folder -Force }
}
# The same installer under a name that never changes, so an old link to it always gets
# the newest. Not matched by WorkStation-Setup-*.exe above, or by WorkStation's own update check.
if ($PSCmdlet.ShouldProcess("WorkStation-Setup.exe", "Copy $setupName as")) {
    Copy-Item $setup (Join-Path $Folder "WorkStation-Setup.exe") -Force
}
# Update now: the files this build has that the folder hasn't, under their SHA-256, and the list of every file.
$release = @{ manifest = "files/manifest-$version.json"; sha256 = $null }
if ($PSCmdlet.ShouldProcess("files\ and files\manifest-$version.json", "Add the build's files")) {
    $out = & $pyExe @pyArgs (Join-Path $PSScriptRoot "release.py") publish $app $Folder
    if ($LASTEXITCODE) { throw "Couldn't add the build's files" }
    $release = $out | ConvertFrom-Json
    Write-Output ("{0} new files ({1:N1} MB) in files\, of {2}" -f $release.added, ($release.added_bytes / 1MB), $release.files)
}

$item = Get-Item $setup
$manifest = [ordered]@{
    version   = $version
    title     = $title
    published = (Get-Date).ToString("yyyy-MM-ddTHH:mm:sszzz")
    installer = $setupName
    size      = $item.Length
    sha256    = (Get-FileHash $setup -Algorithm SHA256).Hash.ToLower()
    notes     = $notes
    manifest  = $release.manifest
    manifest_sha256 = $release.sha256
    full      = [bool]$Full
}
if ($AiModel) {
    $manifest["ai_model"] = $AiModel
    Write-Output "latest.json names $AiModel as everyone's AI model"
}
$json = $manifest | ConvertTo-Json
if ($PSCmdlet.ShouldProcess("latest.json", "Write $version")) {
    [IO.File]::WriteAllText((Join-Path $Folder "latest.json"), $json, (New-Object Text.UTF8Encoding $false))
}
# Last, so a WorkStation that checks while OneDrive is still uploading finds the old installer rather than none.
$previous = Join-Path $Folder "zPREVIOUS VERSIONS"
foreach ($old in Get-ChildItem $Folder -File -Filter "WorkStation-Setup-*.exe" | Where-Object Name -ne $setupName) {
    if ($PSCmdlet.ShouldProcess($old.Name, "Move to zPREVIOUS VERSIONS")) {
        New-Item -ItemType Directory -Force $previous | Out-Null
        Move-Item $old.FullName (Join-Path $previous $old.Name) -Force
    }
}
Write-Output "Published $version to $Folder"
