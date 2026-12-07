<#
.SYNOPSIS
  Packages an already built app, so release signing can run before the installer embeds it.
#>
param(
    [Parameter(Mandatory)][string]$Version,
    [string]$Source = (Join-Path $PSScriptRoot "dist\WorkStation"),
    [string]$Python = (Join-Path $env:LOCALAPPDATA "WorkStation-build\venv\Scripts\python.exe"),
    [string]$Icon = (Join-Path $env:LOCALAPPDATA "WorkStation-build\station.ico")
)
$ErrorActionPreference = "Stop"
$Repo = Split-Path -Parent $PSScriptRoot
$out = $Source
if (-not (Test-Path (Join-Path $out "WorkStation.exe"))) { throw "Build WorkStation before packaging the installer." }
if (-not (Test-Path $Icon)) { throw "The build icon is missing: $Icon" }
$env:SAW_ICON = $Icon
# One file for colleagues: per-user install, no admin. Inno Setup 6: winget install JRSoftware.InnoSetup --scope user
$iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe") |
    Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup 6 isn't installed: winget install JRSoftware.InnoSetup --scope user" }
# The privacy policy the installer shows, formatted.
$privacy = Join-Path $PSScriptRoot "build\privacy.rtf"
New-Item -ItemType Directory -Force (Split-Path $privacy) | Out-Null
& $Python (Join-Path $PSScriptRoot "privacy_rtf.py") (Join-Path $Repo "PRIVACY.md") $privacy
if ($LASTEXITCODE) { throw "Couldn't make the privacy policy's RTF" }
& $iscc /Q "/DAppVersion=$Version" "/DSource=$out" "/DPrivacy=$privacy" (Join-Path $PSScriptRoot "installer.iss")
if ($LASTEXITCODE) { throw "Inno Setup failed" }
$setup = Join-Path $PSScriptRoot "dist\WorkStation-Setup-$Version.exe"
Write-Output ("Built $setup ({0} MB)" -f [math]::Round((Get-Item $setup).Length / 1MB))
# Shared beside the installer, so testers can see what changed.
& $Python (Join-Path $PSScriptRoot "changelog_pdf.py") (Join-Path $PSScriptRoot "dist\WorkStation-Changelog.pdf")
if ($LASTEXITCODE) { throw "Couldn't make the changelog PDF" }
