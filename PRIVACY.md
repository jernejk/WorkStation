# Privacy

WorkStation is a personal work assistant that runs on your own Windows PC. This page says what it reads, where that
goes, and the one thing it sends to its author. It applies to WorkStation as released on
[GitHub](https://github.com/loryanstrant/WorkStation/releases).

## In short

- Everything WorkStation collects is stored **on your PC**, in a database only your PC can reach.
- It reads your Microsoft 365 work **as you**, through a Logic App in **your own** Azure subscription, and analyses it
  with an AI model in **your own** subscription. Neither keeps what passes through.
- It can't change anything in Microsoft 365, apart from two things you turn on yourself and use by clicking: saving an
  email draft, and posting a Teams reply you've read.
- Once a day it sends its author an **anonymous usage summary**: counts, never content. It's on unless you turn it
  off, in **Settings → Privacy**.

## What WorkStation reads, and where it's kept

WorkStation collects your mail, Teams chats, calendar, Copilot meeting recaps, files, Planner and To Do tasks,
OneNote pages, Viva Engage threads and directory details for the people you work with. Your work Edge profile's
history, your Copilot sessions and your Cowork and GitHub Copilot credits are optional, and only read if you set them
up.

All of it is stored in a Postgres database in `%LOCALAPPDATA%\WorkStation\app` on your PC. The database and
WorkStation's window only listen on `127.0.0.1`, so nothing else on your network can reach them. Keys and
connection details are encrypted for your Windows account (DPAPI).

Before anything is stored, WorkStation leaves out:

- security-classified mail
- domains and addresses you exclude
- conversations with people you mark as personal
- the bodies of automated mail

It also redacts obvious secrets. Personal calendar entries are kept only as "Private appointment". Uninstalling leaves
the data folder in place: delete it to remove everything.

## Where your data goes

- **Your Logic App** (your Azure subscription) relays requests for your Microsoft 365 data, and the answers, under
  your own sign-in. It stores no content; its run history inputs and outputs are secured.
- **Your AI model** (Azure AI Foundry, your subscription) receives text from your conversations, files and
  questions, to summarise them, find what's asked of you, answer Ask and write drafts.
- **Microsoft 365** only receives what you ask for: an email draft saved to Outlook Drafts, or a Teams reply you
  posted (and its Undo). Both are off until you turn them on in Settings, and only happen when you click. WorkStation
  never sends email.
- **GitHub** (github.com) serves the latest release's latest.json once a day, and a new version's files when you
  update: ordinary downloads that send nothing about you.
- **GitHub** (api.github.com) gets one request for your Copilot quota per collection, only if you add a GitHub token
  for GitHub Copilot credits.
- **letmecorrectthatforyou.com** serves its public dictionary of product names once a day, for Name crimes. Nothing
  is sent.
- **WorkStation's author** (stats.strant.com) receives the anonymous daily usage summary below, to see which
  features are used and whether WorkStation is working, so it can be improved.

The optional Edge extension only talks to WorkStation on your PC. It passes on credit numbers and the titles, times
and progress summaries of your Copilot sessions, never your prompts or Copilot's answers.

## The anonymous usage summary

Once a day, WorkStation sends a summary of each day it ran (a UTC day) to `https://stats.strant.com/api/t`. It holds:

- WorkStation's version, whether it's the Windows app or Docker, and the Windows version
- whether it was open that day, whether that was a weekday, and roughly how long it was open (in bands such as
  "1 to 4 hours")
- on how many of the last 7 days it was used, counted on your PC
- how many times each page was opened and each feature used (for example, drafts written, Teams replies posted,
  questions asked). A page counts by its name: a topic's page is "topic", whichever topic.
- how many collection runs succeeded, partly succeeded or failed
- the AI model's name, only if it's one WorkStation sets up (for example `gpt-5-mini`; any other, including a
  deployment you named yourself, is sent as "other"), and whether WorkStation set it up or you brought your own

It never holds your name, email address, organisation, clients, topics, people, file names, message content, IP
address or any identifier. Each summary carries a new random ID, used only so a retried send isn't counted twice, so
one day's summary can't be linked to another's. The receiver doesn't store IP addresses or user agents, and keeps
summaries for 400 days.

**Turning it off:**

- **In WorkStation:** **Settings → Privacy**, at any time. What's been counted is deleted, nothing more is sent, and if
  you turn it back on, no day it was off for (even partly) is ever sent.
- **Installing for others:** run the installer with `/TELEMETRY=off` (for example with `/SILENT`).
- **For Docker:** set `SAW_TELEMETRY=false`.

**About** shows exactly what was last sent, and what would be sent next.

## Your choices

- Exclusions, personal contacts and Viva Engage interests are in **Settings**.
- **Settings → History** controls how far back WorkStation reads.
- Each optional source (browser history, Edge extension, GitHub token) can be left out or removed.
- To remove WorkStation completely, uninstall it, delete `%LOCALAPPDATA%\WorkStation`, and delete its resource groups
  in Azure.

## Changes and contact

Changes to this policy are listed in [CHANGELOG.md](CHANGELOG.md). Questions: open an issue on
[GitHub](https://github.com/loryanstrant/WorkStation/issues), or for anything sensitive, follow
[SECURITY.md](SECURITY.md).
