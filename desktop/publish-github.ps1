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
  It also settles GitHub's side of the release (desktop/github_refs.py): every "Closes GH#n" in a commit since the last
  release closes GitHub #n (an issue through the commit's own "Closes #n"; a pull request brought in by
  import-github-pr.ps1 is closed with a thank-you after the push), and the people behind imported pull requests are
  credited as co-authors of the commit. -WhatIf lists all of it.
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

# No named parameters, so git's own flags (-d, -D) can't be taken for one of this function's.
function Invoke-Git {
    $dir, $rest = $args[0], @($args | Select-Object -Skip 1)
    $out = & git -C $dir -c core.autocrlf=false @rest
    if ($LASTEXITCODE) { throw "git $($rest -join ' ') failed in $dir" }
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

# What this release closes on GitHub, and who it credits: "Closes GH#n" in the commits since the last release, and
# the people behind pull requests import-github-pr.ps1 brought in.
if (-not (Get-Command gh -ErrorAction SilentlyContinue)) { throw "The GitHub CLI (gh) isn't installed: winget install GitHub.cli" }
$slug = [regex]::Match($GitHub, 'github\.com[/:](.+?)(\.git)?$').Groups[1].Value
$refsPy = Join-Path $PSScriptRoot "github_refs.py"
$previous = & git -C $Repo describe --tags --abbrev=0 --match "v[0-9]*" "$commit^" 2>$null
$global:LASTEXITCODE = 0
$issues, $prs, $openPrs, $coauthors = @(), @(), @(), @()
if ($previous) {
    $refs = (& $py @pyArgs $refsPy scan $previous $commit --repo $Repo) | ConvertFrom-Json
    if ($LASTEXITCODE) { throw "Couldn't read the commits since $previous." }
    $coauthors = @($refs.coauthors)
    foreach ($n in @($refs.closes)) {
        $info = & gh api "repos/$slug/issues/$n" --jq '{pr: (.pull_request != null), state: .state, title: .title}' 2>$null
        if ($LASTEXITCODE -or -not $info) {
            $global:LASTEXITCODE = 0
            Write-Warning "A commit closes GH#$n, but $slug has no #$n; left out."
            continue
        }
        $i = $info | ConvertFrom-Json
        if ($i.pr) { $prs += $n; if ($i.state -eq "open") { $openPrs += $n } } else { $issues += $n }
        Write-Output ("Closes {0} #{1} ({2}): {3}" -f $(if ($i.pr) { "pull request" } else { "issue" }), $n, $i.state, $i.title)
    }
    $coauthors | ForEach-Object { Write-Output "Credits $_" }
    if (-not $refs.closes.Count) { Write-Output "No commit since $previous says Closes GH#n, so nothing on GitHub is closed." }
}
$messageFile = Join-Path $Cache "commit-message.txt"
$msgArgs = @("message", $version, "--out", $messageFile)
if ($issues) { $msgArgs += @("--issues") + $issues }
if ($prs) { $msgArgs += @("--prs") + $prs }
if ($coauthors) { $msgArgs += @("--coauthors") + $coauthors }
& $py @pyArgs $refsPy @msgArgs
if ($LASTEXITCODE) { throw "Couldn't write the commit message." }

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
Invoke-Git $clone commit -q -F $messageFile | Out-Null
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
foreach ($n in $openPrs) {
    & gh pr close $n -R $slug --comment "This is in WorkStation $version, which will be published shortly, and you're credited as a co-author of its release commit. Thank you!"
    if ($LASTEXITCODE) { Write-Warning "Couldn't close pull request #$n; close it by hand."; $global:LASTEXITCODE = 0 }
}
Write-Output "Pushed $tag. The release workflow is building it: https://github.com/loryanstrant/WorkStation/actions"
Write-Output "When it's done, publish the draft release: https://github.com/loryanstrant/WorkStation/releases"
