<#
.SYNOPSIS
  Releases a WorkStation version on GitHub: one commit with the source at that version, tagged, which starts the
  release workflow (.github/workflows/release.yml) that builds it and makes a draft release.

.DESCRIPTION
  Gitea is where WorkStation is worked on; GitHub gets a snapshot per release, without the history. This script:
    1. Takes the tree at -Ref (default: Gitea's main) and reads its version from saw/__init__.py. CHANGELOG.md must
       have a section for it, and neither Gitea nor GitHub may have its tag yet.
    2. Checks the snapshot before anything leaves this computer: desktop\public_check.py against the deny-list (kept
       outside the repo, in -DenyList) and gitleaks. Any match stops it.
    3. Puts the snapshot in a clone of the GitHub repo (in -Cache), commits it as "WorkStation <version>", and lists
       the images and other binary files that are new or changed, since neither check can read them.
    4. Asks, then pushes the commit and the tag v<version> together (the tag says "full: true" with -Full, for a
       version that needs the installer rather than Update now), and tags the same commit on Gitea.
  The workflow then builds the installer and Update now's packs and leaves a draft release: publish it on GitHub and
  every WorkStation sees it within a day. Pushing a workflow file needs the "workflow" scope:
  gh auth refresh -h github.com -s workflow

.EXAMPLE
  .\desktop\publish-github.ps1 -WhatIf   # make and check the snapshot; push nothing
  .\desktop\publish-github.ps1
  .\desktop\publish-github.ps1 -Full     # this version needs the installer
#>
[CmdletBinding(SupportsShouldProcess, ConfirmImpact = "High")]
param(
    [string]$Ref = "origin/main",
    [switch]$Full,
    [string]$GitHub = "https://github.com/loryanstrant/WorkStation.git",
    [string]$Cache = (Join-Path $env:LOCALAPPDATA "WorkStation-build"),
    [string]$DenyList = (Join-Path $env:LOCALAPPDATA "WorkStation-build\public-denylist.txt"),
    [string]$Gitleaks
)
$ErrorActionPreference = "Stop"
$Repo = Split-Path -Parent $PSScriptRoot

function Invoke-Git([string]$Dir) {
    $out = & git -C $Dir -c core.autocrlf=false @args
    if ($LASTEXITCODE) { throw "git $($args -join ' ') failed in $Dir" }
    $out
}

# 1. The version at -Ref.
Invoke-Git $Repo fetch -q origin --tags | Out-Null
$commit = Invoke-Git $Repo rev-parse --verify "$Ref^{commit}"
$init = (Invoke-Git $Repo show "${commit}:saw/__init__.py") -join "`n"
$version = [regex]::Match($init, 'APP_VERSION\s*=\s*"([^"]+)"').Groups[1].Value
if (-not $version) { throw "No APP_VERSION in saw/__init__.py at $Ref." }
$tag = "v$version"
$changelog = (Invoke-Git $Repo show "${commit}:CHANGELOG.md") -join "`n"
if ($changelog -notmatch "(?m)^## $([regex]::Escape($version))\b") { throw "CHANGELOG.md at $Ref has no section for $version." }
$whatsNew = (Invoke-Git $Repo show "${commit}:saw/data/whats_new.md") -join "`n"
if ($whatsNew -notmatch "(?m)^## $([regex]::Escape($version))\s*$") {
    Write-Warning "saw/data/whats_new.md has no highlights for $version, so people updating won't see what's new in it."
}
$giteaTag = & git -C $Repo rev-parse -q --verify "refs/tags/$tag^{commit}"
if ($giteaTag -and $giteaTag -ne $commit) { throw "Gitea's $tag is on $giteaTag, not $Ref ($commit)." }
if (& git ls-remote --tags $GitHub "refs/tags/$tag") { throw "GitHub already has $tag." }
Write-Output "WorkStation $version from $Ref ($($commit.Substring(0, 10)))"

# 2. The snapshot, checked before it goes anywhere.
New-Item -ItemType Directory -Force $Cache -WhatIf:$false | Out-Null
$snap = Join-Path $Cache "snapshot"
$zip = Join-Path $Cache "snapshot.zip"
if (Test-Path $snap) { Remove-Item -Recurse -Force $snap -WhatIf:$false }
Invoke-Git $Repo archive --format=zip -o $zip $commit | Out-Null
Expand-Archive $zip $snap -WhatIf:$false
Remove-Item $zip -WhatIf:$false

$py, $pyArgs = (Join-Path $Cache "venv\Scripts\python.exe"), @()
if (-not (Test-Path $py)) { $py, $pyArgs = "py", @("-3") }
& $py @pyArgs (Join-Path $PSScriptRoot "public_check.py") $snap --deny $DenyList
if ($LASTEXITCODE) { throw "The snapshot didn't pass the deny-list check; nothing was published." }

if (-not $Gitleaks) {
    $Gitleaks = @((Join-Path $Cache "gitleaks.exe"), (Get-Command gitleaks -ErrorAction SilentlyContinue).Source) |
        Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
}
if (-not $Gitleaks) { throw "gitleaks isn't installed: winget install Gitleaks.Gitleaks, or put gitleaks.exe in $Cache" }
& $Gitleaks dir $snap --no-banner --redact
if ($LASTEXITCODE) { throw "gitleaks found something that looks like a secret; nothing was published." }

# 3. Into the GitHub clone, as the next commit on main.
$clone = Join-Path $Cache "github"
if (-not (Test-Path (Join-Path $clone ".git"))) { & git clone -q $GitHub $clone; if ($LASTEXITCODE) { throw "Couldn't clone $GitHub" } }
Invoke-Git $clone config core.autocrlf false | Out-Null
Invoke-Git $clone fetch -q origin --prune | Out-Null
if (& git -C $clone rev-parse -q --verify refs/remotes/origin/main) {
    Invoke-Git $clone checkout -q -B main origin/main | Out-Null
    Invoke-Git $clone reset -q --hard origin/main | Out-Null
} else {
    # The first release: the repo is empty (drop a commit an earlier run couldn't push).
    if (& git -C $clone rev-parse -q --verify refs/heads/main) { Invoke-Git $clone update-ref -d refs/heads/main | Out-Null }
    $global:LASTEXITCODE = 0
    Invoke-Git $clone symbolic-ref HEAD refs/heads/main | Out-Null
}
& robocopy $snap $clone /MIR /XD (Join-Path $clone ".git") /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { throw "Couldn't copy the snapshot into $clone (robocopy $LASTEXITCODE)" }
$global:LASTEXITCODE = 0
Invoke-Git $clone add -A | Out-Null
$stat = Invoke-Git $clone diff --cached --shortstat
if (-not $stat) { throw "Nothing has changed since the last release on GitHub." }
Write-Output "Changes since the last release on GitHub:$stat"
$binaries = Invoke-Git $clone diff --cached --numstat --diff-filter=AM | Where-Object { $_ -match '^-\t-\t' } |
    ForEach-Object { $_ -replace '^-\t-\t', '' }
if ($binaries) {
    Write-Warning "Look at these new or changed binary files before you agree: neither check can read them."
    $binaries | ForEach-Object { Write-Output "  $_" }
}

# 4. Commit, tag and push together; then tag Gitea.
$target = "$GitHub, main and $tag" + $(if ($Full) { " (needs the installer)" } else { "" })
if (-not $PSCmdlet.ShouldProcess($target, "Push WorkStation $version")) { return }
Invoke-Git $clone commit -q -m "WorkStation $version" | Out-Null
$tagNotes = @("-m", "WorkStation $version")
if ($Full) { $tagNotes += @("-m", "full: true") }
Invoke-Git $clone tag -a $tag @tagNotes | Out-Null
& git -C $clone push --atomic origin main $tag
if ($LASTEXITCODE) {
    Invoke-Git $clone tag -d $tag | Out-Null  # the commit stays only until the next run resets the clone
    throw "Couldn't push to GitHub. If it refused the workflow files: gh auth refresh -h github.com -s workflow"
}
if (-not $giteaTag) {
    Invoke-Git $Repo tag -a $tag $commit -m "WorkStation $version" | Out-Null
    Invoke-Git $Repo push -q origin $tag | Out-Null
}
Write-Output "Pushed $tag. The release workflow is building it: https://github.com/loryanstrant/WorkStation/actions"
Write-Output "When it's done, publish the draft release: https://github.com/loryanstrant/WorkStation/releases"
