<#
.SYNOPSIS
  Installs WorkStation for the signed-in user (no admin): copies the app, adds shortcuts, starts it.

.DESCRIPTION
  Run from the built app folder (desktop\dist\WorkStation, or the zip a collaborator is given), usually by
  double-clicking Install.cmd beside it. It copies the app to %LOCALAPPDATA%\Programs\WorkStation, adds
  "WorkStation" to the Start menu and the desktop, lists it in Settings > Apps (so it can be uninstalled
  there), and starts it. Running it again upgrades in place: WorkStation is asked to quit first, and its data
  in %LOCALAPPDATA%\WorkStation\app is never touched. Over Station @ Work (0.5.x) it also removes the old program
  folder, shortcuts and Settings > Apps entry; the app moves the data folder to the new name when it starts.

.EXAMPLE
  .\install.ps1                 # install or upgrade, then start
  .\install.ps1 -Uninstall      # remove the app and shortcuts; keeps your data
  .\install.ps1 -Uninstall -RemoveData
#>
param(
    [switch]$Uninstall,
    [switch]$RemoveData,
    [switch]$NoLaunch
)

$ErrorActionPreference = "Stop"
$Name = "WorkStation"
$Target = Join-Path $env:LOCALAPPDATA "Programs\WorkStation"
$Exe = Join-Path $Target "WorkStation.exe"
$Data = Join-Path $env:LOCALAPPDATA "WorkStation\app"
$StartMenu = Join-Path ([Environment]::GetFolderPath("Programs")) "$Name.lnk"
$Desktop = Join-Path ([Environment]::GetFolderPath("Desktop")) "$Name.lnk"
$UninstallKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\WorkStation"
$RunKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
# Station @ Work (0.5.x), before the rename.
$OldName = "Station @ Work"
$OldTarget = Join-Path $env:LOCALAPPDATA "Programs\StationAtWork"
$OldExe = Join-Path $OldTarget "StationAtWork.exe"
$OldData = Join-Path $env:LOCALAPPDATA "StationAtWork\app"
$OldUninstallKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\StationAtWork"
# Until the app has moved it, the data is still under the old name.
if (-not (Test-Path $Data) -and (Test-Path $OldData)) { $Data = $OldData }

function Stop-App([string]$Path, [string]$Process) {
    $running = { Get-Process $Process -ErrorAction SilentlyContinue | Where-Object Path -eq $Path }
    if (-not (& $running)) { return }
    Write-Output "Asking $Process to quit..."
    Start-Process $Path -ArgumentList "--quit"
    foreach ($i in 1..30) {
        if (-not (& $running)) { return }
        Start-Sleep 1
    }
    throw "WorkStation didn't quit. Quit it from its tray icon, then run this again."
}

function Stop-WorkStation {
    Stop-App $Exe "WorkStation"
    Stop-App $OldExe "StationAtWork"
}

if ($Uninstall) {
    Stop-WorkStation
    Set-Location $env:TEMP  # not inside the folder being removed
    Remove-Item $StartMenu, $Desktop -ErrorAction SilentlyContinue
    Remove-ItemProperty $RunKey -Name $Name -ErrorAction SilentlyContinue
    Remove-Item $UninstallKey -ErrorAction SilentlyContinue
    Remove-Item $Target -Recurse -Force -ErrorAction SilentlyContinue
    if ($RemoveData) {
        Remove-Item $Data -Recurse -Force -ErrorAction SilentlyContinue
        Write-Output "Removed WorkStation and its data."
    } else {
        Write-Output "Removed WorkStation. Your data is still in $Data (-RemoveData deletes it)."
    }
    return
}

$Source = $PSScriptRoot
if (-not (Test-Path (Join-Path $Source "WorkStation.exe"))) { throw "Run this from the WorkStation app folder (WorkStation.exe isn't beside it)." }
if ((Resolve-Path $Source).Path -eq $Target) { throw "WorkStation is already installed here; run Install.cmd from the new version's folder to upgrade." }

Stop-WorkStation
# For "What's new": the version this replaces, unless a note is already waiting (an update WorkStation hasn't been opened since).
$note = Join-Path $Data "upgraded-from.txt"
$prev = (Get-ItemProperty $UninstallKey, $OldUninstallKey -Name DisplayVersion -ErrorAction SilentlyContinue | Select-Object -First 1).DisplayVersion
$next = Join-Path $Source "version.txt"
$next = if (Test-Path $next) { (Get-Content $next -Raw).Trim() } else { $null }
if ($prev -and $prev -ne $next -and -not (Test-Path $note)) {
    New-Item -ItemType Directory -Force $Data | Out-Null
    Set-Content $note $prev -NoNewline -Encoding utf8
}
Write-Output "Copying WorkStation to $Target..."
New-Item -ItemType Directory -Force $Target | Out-Null
# /MIR: an upgrade leaves nothing of the old version behind. Data lives elsewhere, so nothing of yours is in here.
robocopy $Source $Target /MIR /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { throw "Copying failed (robocopy $LASTEXITCODE)." }
# Files from a downloaded zip carry "came from the internet"; the copies don't need it.
Get-ChildItem $Target -Recurse -File | Unblock-File

$shell = New-Object -ComObject WScript.Shell
foreach ($lnk in $StartMenu, $Desktop) {
    $s = $shell.CreateShortcut($lnk)
    $s.TargetPath = $Exe
    $s.WorkingDirectory = $Target
    $s.IconLocation = "$Exe,0"
    $s.Description = "Your work at a glance: conversations, asks, meetings and topics"
    $s.Save()
}

$versionFile = Join-Path $Target "version.txt"
$version = if (Test-Path $versionFile) { (Get-Content $versionFile -Raw).Trim() } else { $null }
New-Item $UninstallKey -Force | Out-Null
$props = @{
    DisplayName = $Name
    DisplayIcon = "$Exe,0"
    Publisher = "Loryan Strant"
    InstallLocation = $Target
    UninstallString = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$Target\install.ps1`" -Uninstall"
    NoModify = 1
    NoRepair = 1
    EstimatedSize = [int]((Get-ChildItem $Target -Recurse -File | Measure-Object Length -Sum).Sum / 1KB)
}
if ($version) { $props.DisplayVersion = $version }
foreach ($k in $props.Keys) {
    $type = if ($props[$k] -is [int]) { "DWord" } else { "String" }
    New-ItemProperty $UninstallKey -Name $k -Value $props[$k] -PropertyType $type -Force | Out-Null
}

# If it was set to start at sign-in from another folder, point that at the installed copy.
if (Get-ItemProperty $RunKey -Name $Name -ErrorAction SilentlyContinue) {
    Set-ItemProperty $RunKey -Name $Name -Value "`"$Exe`" --background"
}

# Station @ Work (0.5.x): its program folder, shortcuts and Settings > Apps entry. (The app renames its start-at-sign-in
# entry, and moves the data folder, when it starts.)
Remove-Item $OldTarget -Recurse -Force -ErrorAction SilentlyContinue
foreach ($lnk in @([Environment]::GetFolderPath("Programs"), [Environment]::GetFolderPath("Desktop"))) {
    Remove-Item (Join-Path $lnk "$OldName.lnk") -ErrorAction SilentlyContinue
}
Remove-Item $OldUninstallKey -ErrorAction SilentlyContinue

Write-Output "Installed. WorkStation is in the Start menu and on the desktop."
if (-not $NoLaunch) { Start-Process $Exe -WorkingDirectory $Target }
