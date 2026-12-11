<#
.SYNOPSIS
  Shows why WorkStation is on the AI model it's on and why it isn't suggesting topics, and saves the evidence in a zip
  to send to Loryan.

.DESCRIPTION
  Read-only: it only asks the running WorkStation (http://127.0.0.1:8015) what it knows, and reads lines from its log.
  It changes nothing, starts nothing and sends nothing anywhere.

  On screen: the AI model in use, what the daily AI model check found and when it runs next, the AI calls and tokens
  per task over the last 7 days (and how many went on the cheaper Flex tier), and how topic suggestions are doing
  (suggestions waiting, conversations without a topic, how many the AI model has read, and any failures in the log).

  The zip (on your Desktop) holds the same summary, WorkStation's status, the AI model check, the AI usage counts, the
  update check, the last 25 runs' numbers, and the log lines about the AI model, analysis and topics. It doesn't hold
  any messages, but log lines can name a chat, notebook or topic: look through it before you send it.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\collect-diagnostics.ps1
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\collect-diagnostics.ps1 -NoZip
#>
[CmdletBinding()]
param(
    [int]$Port = $(if ($env:SAW_PORT) { [int]$env:SAW_PORT } else { 8015 }),
    [string]$DataFolder = $(if ($env:SAW_HOME) { $env:SAW_HOME } else { Join-Path $env:LOCALAPPDATA "WorkStation\app" }),
    [string]$OutDir = [Environment]::GetFolderPath("Desktop"),
    [switch]$NoZip
)

$ErrorActionPreference = "Stop"
$base = "http://127.0.0.1:$Port"
$summary = New-Object System.Collections.Generic.List[string]
function Say([string]$text = "", [string]$colour = "Gray") {
    Write-Host $text -ForegroundColor $colour
    $summary.Add($text)
}
function Get-Api([string]$path) {
    try { return Invoke-RestMethod "$base$path" -UseBasicParsing -TimeoutSec 30 } catch { return $null }
}
function When($iso) {
    if (-not $iso) { return "never" }
    try {
        # PowerShell 7 already turns ISO dates into DateTime; Windows PowerShell leaves them as text.
        $d = if ($iso -is [datetime]) { [DateTimeOffset]$iso } else { [DateTimeOffset]::Parse([string]$iso, [Globalization.CultureInfo]::InvariantCulture) }
        return $d.ToLocalTime().ToString("ddd d MMM, h:mm tt")
    } catch { return [string]$iso }
}

$status = Get-Api "/api/status"
if (-not $status) {
    Write-Host "WorkStation isn't answering on $base. Start it (or check it's running), then run this again." -ForegroundColor Red
    exit 1
}
$model = Get-Api "/api/setup/model"
$updates = Get-Api "/api/updates"
$runs = @(Get-Api "/api/runs" | ForEach-Object { $_ })  # Windows PowerShell returns the array as one object
$topics = Get-Api "/api/projects"

Say "WorkStation diagnostics, $(Get-Date -Format 'ddd d MMM yyyy, h:mm tt')" "Cyan"
Say "Version $($status.version), signed in as $($status.me.email)"
Say ""

# ---------------------------------------------------------------- updates
Say "UPDATES" "Cyan"
$latest = $updates.latest.version
$ready = $updates.ready.version
Say "Running:          $($status.version)"
Say "Newest published: $(if ($latest) { "$latest ($(When $updates.latest.published))" } else { 'unknown' })"
Say "Last checked:     $(When $updates.checked_at)$(if ($updates.error) { ": $($updates.error)" })"
if ($ready) { Say "Downloaded and ready: $ready" }
$behind = $updates.available -or ($latest -and $latest -ne $status.version)
$verdict = if (-not $updates) { "Couldn't read the update check." }
    elseif ($updates.error) { "The update check is failing: $($updates.error)" }
    elseif ($behind -and $ready -eq $latest) { "$latest is downloaded and waiting. Click Update now (the banner, or About) and WorkStation restarts on it in under a minute." }
    elseif ($behind) { "$latest is available. Click Update now (the banner, or About), or run the installer from the releases page." }
    else { "Up to date." }
Say "=> $verdict" "Yellow"
Say ""

# ---------------------------------------------------------------- collection
Say "COLLECTION" "Cyan"
$col = $status.collection
$lr = $status.last_run
Say "Last run:         $(if ($lr) { "$(When $lr.finished_at): $($lr.status)" } else { 'none yet' })"
if ($col) {
    Say "Working since:    $(if ($col.last_success) { When $col.last_success } else { 'never' })"
    Say "Failed in a row:  $($col.failed_runs), since $(When $col.since)"
    Say "Last error:       $($col.error)"
}
$hasHealth = $status -and ($status.PSObject.Properties.Name -contains "collection")  # arrived after 0.9.3
$verdict = if (-not $hasHealth) { "This version doesn't check whether collection is working. See Settings -> History and runs." }
    elseif ($col.kind -eq "signin") { "The Logic App's connections to Microsoft 365 have lost their sign-in. In the Azure portal, open API connections; for each one in Error: Edit API connection, Authorize, Save. Then Check again in WorkStation." }
    elseif ($col.kind -eq "failing") { "Collection keeps failing: see the last error above." }
    else { "Collecting normally." }
Say "=> $verdict" "Yellow"
Say ""

# ---------------------------------------------------------------- AI model
Say "AI MODEL" "Cyan"
$hasKeeper = $model -and ($model.PSObject.Properties.Name -contains "keeper")  # the daily check arrived in 0.7.0
$k = $model.keeper
$m = $model.managed
$named = $updates.latest.ai_model
Say "In use:           $($status.llm.model)$(if (-not $status.llm.enabled) { ' (AI is OFF)' })"
Say "Best WorkStation knows of: $($model.best)"
Say "Named for everyone: $(if ($named) { $named } else { 'none (each WorkStation moves to the best model it has quota for)' })"
if ($m) { Say "Looked after:     $($m.model) on $($m.account) ($($m.location))$(if ($m.adopted) { ', adopted' })" }
if ($k) {
    Say "Last check:       $(When $k.checked_at): $($k.status)$(if ($k.failures) { ", $($k.failures) failure(s) in a row" })"
    Say "Next check:       $(When $k.next_at)"
    if ($k.waiting_for) { Say "Waiting for:      $($k.waiting_for)" }
    if ($k.tier) { Say "Quota tier:       $($k.tier)" }
    if ($k.seen) { Say "Last saw:         $($k.seen)" }
    if ($k.note) { Say "Note:             $($k.note)" }
    if ($k.switched_from) { Say "Switched from:    $($k.switched_from)" }
} elseif ($hasKeeper) {
    Say "Last check:       none recorded yet"
} else {
    Say "Last check:       this version has no daily AI model check"
}
$verdict = if (-not $hasKeeper) { "$($status.version) doesn't keep the AI model current by itself; that arrived in 0.7.0. Update (see above) and it checks on its first run after restarting." }
    elseif (-not $k) { "The AI model check hasn't run yet. It runs in the background once a day after setup." }
    elseif ($k.status -eq "blocked") { "The check is stuck: $($k.note) Fix that (Settings -> AI model) and it tries again." }
    elseif ($k.status -eq "left_alone") { "WorkStation doesn't manage this model (it isn't on Azure, or your Azure sign-in can't see it). It stays as it is." }
    elseif ($k.waiting_for -and $k.waiting_for -ne $status.llm.model -and $k.waiting_why) { "Working as designed: $($k.waiting_why)" }
    elseif ($k.waiting_for -and $k.waiting_for -ne $status.llm.model) { "Working as designed: $($k.waiting_for) isn't available to your subscription in $($m.location) (not offered there, or under 10K tokens/minute of quota left). It checks again daily." }
    elseif ($status.llm.model -eq $model.best) { "On the best model. Nothing to do." }
    else { "The check ran fine. If this model still looks wrong, send the zip to Loryan." }
Say "=> $verdict" "Yellow"
Say ""

# ---------------------------------------------------------------- AI usage per task
$usage = Get-Api "/api/llm/usage?days=7"
if ($usage) {
    Say "AI USAGE, LAST 7 DAYS" "Cyan"
    Say "Background work on the cheaper Flex tier: $(if ($usage.flex) { 'on' } else { 'off' })"
    $names = @($usage.tasks.PSObject.Properties)
    if (-not $names.Count) { Say "No AI calls counted yet (counting started in the version after 0.9.3)." }
    foreach ($t in $names) {
        $v = $t.Value
        Say ("  {0,-16} {1,6} calls  {2,10:N0} in  {3,9:N0} out  flex {4}  fell back {5}  failed {6}" -f $t.Name, $v.calls, $v.input, $v.output, $v.flex, $v.fell_back, $v.failed)
    }
    Say ""
}

# ---------------------------------------------------------------- topics
Say "TOPICS" "Cyan"
$active = @($topics.projects).Count
$waiting = @($topics.suggestions).Count
$unassigned = $topics.unassigned.active_threads
Say "Topics:           $active"
Say "Suggestions waiting for you: $waiting (it stops suggesting at 8)"
Say "Active conversations with no topic: $unassigned"
$sum = @{ llm = 0; heuristic = 0; errors = 0; suggested = 0; suggestErrors = 0; tries = 0 }
foreach ($r in $runs) {
    $st = $r.stats
    if (-not $st) { continue }
    $sum.llm += [int]$st.analysed_llm; $sum.heuristic += [int]$st.analysed_heuristic; $sum.errors += [int]$st.analysis_errors
    if ($null -ne $st.topics_suggested) { $sum.tries++; $sum.suggested += [int]$st.topics_suggested }
    $sum.suggestErrors += [int]$st.topics_suggest_error
}
$backlog = if ($runs.Count) { $runs[0].stats.analysis_backlog } else { $null }
$span = if ($runs.Count) { "$(When $runs[-1].requested_at) to $(When $runs[0].requested_at)" } else { "no runs" }
Say "Last $($runs.Count) runs ($span):"
Say "  read by the AI model: $($sum.llm), by simple rules: $($sum.heuristic), AI errors: $($sum.errors), still to read: $backlog"
Say "  runs where topic suggestions were due: $($sum.tries), topics suggested: $($sum.suggested), failed: $($sum.suggestErrors)"

# ---------------------------------------------------------------- the log
$logDir = Join-Path $DataFolder "logs"
$logs = @(Get-ChildItem $logDir -Filter "station.log*" -ErrorAction SilentlyContinue | Sort-Object LastWriteTime)
$pattern = "saw\.(model_keeper|setup_model|topics|analyse|followup_check|pipeline|updates|llmconfig):|AI model|topic suggestions|LLM analysis failed| ERROR "
$lines = @()
foreach ($f in $logs) { $lines += @(Select-String -Path $f.FullName -Pattern $pattern | ForEach-Object { $_.Line }) }
$lines = @($lines | ForEach-Object { if ($_.Length -gt 600) { $_.Substring(0, 600) + " ..." } else { $_ } })
$topicFails = @($lines | Where-Object { $_ -match "topic suggestions failed" })
$analysisFails = @($lines | Where-Object { $_ -match "LLM analysis failed" })
$firstLine = if ($lines.Count) { ($lines[0] -split " ")[0] } else { "-" }
Say "Log ($($logs.Count) file(s), from $firstLine): topic suggestion failures: $($topicFails.Count), AI analysis failures: $($analysisFails.Count)"
if ($topicFails.Count) { Say "  last: $($topicFails[-1])" "DarkYellow" }
if ($analysisFails.Count) { Say "  last: $($analysisFails[-1])" "DarkYellow" }

$why = if (-not $status.llm.enabled) { "The AI model is off, so topics are never suggested. Set one up in Settings -> AI model." }
    elseif ($waiting -ge 8) { "8 suggestions are waiting, so it has stopped suggesting more. Accept or reject them in Topics (the strip above your topics)." }
    elseif ($topicFails.Count) {
        $last = $topicFails[-1]
        if ($last -match "Expecting value|Unterminated|Extra data|JSONDecodeError|incomplete|max_output") {
            "Topic suggestions fail every day: the AI model's answer comes back cut off or empty. Likely its output limit (reasoning models such as gpt-5-mini use part of it to think)."
        } else { "Topic suggestions fail every day: see the last failure above." }
    }
    elseif ($sum.llm -eq 0 -and $sum.heuristic -gt 0) { "Conversations are only being read by simple rules, not the AI model, and only AI-read ones count for topics. Check AI errors above." }
    elseif ($sum.tries -and $sum.suggested -eq 0 -and $unassigned -ge 5) { "Suggestions run but the model's ideas are all dropped (each needs 2 matching conversations and a new name). Send the zip to Loryan." }
    else { "Nothing obviously wrong in the last day. Suggestions run once a day; send the zip to Loryan if there are still none tomorrow." }
Say "=> $why" "Yellow"
Say ""

# ---------------------------------------------------------------- the zip
if ($NoZip) { exit 0 }
$stamp = Get-Date -Format "yyyyMMdd-HHmm"
$work = Join-Path $env:TEMP "WorkStation-diagnostics-$stamp"
New-Item -ItemType Directory -Force $work | Out-Null
$summary | Set-Content (Join-Path $work "summary.txt") -Encoding UTF8
$status | ConvertTo-Json -Depth 6 | Set-Content (Join-Path $work "status.json") -Encoding UTF8
$model | ConvertTo-Json -Depth 6 | Set-Content (Join-Path $work "ai-model.json") -Encoding UTF8
if ($usage) { $usage | ConvertTo-Json -Depth 6 | Set-Content (Join-Path $work "ai-usage.json") -Encoding UTF8 }
$u = if ($updates) { $updates | Select-Object * -ExcludeProperty notes } else { $null }
if ($u -and $u.latest) { $u.latest = $u.latest | Select-Object * -ExcludeProperty notes }
$u | ConvertTo-Json -Depth 6 | Set-Content (Join-Path $work "updates.json") -Encoding UTF8
$runs | Select-Object id, trigger, status, requested_at, finished_at, error, stats | ConvertTo-Json -Depth 6 |
    Set-Content (Join-Path $work "runs.json") -Encoding UTF8
[pscustomobject]@{
    topics = $active; suggestions_waiting = $waiting; unassigned_active_threads = $unassigned
    suggestion_names = @($topics.suggestions | ForEach-Object { $_.name })
} | ConvertTo-Json -Depth 4 | Set-Content (Join-Path $work "topics.json") -Encoding UTF8
$lines | Set-Content (Join-Path $work "log-extract.txt") -Encoding UTF8
[pscustomobject]@{
    windows = [Environment]::OSVersion.VersionString; powershell = $PSVersionTable.PSVersion.ToString()
    timezone = (Get-TimeZone).Id; port = $Port; home = $DataFolder
    env = @(Get-ChildItem env: | Where-Object { $_.Name -like "SAW_*" -and $_.Name -notmatch "KEY|SECRET|PASSWORD|TOKEN" } | ForEach-Object { "$($_.Name)=$($_.Value)" })
} | ConvertTo-Json -Depth 4 | Set-Content (Join-Path $work "machine.json") -Encoding UTF8

$zip = Join-Path $OutDir "WorkStation-diagnostics-$stamp.zip"
Compress-Archive -Path (Join-Path $work "*") -DestinationPath $zip -Force
Remove-Item $work -Recurse -Force
Write-Host "Saved $zip" -ForegroundColor Green
Write-Host "Look through it, then send it to Loryan. Nothing has been sent anywhere." -ForegroundColor Green
