# How WorkStation works

The detail behind each feature: what WorkStation collects, how often, and how it's used. For setting it up, see
[Installing WorkStation](install.md); for what leaves your PC, [PRIVACY.md](../PRIVACY.md).

## Architecture

```
Your laptop (the WorkStation app)                  Azure (pass-through only)
┌──────────────────────────────┐   HTTPS + SAS    ┌─────────────────────────┐
│ worker  ── collect ─────────────────────────────▶ Logic App proxy        │──▶ Work IQ MCP (Mail, Teams,
│   │        (mail, Teams,     │                  │ (Request trigger,      │    Calendar, Me, Copilot,
│   │         calendar, recaps,│                  │  run history secured)  │    OneDrive, SharePoint)
│   │         files, tasks)    │                  │                        │──▶ Planner, To Do, OneNote, Users,
│   │                          │                  │                        │    Viva Engage (GET only), Word
│   ▼                          │                  └─────────────────────────┘
│ Postgres ◀── analyse ───────────────────────────▶ Your AI provider
│   ▲                          │                    (Responses API)
│ api + portal (localhost)     │
└──────────────────────────────┘
```

WorkStation runs on your own PC, as a Windows app. Microsoft 365 is reached one of [two ways](outlook-sign-in.md),
which you choose. The diagram shows the **Logic App**: an Azure Logic App in your own subscription that relays to the
Work IQ MCP connectors under your own sign-in, so no app registration or admin consent is needed. Analysis uses the
provider selected in setup or Settings → AI model.

With **Sign in with Microsoft**, the collector calls Microsoft Graph from your PC with a delegated token
(`saw/graph_auth.py`, `saw/graph.py`), through the same collectors. It reads Outlook mail, calendar and your profile
only: the Teams, recap, file, task, OneNote, Viva Engage and directory features below need the Logic App. Email drafts
and calendar blocks work either way, after an extra permission. Switching ways keeps what's been collected, without
duplicating mail or events. The token is encrypted on your PC and only sent to `graph.microsoft.com` and Microsoft's
sign-in service.

## What it collects and does

- **Today:** your meetings, each with the open conversations on that topic; what needs you; what
  you're waiting on; the last 24 hours.
- **Topics:** work organised by **client** (who it's for, matched by email domains or names) and
  **topic** (what it's about): engagements, opportunities, themes that cut across clients (tags,
  e.g. a product), events and internal work. Each has its live conversations across email, Teams and
  meetings, the asks, commitments and decisions, tasks, upcoming meetings, the people involved, and
  its documents: files in your OneDrive client folders (`aaCLIENTS/<Client> - <Topic>`, every 6
  hours), files shared in its conversations (attachments, SharePoint/OneDrive links, Teams files),
  and recently edited SharePoint/OneDrive documents that match its name or keywords (every 3 hours).
  Once a day WorkStation suggests new topics for work that keeps coming up; you add or reject them.
- **Tasks:** Planner tasks assigned to you and your Microsoft To Do tasks (including flagged emails),
  every 30 minutes, matched to a client and topic. On Asked of me, topic pages and Today. Read-only.
- **Meeting prep:** **Prep me** on any upcoming meeting (Today, or a topic's meetings) writes a
  two-minute brief: what it's for, where things stand, who's who (title, organisation, what's live with
  each person), open loops and who owns them, talking points, watch-outs, and the documents and notes
  to have open. Built from the invitation, recent conversations with each attendee, the topic's open
  loops, tasks and decisions, earlier meetings in the series (with recaps) and related documents.
  Cached per meeting; **Refresh** to redo it.
- **Files:** every document in one place, newest activity first: opened in my work browser, filed in
  my client folders, shared in email and Teams, found for a topic, and my OneNote pages. Filter by
  client or topic, type and where it came from; find by name, folder, conversation or note text.
  Each file's client and topic is checked against the file itself, in order: what I set (**change** on
  any file), my client folder, its name, where it lives in SharePoint or OneDrive (looked up once), the
  conversations it was shared in, then a theme its name mentions. A topic search only finds leads:
  results nothing ties to anything are dropped and not stored again.
- **Browser history (optional):** documents, SharePoint sites, work apps and web searches from the
  **work** Edge profiles listed in `SAW_BROWSER_PROFILES` (personal profiles are never read), every
  30 minutes, matched to clients and topics, kept 120 days. Read from a copy of each profile's History
  database through a read-only mount; sign-in pages and query strings are dropped. Feeds Files, meeting
  prep, Profile and Ask ("what have I been looking at?").
- **OneNote:** pages changed in the last 120 days in my notebooks, as text, matched to clients and topics;
  in Files, meeting prep, Ask and Profile.
- **People:** directory title, department, organisation and manager for the people I deal with and
  everyone in my next few days of meetings (Office 365 Users), refreshed every two weeks.
- **Work patterns:** where my time goes over the last week, 4 or 12 weeks: meeting hours a week (by
  client and topic, organised by me, with people outside, back to back), focus time (free blocks of an
  hour or more in working hours), after-hours work, how quickly I reply (by channel and person), my
  typical working day, a weekday-by-hour heatmap and browser visits by kind of site, each against the
  previous period. Days off and days onsite are recognised from out-of-office blocks. Working hours are
  `SAW_WORK_START_HOUR`, `SAW_WORK_END_HOUR` and `SAW_WORK_DAYS`; 120 days of past meetings are fetched
  once for it (`SAW_CALENDAR_HISTORY_DAYS`). Computed on request; nothing new is stored.
- **Viva Engage:** threads from my Following feed and the whole network (every 30 minutes) that I'm in
  (posted, replied, @mentioned), that mention a client, topic or theme, that mention one of my Engage
  interests (Settings > Viva Engage), or that one of the 15 people I work with most started. They're
  stored as conversations with their community and why they're there; the rest of Engage is left
  alone. Threads I'm not in are FYI and never analysed for asks.
- **Topic Ask, notes and links:** each topic has an **Ask** tab (conversations answered about that topic,
  using its notes and links) and a **Notes & links** tab for my own notes (Markdown) and links, kept locally.
  Topics can be pinned to the sidebar and to Today.
- **Files in Ask:** attach Word, PowerPoint, Excel, PDF, text files or images (up to 15 MB; images 4 MB) to a
  question. Office files are read as text locally (no Office needed), PDFs with pypdf, images are shown to
  the model; the text stays with the conversation for follow-up questions.
- **Conversations:** one searchable list across channels (email, Teams, Viva Engage, meeting recaps).
  Open any conversation for a plain-English summary of what matters and the full exchange, with a link
  back to Outlook, Teams or Viva Engage.
- **Email drafts:** in any conversation, **Draft a reply** (or **Write an email** for a chat, post or recap):
  say what you want in a line, and your AI model writes the email from the conversation, in your voice, for you
  to edit. **Copy** it into Outlook, or, with **Email drafts** turned on in Settings, **Save to Outlook Drafts**:
  a reply lands in its own thread, ready to check and send. WorkStation never sends anything.
- **Teams replies:** **↩ Reply** on a Teams item in Asked of me (or **Reply in Teams** on a chat) has your AI model
  write your next message in that chat for you to edit. **Copy** it into Teams, or, with **Teams replies** turned on in
  Settings, **Post** it from WorkStation, to that chat only, with **Undo** for 10 minutes.
- **Schedule:** **⏰ Schedule** on a conversation, or on an item in Asked of me, offers two things.
  - **Remind me** brings it back on a day you pick, with a Windows notification and in **Due now** on Today. It
    suggests when from the conversation's own words ("after the holidays" said in December is your first working
    day of January, marked as assumed), found by the same analysis that finds what's asked of you: no extra AI call.
    Until then the conversation leaves Today's lists, unless someone writes again. Nothing goes to Microsoft 365.
  - **Block time** finds three free slots in your working hours from your calendar, sized by the analysis's rough
    estimate (15 minutes to 2 hours), and can show whether the colleague involved is free in each. **Copy proposal**
    copies a time to suggest; with **Book blocks on my Outlook calendar** turned on in Settings → Scheduling, **Book**
    puts one Busy "Focus time" event on your own calendar, with no one invited, and **Undo** takes it off for 10 minutes.
- **People:** who you deal with, which channel they actually use to reach you, and on what.
- **Ask:** chat with WorkStation. It answers from your local conversations, clients, topics and
  calendar first, and searches Microsoft 365 live (Copilot, Teams, mail) when it needs to. Progress
  streams as it works, answers link back to the conversations, and chats are saved. Read-only: it
  can't send, reply or change anything. Needs a model (Settings → AI model, or the `SAW_LLM_*` settings).
- **Search:** fast full-text search across conversations, AI summaries, meetings, files (by name or
  where they live, plus documents opened in my work browser), OneNote pages and people
  (`/` or Ctrl+K from anywhere). Phrases, OR and -exclude; filters for channel, period, client and topic.
- **Profile:** what WorkStation knows about you and your work: role, clients, people, how you work,
  preferences, expertise and writing style. It learns once a day (and works back through 90 days of
  history a week at a time) from your conversations, what you send, your calendar and the changes you
  make, and asks you to confirm each fact. You can also tell it things here or say "remember that…" in
  Ask. Only confirmed facts are used, by Ask and by conversation analysis. Work only: it's told never
  to record health, family or other personal attributes.
- **GitHub Copilot credits (optional):** premium requests used and left, the reset date, and whether
  your pace will last the month, in the sidebar and on Token burn. Only for people who use GitHub
  Copilot: setup has an optional step for it (or add it later on the Token burn card or in **Settings →
  Connection and accounts**). It needs a fine-grained token for the account with your Copilot seat, with
  Account permission **Plan: read-only** and nothing else; WorkStation's **Make a GitHub token** link opens
  GitHub with exactly that chosen, and WorkStation checks the token with GitHub before saving it (encrypted).
  `SAW_GITHUB_TOKEN` in `.env` still works. It reads the per-user quota the Copilot editors show
  (`api.github.com/copilot_internal/user`, undocumented, so it may change); the official billing
  API returns nothing for organisation-paid seats.
- **Cowork credits (optional):** your Microsoft 365 Copilot Cowork credits against the shared
  (group) allowance you draw from: **Me** vs **Group** used, what's left, the reset, the group's
  pace and your credits per day, as in Cowork's **… > Usage details**. In the sidebar and on
  Settings, reported by a small Edge extension (see Set up). Cowork's credit service only issues
  to Microsoft's own pre-approved apps (`AADSTS65002` for anything else, including the Logic App's
  HTTP with Microsoft Entra ID connector), so WorkStation can't ask for it. The extension asks from
  inside the Copilot page instead: when Cowork calls its back end, it makes the same `GET /v1/cost`
  and `/v1/cost/insights` calls Usage details makes, with the page's own request headers, at most
  every 10 minutes, and posts just the numbers to `127.0.0.1:8015`. If that hasn't run, it falls
  back to the group total Cowork caches in local storage. They update whenever Copilot is open in Edge.
- **New versions:** once a day WorkStation reads `latest.json` from the latest GitHub release of `SAW_UPDATES_REPO`
  (`loryanstrant/WorkStation`) and, when there's a newer one, says so in the sidebar with what's new on **About**
  (also **Check now**). `latest.json` (version, date, installer name/size/SHA-256, that version's changelog, the
  manifest and packs) is written by the release workflow (`desktop/release.py latest`).
- **Update now (desktop app):** when there's a newer version, WorkStation downloads from the release only the files
  that differ from its own (its `manifest.json` against the new version's): `files-from-<previous>.zip` when it's one
  version behind, `files.zip` (every file) otherwise. It checks every file's SHA-256 and gets them ready in
  `%LOCALAPPDATA%\WorkStation\app\updates`. **Update now** closes WorkStation, swaps the files in (the old ones kept
  until the new version is running) and reopens it; if the new version doesn't start, it puts the old files back and
  reopens on the old version, and that version is left to the installer. A version released as `full` always uses
  the installer. The manifest is trusted because it comes from the release over HTTPS; signing it is to come.
- **What's new after an update:** the first time WorkStation opens after an update, it shows the highlights of every
  version since the one the person had, from `saw/data/whats_new.md` (one to three benefit-first lines per version;
  use a numbered heading matching the release, as in the changelog), then the oath, with a fact from
  `saw/data/station_facts.txt`. The version they had is the one the installer replaced (it leaves
  `upgraded-from.txt` in the data folder), then WorkStation's own record. Fresh installs see nothing.
- Collection runs at your saved interval while the machine is on (15 minutes by default), and catches up after time away. **Settings → WorkStation → Collection → Refresh every** offers 15 minutes, 30 minutes, 1 hour, 2 hours or 4 hours, with **Save**. The saved value overrides `SAW_COLLECT_INTERVAL_MINUTES` without a restart; unsaved installations retain their environment default. The worker picks up changes within a minute when idle, finishes an active run normally and schedules from the last run's request time. **Run now** stays immediate. Individual source throttles, background history fetching and daily update checks are unchanged; a long collection interval can also delay a source whose own throttle has elapsed.
- **GitHub Copilot** uses the official Copilot SDK in empty mode, with no built-in tools. Ask supplies its own
  lookups. Automatic analysis and manual requests use the selected model and count towards the Copilot plan.
  An unavailable model or exhausted allowance never redirects work to Azure.
- **ChatGPT** uses OpenAI’s [sign-in for local open-source apps](https://developers.openai.com/siwc/token-sharing-open-source/sign-in)
  and the account’s own model list. A one-time loopback listener handles the browser callback. The API and collector
  share the protected login and serialise token refresh. Requests go to the public Responses API with streaming on
  and storage off. WorkStation accepts only completed responses, including Ask’s tool calls.
- **Claude Code** runs the person's own, unmodified `claude` in print mode for each request: an empty temporary
  folder, built-in tools off, safe mode and strict MCP settings (so hooks, plugins and MCP servers stay out), and no
  session saved. The prompt goes in on standard input. For Ask, the model names one of WorkStation's read-only lookups
  at a time in a JSON reply, and WorkStation runs it. Two requests run at once at most, and one that takes too long is
  stopped with everything it started. WorkStation keeps no Claude sign-in; it only reads `claude auth status`.
- **Claude API** uses Anthropic's Python SDK with only the saved key and Anthropic's own address: `ANTHROPIC_*`
  variables and Anthropic sign-in files on the PC are ignored. Models come from the key's own list. Ask gives Claude
  WorkStation's lookups as tools, sends images as they are, and returns Claude's replies unchanged between lookups. The
  tools and instructions are cached between lookups. A busy service is waited for and tried again as for Azure
  (`saw/claude_api.py`).
- **Azure AI model costs:** work nobody is waiting for (reading conversations, the follow-up check, learning about you and
  topic suggestions, during a collection run) is sent on Azure's **Flex** tier, which costs half as much for the same
  model and answers a little later when Azure is busy. If Flex is busy, takes over 10 minutes, or isn't offered for the
  model, the same request goes again on the default tier. Anything you click (Ask, drafts, Prep me, Start my day, Check
  what I've done, Find topics now, Learn now) stays on the default tier. `SAW_LLM_FLEX=false` turns Flex off.
  When the AI model is busy, WorkStation tries up to three more times, never sooner than Azure asks: for up to 90 seconds
  when you're waiting, or ten minutes in the background (`saw/llm_call.py`). Ask shows the wait, and has **Try again** if
  there's still no answer.
  Calls and tokens are counted per task and day (`saw/llm_usage.py`; counts only, kept 14 days in `sync_state`
  `llm.usage`, never sent anywhere), shown by `GET /api/llm/usage` and `scripts/collect-diagnostics.ps1`.

## Does it run all the time?

No service is installed. WorkStation is an ordinary app in the tray: while it runs, it collects at your saved interval (15 minutes by default)
(it calls your Logic App, which relays to Microsoft 365, or Microsoft Graph if you signed in directly). Closing its window leaves it running; **Quit** in the
tray stops it. **Start when I sign in** (in the tray menu, or ticked in the installer) starts it quietly at
sign-in. When it isn't running, nothing is collected and the Logic App does nothing; it has no schedule of its own.

A slow Logic App run can miss its HTTP response window even when the underlying Teams action answers. If the
proxy returns HTTP 504 while WorkStation is listing chats, WorkStation briefly waits and retries that read once.
If it fails again, the Teams step is reported as failed and the other sources can still collect. The retry
does not replay a message, draft or calendar change.

When collection stops working while it runs (most often because the Logic App's Microsoft 365 connections need signing
in again, after a password change), a red banner at the top of every page says since when and how to fix it, with
**Check again**, and the tray says so once (`saw/connection_health.py`: two sign-in failures in a row, or three other
failures with nothing working for an hour).

If a page is open when WorkStation stops or restarts, the page says so, keeps what it had loaded, and catches up by itself
once WorkStation is back. A change that gets no answer is never sent twice: the page says it may not have gone through,
and shows the list again as it really is.

## Backup and restore

Off until turned on (`saw/backup.py`, `api/backup.py`). The worker makes one backup a day, catching up after the PC was
off; a failed one is tried again after three hours. A backup and a collection don't run at the same time.

- **Where:** `WorkStation backups\<random id>\` in the folder you choose. Turning backup on makes a new subfolder,
  so PCs sharing a folder don't remove each other's backups.
- **What:** every table, read in one consistent snapshot, except people's photos and organisation icons. From
  WorkStation's own settings only a named list of portable ones is taken, and anything it had encrypted is dropped,
  so sign-ins and keys stay behind.
- **Files:** each backup is an index plus blocks of up to 4 MB named by a keyed hash. A block that's already there
  isn't written again, and the index is written last, so an interrupted run leaves earlier backups whole. Everything is
  encrypted with AES-256-GCM; the key file holds the data key, wrapped by your passphrase (scrypt).
- **Kept:** all of today's, the latest from each of the last 30 days backed up, and one a month for a year. Only the
  subfolder in use is tidied.
- **Restore:** every block is read and checked first, then the data is replaced in one transaction, so a failure leaves
  things as they were. The restored PC has backup off until you turn it on. A backup from an older version works; one
  from a newer version is refused.

## Upgrade, uninstall, where things are

- **Upgrade**: when the menu says a version is ready, choose **Update now** (or run the newer `Setup.exe`, which always works). Either way WorkStation quits first; your data, settings, keys and connections are kept, so there's no setup to redo ([Installing WorkStation](install.md#5-updating) covers the rare update that needs more).
- **Uninstall**: **Settings → Apps → WorkStation**. Your data stays in `%LOCALAPPDATA%\WorkStation\app`
  (delete that folder to remove it), and the Logic App stays in Azure (delete its resource group).
- **Data**: `%LOCALAPPDATA%\WorkStation\app` holds the database (Postgres 16, bundled, listening on
  127.0.0.1:15440 only; if Windows has reserved that port or another app is using it, the next free one up to 15459,
  remembered in `pg.port`), `config\` and logs. The portal is <http://127.0.0.1:8015>. **Open app folder** in the
  tray goes there. Only one copy runs at a time; starting it again opens the window.
- **Command line**: `WorkStation.exe --background` starts it without a window; `--quit` stops it.

## Copilot Cowork credits (optional Edge extension)

WorkStation keeps its Edge extension up to date in `%LOCALAPPDATA%\WorkStation\app\extension`. **Set up the Edge
extension** (tray menu) copies that folder's path and opens Edge's Extensions page: turn on **Developer mode**,
choose **Load unpacked** and paste the path. Edge only installs extensions from outside its store by IT policy,
so those clicks stay manual; new versions arrive with WorkStation and take effect when Edge restarts (or **Reload**
on it). Then open Cowork (<https://copilot.cloud.microsoft/cowork>) on the days you use it; the numbers show
in Settings within a minute.

## Data handling, in detail

- Everything at rest is in the Postgres volume on your machine. Ports bind to `127.0.0.1` only.
- Azure only relays: the Logic App stores no content (run history inputs/outputs are secured) and
  the model receives conversation text for analysis.
- Excluded before storage: security-classified mail (`[SEC=...]`), configured domains and
  addresses (in mail and Teams chats), personal conversations, and automated mail bodies. Personal
  calendar blocks are kept only as "Private appointment". Obvious secrets (`password: ...`) are redacted.
- Personal contacts: people from your personal life who reach you at work (say, family on their own
  work accounts). Press **Personal** on a conversation, or add them under **Settings → Personal
  contacts** (or `personal_addresses` in `config/exclusions.yaml`). Conversations only with them are
  deleted and never collected again. The rules are re-applied to stored data at every start-up.
- What WorkStation learns about you (Profile) is stored locally like everything else; the model only sees it
  in prompts.
- Name crimes only re-read what's already stored. The only extra outbound call is a daily GET of
  the public dictionary at <https://www.letmecorrectthatforyou.com> (bundled copy as fallback).
- The Edge extension sends only Cowork credit numbers (yours, the group's, its name and limit, the
  reset date, per-day credits, tenant ID) to WorkStation on this machine (`127.0.0.1`, port 8015). Its only calls to Microsoft are the
  two read-only usage requests Cowork's own Usage details makes, from inside the page; the request
  headers never leave the page and it reads no content.
- WorkStation is read-only in Microsoft 365, with three exceptions you turn on yourself: the proxy client refuses any tool
  that sends, creates, changes or deletes (`saw/mcp.py`), whatever a connector offers, and REST connectors are always
  GET. The exceptions, each off by default in Settings and only on your click:
  - **Email drafts:** **Save to Outlook Drafts** on an email WorkStation wrote for you creates that draft through the
    Work IQ Mail connector, using only the draft tools and never sending (`McpClient.draft`).
  - **Teams replies:** **Post** on a reply WorkStation wrote, after you've read and edited it, posts exactly that text,
    as you, in the chat it answers, and nowhere else (`McpClient.post_chat`, which builds its own arguments: no
    mentions, cards or attachments). **Undo** deletes it again for 10 minutes (`unpost_chat`, only a message
    WorkStation posted). Nothing is ever posted by itself.
  - **Calendar blocks:** **Book** on a free slot WorkStation found creates one event on your own calendar through the
    Work IQ Calendar connector: no attendees, no online meeting, "Focus time" unless you ask for more
    (`McpClient.block_event`, which builds its own arguments). **Undo** (10 minutes) and **Delete block** take it off
    again (`unblock_event`), only while no one has been added and it hasn't been changed in Outlook. The connector
    can't mark it private, so its title is plain by default. Tool names are read from the connector (`tools/list`);
    if it has no calendar tools, booking says so.

  Each one is listed in Done for you.
- Browser history is read only for the Edge profiles you tick (read in place), and stays in the
  local database like everything else.
- With a GitHub token set (Settings, or `SAW_GITHUB_TOKEN`), each run makes one GET to `api.github.com` for your Copilot quota.
  Nothing is sent to GitHub.
- The update check downloads `latest.json` from the latest GitHub release once a day (a plain HTTPS download from
  `github.com`, like any browser); Update now downloads a new version's files from the same release. Nothing about you
  or your WorkStation is sent; GitHub sees an ordinary download.
- Once a day WorkStation sends usage counts and a random installation ID, never names or content, to
  `https://stats.strant.com/api/t`, unless it's turned off in **Settings → Privacy**. [PRIVACY.md](../PRIVACY.md) lists
  exactly what it holds, and **About → Usage summary** shows the last one sent and the one that would go next. The
  counting (`saw/telemetry.py`) happens on this PC: a page counts by its name (a topic's page is `topic`, whichever
  topic), a feature by the API call that does it, and how many of the last 7 days WorkStation was opened is worked out
  here. The installation ID is stored in the existing database under `sync_state` key `telemetry.installation`,
  separately from rolling counts and the daily retry ID. It links reports across days and survives updates and restarts.
  Reporting off deletes pending counts and reports, sends nothing, and retains this ID locally; reporting back on reuses
  it without backfilling partly-off days. A new database gets a new ID; copying or restoring a database copies its ID.
  Summaries are retained by the receiver for 400 days; this change adds no permanent installation register.
- The proxy URL and the Microsoft sign-in token both grant mailbox access: the app keeps them encrypted. `.env` and
  `config/*.yaml` are gitignored. Never commit them.

## Known limits

- Collection only runs while the machine is on.
- History backfill finds older Teams chats through message search, which only reaches back as far
  as your chat retention policy allows. Chats already in your 50 most recent are fetched in full.
- Meeting recaps are only available for meetings you organised (delegated access).
- The Work IQ connectors are in preview, and their connections need re-authorising when your sign-in
  expires.
