<#
.SYNOPSIS
  Brings a GitHub pull request into Gitea for review, as a branch and a Gitea pull request, with its author kept.

.DESCRIPTION
  GitHub only gets one commit per release (publish-github.ps1), so a pull request there is never merged on GitHub: the
  next release would overwrite it. This script:
    1. Reads the pull request (it must be open) and fetches it into the GitHub clone publish-github.ps1 keeps in
       -Cache.
    2. Applies its changes, against the release it was based on, to a new branch github/pr-<n> off Gitea's main, in
       a separate worktree, so your own checkout isn't touched. If they don't apply cleanly, it stops and leaves the
       worktree for you to finish.
    3. Commits them as one commit, authored by the pull request's author (anyone else who wrote its commits is a
       co-author), with its description, "Closes GH#<n>" and "Imported-from: <url>" (desktop/github_refs.py). The
       release that includes it closes the GitHub pull request and credits them. It's one commit even if the pull
       request had several; their messages stay on GitHub.
    4. Lists the files it changes, and warns about the ones that run at release time or on people's PCs.
    5. Asks, then pushes the branch to Gitea, opens a Gitea pull request, and thanks the contributor on GitHub.
  Review and merge it on Gitea like any other pull request.

.EXAMPLE
  .\desktop\import-github-pr.ps1 30 -WhatIf   # apply and commit it locally, show what it changes; push nothing
  .\desktop\import-github-pr.ps1 30
#>
[CmdletBinding(SupportsShouldProcess, ConfirmImpact = "High")]
param(
    [Parameter(Mandatory)][int]$Number,
    [string]$GitHub = "https://github.com/loryanstrant/WorkStation.git",
    [string]$Cache = (Join-Path $env:LOCALAPPDATA "WorkStation-build")
)
$ErrorActionPreference = "Stop"
$Repo = Split-Path -Parent $PSScriptRoot
$slug = [regex]::Match($GitHub, 'github\.com[/:](.+?)(\.git)?$').Groups[1].Value
$branch = "github/pr-$Number"

# No named parameters, so git's own flags (-d, -D) can't be taken for one of this function's.
function Invoke-Git {
    $dir, $rest = $args[0], @($args | Select-Object -Skip 1)
    $out = & git -C $dir -c core.autocrlf=false @rest
    if ($LASTEXITCODE) { throw "git $($rest -join ' ') failed in $dir" }
    $out
}

# 1. The pull request.
if (-not (Get-Command gh -ErrorAction SilentlyContinue)) { throw "The GitHub CLI (gh) isn't installed: winget install GitHub.cli" }
$prJson = & gh pr view $Number -R $slug --json number,title,body,url,state,author,commits
if ($LASTEXITCODE) { throw "Couldn't read pull request #$Number on $slug." }
$pr = $prJson | ConvertFrom-Json
if ($pr.state -ne "OPEN") { throw "Pull request #$Number is $($pr.state.ToLower()), not open." }
Invoke-Git $Repo fetch -q origin | Out-Null
if (& git -C $Repo ls-remote --heads origin $branch) { throw "Gitea already has ${branch}: it's been imported before." }

New-Item -ItemType Directory -Force $Cache -WhatIf:$false | Out-Null
$clone = Join-Path $Cache "github"
if (-not (Test-Path (Join-Path $clone ".git"))) { & git clone -q $GitHub $clone; if ($LASTEXITCODE) { throw "Couldn't clone $GitHub" } }
Invoke-Git $clone fetch -q origin --prune "+refs/pull/$Number/head:refs/pr/$Number" "+refs/heads/main:refs/remotes/origin/main" | Out-Null
$base = Invoke-Git $clone merge-base refs/remotes/origin/main "refs/pr/$Number"
Write-Output "#$Number $($pr.title), by @$($pr.author.login), based on '$(Invoke-Git $clone log -1 --format=%s $base)'"

# Who wrote it: the pull request's author first, then anyone else who wrote its commits (co-authors).
$people = @()
foreach ($c in @($pr.commits)) {
    foreach ($a in @($c.authors)) {
        $email = $a.email
        if (-not $email -and $a.login) {  # hidden address: GitHub's noreply form, which still credits them
            $id = & gh api "users/$($a.login)" --jq .id 2>$null
            if (-not $LASTEXITCODE -and $id) { $email = "$id+$($a.login)@users.noreply.github.com" }
            $global:LASTEXITCODE = 0
        }
        if (-not $email) { continue }
        $name = if ($a.name) { $a.name } elseif ($a.login) { $a.login } else { $email }
        $who = "$name <$email>"
        if ($people -contains $who -or $who -match '\[bot\]|^Copilot <|<noreply@github\.com>|<noreply@anthropic\.com>') { continue }
        if ($a.login -and $a.login -eq $pr.author.login) { $people = @($who) + $people } else { $people += $who }
    }
}
if (-not $people) { throw "Couldn't tell who wrote pull request #$Number." }

# 2. Its changes, onto Gitea's main in a worktree of its own.
$patch = Join-Path $Cache "pr-$Number.patch"
Invoke-Git $clone diff --binary --full-index $base "refs/pr/$Number" "--output=$patch" | Out-Null
if (-not (Get-Item $patch).Length) { throw "Pull request #$Number changes nothing." }
$files = Invoke-Git $clone diff --name-status $base "refs/pr/$Number"
$wt = Join-Path $Cache "import-pr-$Number"
if (Test-Path $wt) { throw "$wt is left from an earlier try: finish it, or remove it with git worktree remove --force `"$wt`" and git branch -D $branch" }
Invoke-Git $Repo worktree add -q -b $branch $wt origin/main | Out-Null
& git -C $wt -c core.autocrlf=false apply --3way --index $patch
if ($LASTEXITCODE) {
    throw "Pull request #$Number doesn't apply cleanly to Gitea's main. Resolve the conflicts in $wt (git status there), commit with the author kept, and push $branch yourself; or remove the worktree and branch to give up."
}

# 3. One commit, with the author kept and the trailers the release reads.
$messageFile = Join-Path $Cache "pr-$Number-message.txt"
$data = @{ number = $Number; title = $pr.title; url = $pr.url; body = $pr.body; coauthors = @($people | Select-Object -Skip 1) } |
    ConvertTo-Json -Compress
$py, $pyArgs = (Join-Path $Cache "venv\Scripts\python.exe"), @()
if (-not (Test-Path $py)) { $py, $pyArgs = "py", @("-3") }
$source = Join-Path $Cache "pr-$Number.json"
[IO.File]::WriteAllText($source, $data, [Text.UTF8Encoding]::new($false))
& $py @pyArgs (Join-Path $PSScriptRoot "github_refs.py") import-message $source $messageFile
if ($LASTEXITCODE) { throw "Couldn't write the commit message." }
Remove-Item $source -WhatIf:$false
Invoke-Git $wt commit -q -F $messageFile --author $people[0] | Out-Null

# 4. What it changes.
Write-Output "Author: $($people[0])$(if ($people.Count -gt 1) { "; co-authors: $(($people | Select-Object -Skip 1) -join ', ')" })"
Write-Output "Changes:"
$files | ForEach-Object { Write-Output "  $_" }
$risky = $files | Where-Object { $_ -match '\s(\.github/|desktop/.*\.(ps1|py|iss)$|scripts/.*\.ps1$|pyproject\.toml$|frontend/package(-lock)?\.json$)' }
if ($risky) {
    Write-Warning "These run at release time or on people's PCs, or change what's installed. Read them closely:"
    $risky | ForEach-Object { Write-Output "  $_" }
}

# 5. Gitea branch and pull request, and a thank-you on GitHub.
if (-not $PSCmdlet.ShouldProcess("Gitea branch $branch, a Gitea pull request, and a comment on GitHub #$Number", "Import pull request #$Number")) {
    Invoke-Git $Repo worktree remove --force $wt | Out-Null
    Invoke-Git $Repo branch -q -D $branch | Out-Null
    Write-Output "Nothing pushed; the worktree and branch are removed."
    return
}
Invoke-Git $wt push -q -u origin $branch | Out-Null
$origin = Invoke-Git $Repo remote get-url origin
$m = [regex]::Match($origin, '^(https?://[^/]+)/(.+?)(\.git)?$')
$api = "$($m.Groups[1].Value)/api/v1/repos/$($m.Groups[2].Value)/pulls"
$cred = "protocol=$(([uri]$origin).Scheme)`nhost=$(([uri]$origin).Host)`n`n" | git credential fill
$token = ($cred | Where-Object { $_ -like "password=*" }) -replace "^password=", ""
$author = ($people[0] -replace '\s*<.*$', '').Trim()
$body = @"
From GitHub pull request [#$Number]($($pr.url)) by @$($pr.author.login), brought in with ``desktop/import-github-pr.ps1``.

The commit is authored by $author and closes GH#$Number when the release that includes it is published. Review it like any other pull request; comments for the contributor go on GitHub.

$($pr.body)
"@
$giteaPr = Invoke-RestMethod -Method Post -Uri $api -Headers @{ Authorization = "token $token" } -ContentType "application/json; charset=utf-8" `
    -Body ([Text.Encoding]::UTF8.GetBytes((@{ head = $branch; base = "main"; title = "$($pr.title) (GH#$Number)"; body = $body } | ConvertTo-Json)))
Invoke-Git $Repo worktree remove $wt | Out-Null
& gh pr comment $Number -R $slug --body "Thanks, @$($pr.author.login)! WorkStation is developed in a private repository and published here as one commit per release, so pull requests aren't merged on GitHub. I've brought this one across for review. If it's accepted, it'll be in the next release: this pull request will be closed then, and you'll be credited as a co-author of the release commit. Any questions about it will come here."
if ($LASTEXITCODE) { Write-Warning "Couldn't comment on GitHub #$Number." }
Write-Output "Gitea pull request #$($giteaPr.number): $($m.Groups[1].Value)/$($m.Groups[2].Value)/pulls/$($giteaPr.number)"
