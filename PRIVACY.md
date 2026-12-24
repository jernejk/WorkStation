# Privacy

WorkStation is a personal work assistant that runs on your own Windows PC. This page says what it reads, where that
goes, and the one thing it sends to its author. It applies to WorkStation as released on
[GitHub](https://github.com/loryanstrant/WorkStation/releases).

## In short

- Everything WorkStation collects is stored **on your PC**, in a database only your PC can reach. If you turn on
  daily backup, an **encrypted** copy is also saved in a folder you choose.
- It reads your Microsoft 365 work **as you**, through a Logic App in **your own** Azure subscription, and analyses it
  with the AI provider you choose. Check your organisation allows that provider to process work content.
- It can't change anything in Microsoft 365, apart from three things you turn on yourself and use by clicking: saving
  an email draft, posting a Teams reply you've read, and booking a block of time on your own calendar with no one
  invited (and taking it off again).
- Once a day it sends its author **usage counts and a random installation ID**, never names or content. The ID links
  reports across days and survives updates. Reporting is on unless you turn it off in **Settings → Privacy**.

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

## Backup and restore

Daily backup is **off** until you turn it on, in setup or **Settings → Backup**.

- **What goes in:** what WorkStation has collected and what you've added. That includes mail, Teams chats, Viva Engage
  threads, meetings and recaps, the files list, tasks, browsing history from your work Edge profiles, Copilot session
  titles, Ask conversations and their attachments, notes, your Profile, clients and topics, your settings, and your
  name, job title and work email address. Each backup also records the PC's name, the time and WorkStation's version.
- **What's left out:** every sign-in and key (the Logic App address, AI keys and tokens, Azure, ChatGPT and GitHub
  sign-ins), your Edge profile choice, people's photos and organisations' icons (they're fetched again), and the usage
  summary's installation ID.
- **Encryption:** it's encrypted on your PC before it's written to the folder (AES-256-GCM, with a key protected by
  your recovery passphrase through scrypt). File names don't say what's in them. Someone who can see the folder can
  still see how many files there are, how big they are and when they changed. WorkStation doesn't store your
  passphrase, and nobody can recover it for you. To make the daily backup it keeps the data key on your PC, encrypted
  for your Windows account.
- **Where it goes:** a folder named **WorkStation backups** inside the folder you choose. If OneDrive or Google Drive
  for desktop syncs that folder, that app uploads the files to your account there. WorkStation doesn't sign in to
  either, and can't confirm the upload. On a work PC, check your organisation allows a copy of work data in that
  place, especially a personal cloud drive.
- **How long it's kept:** the last 30 daily backups, and one a month for up to a year. Older ones are removed. If you
  turn backup off and on again, or restore and turn it on, a new set starts and the earlier set is left as it is.
- **Deleting it:** turn daily backup off, then delete the **WorkStation backups** folder. OneDrive and Google Drive keep
  deleted files in their recycle bin or trash for a while, so empty that too if you want them gone now. Turning backup
  off, or uninstalling WorkStation, doesn't delete them.

## Where your data goes

- **Your Logic App** (your Azure subscription) relays requests for your Microsoft 365 data, and the answers, under
  your own sign-in. It stores no content; its run history inputs and outputs are secured.
- **Your AI provider** receives conversation and file content, questions, attachments and relevant context from your
  Profile and searches, including during automatic analysis. Azure AI Foundry is the default. If you choose
  **GitHub Copilot**, GitHub processes those prompts under your Copilot plan and model policies. Its SDK downloads
  a runtime on first use and runs each request in a temporary folder. Only Ask has access to WorkStation lookups.
  The Copilot Requests token is encrypted for your Windows account, separately from the optional credits token.
  Saving another provider removes the Copilot Requests token from WorkStation. You can revoke it in GitHub.
- **ChatGPT**, if selected, receives the same work content through OpenAI’s Responses API using your authorised
  plan. WorkStation requests no response storage (`store: false`). Your plan’s data policies apply. Sign-in shares
  a random identifier for this installation with OpenAI and returns basic account details and tokens. WorkStation
  encrypts these for your Windows account. Changing providers leaves the sign-in available. Choose **ChatGPT →
  Sign out** to remove tokens and request revocation. A local registration identifier and account reference remain
  so you can sign in again. WorkStation has no access to your ChatGPT conversations.
- **Microsoft 365** only receives what you ask for: an email draft saved to Outlook Drafts, a Teams reply you
  posted (and its Undo), or a block of time booked on your own calendar with no one invited (and its Undo or
  deletion). Each is off until you turn it on in Settings, and only happens when you click. WorkStation never sends
  email or invitations.
- **Colleagues' free/busy:** while you choose a time for Block time, WorkStation reads whether the colleagues you've
  picked are free, busy or away (Microsoft 365's free/busy, the status only). It's kept in memory for two minutes and
  never stored or logged; people outside your organisation aren't looked up. Turn it off in Settings → Scheduling.
- **Reminders** you set stay in WorkStation's database on this PC; nothing about them leaves it.
- **GitHub** (github.com) serves the latest release's latest.json once a day, and a new version's files when you
  update: ordinary downloads that send nothing about you.
- **GitHub** (api.github.com) gets one request for your Copilot quota per collection, only if you add a GitHub token
  for GitHub Copilot credits.
- **letmecorrectthatforyou.com** serves its public dictionary of product names once a day, for Name crimes. Nothing
  is sent.
- **WorkStation's author** (stats.strant.com) receives the daily usage summary below, to see which
  features are used and whether WorkStation is working, so it can be improved.

The optional Edge extension only talks to WorkStation on your PC. It passes on credit numbers and the titles, times
and progress summaries of your Copilot sessions, never your prompts or Copilot's answers.

## The daily usage summary

Once a day, WorkStation sends a summary of each day it ran (a UTC day) to `https://stats.strant.com/api/t`. It holds:

- WorkStation's version and the Windows version
- whether it was open that day, whether that was a weekday, and roughly how long it was open (in bands such as
  "1 to 4 hours")
- on how many of the last 7 days it was used, counted on your PC
- how many times each page was opened and each feature used (for example, drafts written, Teams replies posted,
  questions asked). A page counts by its name: a topic's page is "topic", whichever topic.
- how many collection runs succeeded, partly succeeded or failed
- the AI model's name, only if it's one WorkStation sets up (for example `gpt-5-mini`; any other, including a
  deployment you named yourself, is sent as "other"), and whether WorkStation set it up or you brought your own

The summary also carries a **random installation ID**, stored in WorkStation's database on your PC. The same ID is
reused across days, restarts and ordinary app updates, so the author can recognise reports from the same saved
installation. It is not derived from your name, account or hardware. A new database gets a new ID; copying or
restoring a database also copies or restores the ID, so this counts saved installations, not verified people or PCs.
A WorkStation backup (above) doesn't include the ID, so restoring one doesn't carry it over.
Each summary still has a separate new random **daily report ID**, reused only for retries so the day is not counted twice.

The summary never holds your name, email address, organisation, clients, topics, people, file names or message content.
Reports with the installation ID are linkable across days: these are not unlinked anonymous daily reports. The receiver
doesn't store IP addresses or user agents, and keeps summaries, including their installation IDs, for 400 days. This
change does not add a separate permanent installation register.

**Turning it off:**

- **In WorkStation:** **Settings → Privacy**, at any time. What's been counted is deleted, nothing more is sent, and if
  you turn it back on, no day it was off for (even partly) is ever sent. An existing installation ID stays on your PC
  and is reused if reporting is turned back on; turning reporting off does not delete summaries already received.
- **Installing for others:** run the installer with `/TELEMETRY=off` (for example with `/SILENT`).

**About** shows exactly what was last sent, and what would be sent next.

## Your choices

- Exclusions, personal contacts and Viva Engage interests are in **Settings**.
- **Settings → History** controls how far back WorkStation reads.
- Each optional source (browser history, Edge extension, GitHub token) can be left out or removed.
- To remove WorkStation completely, uninstall it, delete `%LOCALAPPDATA%\WorkStation`, delete its resource groups
  in Azure, and delete any **WorkStation backups** folder.

## Changes and contact

Changes to this policy are listed in [CHANGELOG.md](CHANGELOG.md). Questions: open an issue on
[GitHub](https://github.com/loryanstrant/WorkStation/issues), or for anything sensitive, follow
[SECURITY.md](SECURITY.md).
