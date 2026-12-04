<#
.SYNOPSIS
  Builds the WorkStation desktop app (proof of concept): one folder with WorkStation, Python and Postgres.

.DESCRIPTION
  1. Downloads the Postgres Windows binaries (once, cached) and keeps only what the server needs.
  2. Builds the frontend if frontend\dist is missing.
  3. Packs the launcher, WorkStation and Postgres into desktop\dist\WorkStation with PyInstaller.
  The cache and the build Python live in %LOCALAPPDATA%\WorkStation-build, outside the repo.

.EXAMPLE
  .\desktop\build.ps1
  .\desktop\build.ps1 -Installer   # plus one Setup.exe to share, and the changelog as a PDF
  .\desktop\dist\WorkStation\WorkStation.exe
#>
param(
    [switch]$Installer,  # also make desktop\dist\WorkStation-Setup-<version>.exe (needs Inno Setup 6)
    [string]$PgVersion = "16.14-1",
    [string]$Cache = (Join-Path $env:LOCALAPPDATA "WorkStation-build"),
    [string]$Python  # the Python that makes the build venv (default: py -<python-version.txt>); the release workflow passes its own
)

$ErrorActionPreference = "Stop"
$Repo = Split-Path -Parent $PSScriptRoot
New-Item -ItemType Directory -Force $Cache | Out-Null

# 1. Postgres: server, client tools for backups and upgrades, their DLLs, lib and share. No pgAdmin,
#    StackBuilder (and its wx DLLs), docs or headers.
$zip = Join-Path $Cache "postgresql-$PgVersion-windows-x64-binaries.zip"
$pg = Join-Path $Cache "pgsql-$PgVersion"
if (-not (Test-Path $zip)) {
    Write-Output "Downloading Postgres $PgVersion"
    $ProgressPreference = "SilentlyContinue"
    Invoke-WebRequest "https://get.enterprisedb.com/postgresql/postgresql-$PgVersion-windows-x64-binaries.zip" -OutFile $zip -UseBasicParsing
}
if (-not (Test-Path $pg)) {
    Write-Output "Extracting the Postgres server"
    $keepExe = "postgres|pg_ctl|initdb|psql|pg_dump|pg_dumpall|pg_restore|pg_isready|pg_upgrade|pg_controldata|pg_resetwal"
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $archive = [IO.Compression.ZipFile]::OpenRead($zip)
    try {
        foreach ($e in $archive.Entries) {
            $name = $e.FullName
            if (-not $e.Name) { continue }
            $keep = $false
            if ($name -match '^pgsql/bin/([^/]+)$') {
                $f = $Matches[1]
                $keep = ($f -match "^($keepExe)\.exe$") -or ($f -match '\.dll$' -and $f -notmatch '^wx')
            } elseif ($name -match '^pgsql/(lib|share)/') {
                # Not the Perl, Python and Tcl procedural languages: their runtimes aren't bundled.
                $keep = $name -notmatch '\.(lib|pdb)$' -and $name -notmatch '/lib/(pl(perl|python3|tcl)|\w+_pl(perl|python3))\.dll$'
            } elseif ($name -match '^pgsql/[^/]+license[^/]*\.txt$' -and $name -notmatch 'pgAdmin') {
                $keep = $true
            }
            if (-not $keep) { continue }
            $target = Join-Path $pg ($name.Substring("pgsql/".Length))
            New-Item -ItemType Directory -Force (Split-Path $target) | Out-Null
            [IO.Compression.ZipFileExtensions]::ExtractToFile($e, $target, $true)
        }
    } finally { $archive.Dispose() }
}

# 2. Frontend.
if (-not (Test-Path (Join-Path $Repo "frontend\dist\index.html"))) {
    Write-Output "Building the frontend"
    Push-Location (Join-Path $Repo "frontend")
    try { npm install --no-audit --no-fund; npm run build } finally { Pop-Location }
}

# 3. Python with WorkStation's dependencies and PyInstaller, kept apart from the dev .venv. Every build uses the same
#    Python (python-version.txt) and PyInstaller: either one changing replaces the whole runtime (base_library.zip, the
#    DLLs), which is hundreds of files for Update now, and a SharePoint build moving to a GitHub one failed (G#229).
$want = (Get-Content (Join-Path $PSScriptRoot "python-version.txt") -Raw).Trim()
$venv = Join-Path $Cache "venv"
$py = Join-Path $venv "Scripts\python.exe"
if (-not (Test-Path $py)) {
    if ($Python) { & $Python -m venv $venv } else { py "-$($want -replace '^(\d+\.\d+).*', '$1')" -m venv $venv }
    if ($LASTEXITCODE) { throw "Couldn't make the build venv" }
    & $py -m pip install -q --upgrade pip
}
$have = (& $py -c "import platform; print(platform.python_version())").Trim()
if ($have -ne $want) {
    throw "The build venv has Python $have, but releases are built with $want (desktop\python-version.txt). Install Python $want, delete $venv and build again."
}
& $py -m pip install -q -e $Repo "pyinstaller==6.22.3" "pyinstaller-hooks-contrib==2026.9" "pystray==0.19.5" "pillow==13.0.0"
if ($LASTEXITCODE) { throw "pip install failed" }

$env:SAW_ICON = Join-Path $Cache "station.ico"
& $py (Join-Path $PSScriptRoot "icon.py") $env:SAW_ICON
if ($LASTEXITCODE) { throw "Couldn't make the icon" }

# A running copy holds its files open; ask it to stop first. (Only if one is running: launching the exe
# otherwise would start it.)
$running = Join-Path $PSScriptRoot "dist\WorkStation\WorkStation.exe"
function Get-Running { Get-Process WorkStation -ErrorAction SilentlyContinue | Where-Object Path -eq $running }
if (Get-Running) {
    Start-Process $running -ArgumentList "--quit"
    foreach ($i in 1..30) {
        if (-not (Get-Running)) { break }
        Start-Sleep 1
    }
    if (Get-Running) { throw "WorkStation is still running; quit it from the tray and build again." }
}

# Reproducible: unchanged files come out byte for byte the same (PyInstaller's recipe: a fixed hash seed orders
# base_library.zip, and a fixed date goes in the exe's header), so Update now doesn't download what didn't change.
# WorkStation.exe itself changes with each version: its properties carry the version (station.spec).
$env:PYTHONHASHSEED = "1"
$env:SOURCE_DATE_EPOCH = "1767225600"
& $py -m PyInstaller --noconfirm --clean (Join-Path $PSScriptRoot "station.spec") `
    --distpath (Join-Path $PSScriptRoot "dist") --workpath (Join-Path $PSScriptRoot "build")
if ($LASTEXITCODE) { throw "PyInstaller failed" }
Remove-Item Env:PYTHONHASHSEED, Env:SOURCE_DATE_EPOCH

$out = Join-Path $PSScriptRoot "dist\WorkStation"
Copy-Item -Recurse $pg (Join-Path $out "pgsql")
# The installer, and the version it records in Settings > Apps.
Copy-Item (Join-Path $PSScriptRoot "install.ps1"), (Join-Path $PSScriptRoot "Install.cmd") $out
$appVersion = (Select-String -Path (Join-Path $Repo "saw\__init__.py") -Pattern 'APP_VERSION\s*=\s*"([^"]+)"').Matches[0].Groups[1].Value
Set-Content (Join-Path $out "version.txt") $appVersion -NoNewline
# Every file and its SHA-256, so the installed app knows what it has, and Update now downloads only what differs.
& $py (Join-Path $PSScriptRoot "release.py") manifest $out $appVersion
if ($LASTEXITCODE) { throw "Couldn't make the manifest" }
$mb = [math]::Round(((Get-ChildItem $out -Recurse -File | Measure-Object Length -Sum).Sum / 1MB))
Write-Output "Built $out ($mb MB)"
if ($Installer) {
    # One file for colleagues: per-user install, no admin. Inno Setup 6: winget install JRSoftware.InnoSetup --scope user
    $iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe") |
        Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $iscc) { throw "Inno Setup 6 isn't installed: winget install JRSoftware.InnoSetup --scope user" }
    # The privacy policy the installer shows, formatted.
    $privacy = Join-Path $PSScriptRoot "build\privacy.rtf"
    New-Item -ItemType Directory -Force (Split-Path $privacy) | Out-Null
    & $py (Join-Path $PSScriptRoot "privacy_rtf.py") (Join-Path $Repo "PRIVACY.md") $privacy
    if ($LASTEXITCODE) { throw "Couldn't make the privacy policy's RTF" }
    & $iscc /Q "/DAppVersion=$appVersion" "/DSource=$out" "/DPrivacy=$privacy" (Join-Path $PSScriptRoot "installer.iss")
    if ($LASTEXITCODE) { throw "Inno Setup failed" }
    $setup = Join-Path $PSScriptRoot "dist\WorkStation-Setup-$appVersion.exe"
    Write-Output ("Built $setup ({0} MB)" -f [math]::Round((Get-Item $setup).Length / 1MB))
    # Shared beside the installer, so testers can see what changed.
    & $py (Join-Path $PSScriptRoot "changelog_pdf.py") (Join-Path $PSScriptRoot "dist\WorkStation-Changelog.pdf")
    if ($LASTEXITCODE) { throw "Couldn't make the changelog PDF" }
}
