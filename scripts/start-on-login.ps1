<#
.SYNOPSIS
  Starts WorkStation after Windows sign-in, and (with -Register) sets that up.

.DESCRIPTION
  Docker Desktop or Rancher Desktop should start at sign-in themselves, and the containers restart on
  their own ("restart: unless-stopped"). This is the safety net: it waits for the container engine,
  then runs "docker compose up -d" so WorkStation also comes back if it was stopped by hand.
  Nothing is rebuilt; it starts the images already on this machine. -Register installs a copy of this
  script and the log in %LOCALAPPDATA%\WorkStation; re-run -Register after changing the script.

.EXAMPLE
  .\scripts\start-on-login.ps1 -Register     # create the "WorkStation" logon task (once)
  .\scripts\start-on-login.ps1 -Unregister   # remove it
  .\scripts\start-on-login.ps1               # what the task runs
#>
param(
    [switch]$Register,
    [switch]$Unregister,
    [string]$Repo = (Split-Path -Parent $PSScriptRoot),
    [int]$TimeoutMinutes = 10
)

$ErrorActionPreference = "Stop"
$TaskName = "WorkStation"
$Home_ = Join-Path $env:LOCALAPPDATA "WorkStation"

if ($Register -or $Unregister) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    if ($Unregister) {
        Remove-Item (Join-Path $Home_ "start-on-login.ps1") -ErrorAction SilentlyContinue
        Write-Output "Removed the '$TaskName' logon task."
        return
    }
    # The task runs an installed copy, so it keeps working whichever branch is checked out.
    New-Item -ItemType Directory -Force $Home_ | Out-Null
    $installed = Join-Path $Home_ "start-on-login.ps1"
    Copy-Item -Path $PSCommandPath -Destination $installed -Force
    # Windows PowerShell is always there and its path never changes (a Store pwsh path is versioned).
    $shell = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
    $action = New-ScheduledTaskAction -Execute $shell -WorkingDirectory $Repo `
        -Argument "-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$installed`" -Repo `"$Repo`""
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
    $trigger.Delay = "PT1M"  # let the container engine get going first
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -ExecutionTimeLimit (New-TimeSpan -Minutes ($TimeoutMinutes + 5)) -StartWhenAvailable
    $principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal `
        -Description "Starts WorkStation (docker compose up -d in $Repo) after sign-in." | Out-Null
    Write-Output "Registered the '$TaskName' logon task for $env:USERNAME (runs 1 minute after sign-in)."
    return
}

# docker writes progress to stderr; that isn't an error here.
$ErrorActionPreference = "Continue"
New-Item -ItemType Directory -Force $Home_ | Out-Null
$log = Join-Path $Home_ "start-on-login.log"
function Log($msg) { "$(Get-Date -Format 's') $msg" | Add-Content -Path $log }
# Keep the log small.
if ((Test-Path $log) -and (Get-Item $log).Length -gt 256KB) { Get-Content $log -Tail 200 | Set-Content $log }

Log "Starting WorkStation from $Repo"
$deadline = (Get-Date).AddMinutes($TimeoutMinutes)
while ($true) {
    docker info --format "{{.ServerVersion}}" *> $null
    if ($LASTEXITCODE -eq 0) { break }
    if ((Get-Date) -gt $deadline) { Log "Gave up: the container engine wasn't ready after $TimeoutMinutes minutes."; exit 1 }
    Start-Sleep -Seconds 10
}
Log "Container engine is ready."

Set-Location $Repo
# Merge stderr in cmd so Windows PowerShell doesn't dress docker's progress up as errors.
$out = cmd /c "docker compose up -d 2>&1" | Out-String
$code = $LASTEXITCODE
Log ($out.Trim() -replace "`r?`n", " | ")
if ($code -ne 0) { Log "docker compose up failed (exit $code)."; exit $code }

# Report when the portal answers (the API waits for Postgres first).
$port = 8010
for ($i = 0; $i -lt 30; $i++) {
    try {
        Invoke-RestMethod "http://localhost:$port/api/status" -TimeoutSec 5 | Out-Null
        Log "WorkStation is up at http://localhost:$port"
        exit 0
    } catch { Start-Sleep -Seconds 5 }
}
Log "Containers started, but http://localhost:$port didn't answer within 2.5 minutes."
exit 1
