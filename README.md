<p align="center">
  <img src="frontend/public/app-logo.svg" alt="" width="96">
</p>

<h1 align="center">WorkStation</h1>

<p align="center"><b>Your work, in one place, without having to ask.</b></p>

<p align="center">
  <a href="https://github.com/loryanstrant/WorkStation/releases/latest">Download</a> ·
  <a href="docs/install.md">Install guide</a> ·
  <a href="docs/getting-started.md">Getting started</a> ·
  <a href="docs/outlook-sign-in.md">Connecting Microsoft 365</a> ·
  <a href="PRIVACY.md">Privacy</a>
</p>

WorkStation is a personal work assistant for Microsoft 365 that runs on your own Windows PC. It brings your email,
Teams chats, meetings and documents together by client and topic, works out what matters, and gives it back to you in
one consistent shape every day, however each person and project happens to work.

https://github.com/user-attachments/assets/a0807ff4-3cf2-4281-b92b-2fbcf4a1f602

<!-- The 50-second teaser (docs/media/WorkStation-teaser.mp4), uploaded to GitHub so it plays here: GitHub only plays
videos it hosts itself. To change it, drop the new file into a GitHub comment box and paste the address it gives. -->

## Why

Every client, colleague and project works differently. One team makes decisions in a Teams chat, another by email, a
third in a meeting recap nobody reads, and the documents live somewhere else again. Keeping track of it all is a job in
itself. WorkStation does that joining-up for you.

- **Less hunting, more doing.** No more trawling the inbox, chats and folders to work out where something is up to.
- **Consistency in a world that isn't.** Every client and topic looks the same in WorkStation, however it's run.
- **Less to hold in your head.** Fewer context switches, less remembering, fewer dropped balls.
- **Prepared for every meeting.** The open threads for each meeting are right there beside it.
- **Back up to speed fast.** After leave, travel or a day on site, see what happened and what's waiting.

It started as a tool I built for myself. Colleagues now run their own copies, and it keeps evolving with their
feedback.

## What it does

Open any feature to see what it does, the problem it solves, and how it looks.

<details>
<summary><b>Today: a calm start to the day</b></summary>

A greeting and the headline numbers: what needs you, what's been asked of you, what you're waiting on, and how many
meetings are left. **Start my day** lists the day's meetings in order, with the one to prepare for first, and what's
waiting on you. **Wrap up my day** starts with what you got done, sorts what came in into still needs you, can wait and
can ignore, and gives a short list for first thing tomorrow. Every item is one line, with a coloured edge for its
status, and **Customise** arranges the page your way.

*The problem it solves:* starting every day by trawling the inbox, Teams and calendar to work out what matters first,
and ending it unsure what's still open.

<img src="docs/images/features/today.png" alt="Today, with Start my day" width="900">
</details>

<details>
<summary><b>Meeting prep: a brief for any meeting</b></summary>

**Prep me**, on any meeting, gives a two-minute brief: what the meeting needs to achieve, what to do before it starts,
talking points, open loops and who owns them, and the documents and notes to have open. It's built from the
invitation, recent conversations with each attendee, the topic's open loops and decisions, earlier meetings in the
series and related documents.

*The problem it solves:* back-to-back meetings leave no time to reread what happened last time.

<img src="docs/images/features/meeting-prep.png" alt="A meeting brief from Prep me" width="900">
</details>

<details>
<summary><b>Asked of me: every ask and promise in one list</b></summary>

Every request and promise WorkStation has picked out of your email, chats and meetings, alongside your Planner and To
Do tasks, with due dates and overdue ones first. Tabs for what's asked of you, what you said you'd do, and what you're
waiting on others for, grouped by due date, client or person.

The lists also tidy themselves. Promises that were only for the moment ("I'll be there in two minutes") expire, the
same job said twice shows once, and overdue items ask whether they're still needed. With an AI model, WorkStation
reads what happened afterwards and suggests items that look done, with the messages it went on, for you to review.
Nothing leaves a list until you say so, and **Done for you** lists everything cleared, with Undo.

*The problem it solves:* requests arrive by email, in Teams, in meetings and in Planner, the ones buried in
conversations never make it onto a to-do list, and lists fill up with things that are already done.

<img src="docs/images/features/asked-of-me.png" alt="Asked of me, with suggestions of what looks done" width="900">
</details>

<details>
<summary><b>Start in Copilot: hand an ask to Copilot</b></summary>

When an ask is something Copilot could help with, it gets a ✨ Copilot Chat or Cowork chip. **Start in Copilot**
writes a ready-made prompt from the ask, who asked and by when, the client and topic, the conversation and the
documents that go with it. Edit it, then copy it and open Copilot Chat or Cowork in one click. WorkStation never sends
anything itself.

*The problem it solves:* turning a request into a good Copilot prompt means gathering all the context by hand first.

<img src="docs/images/features/start-in-copilot.png" alt="A Start in Copilot prompt" width="900">
</details>

<details>
<summary><b>Drafts and replies, written for you to edit</b></summary>

**Draft a reply** on any conversation, or **↩ Reply** on a Teams ask: say what you want in a line, and your AI model
writes it in your voice, from the conversation, leaving anything it doesn't know in [brackets]. Copy it, save an
email to Outlook Drafts, or post a Teams reply from WorkStation after you've read it, with Undo for 10 minutes. Saving
and posting are off until you turn them on, and nothing is ever sent by itself.

*The problem it solves:* the replies you owe pile up, and each one means rereading the thread before you can write.

<img src="docs/images/features/email-draft.png" alt="An email reply drafted for you to edit" width="900">

<img src="docs/images/features/teams-reply.png" alt="A Teams reply drafted for you to edit" width="900">
</details>

<details>
<summary><b>Schedule: remind me later, or block the time to do it</b></summary>

**⏰ Schedule** on a conversation, or on an item in Asked of me. **Remind me** brings it back on the day you choose,
with a Windows notification and in **Due now** on Today; it suggests the day from the conversation's own words ("let's
grab a coffee after the holidays" becomes your first working day of January), and nothing goes to Microsoft 365.
**Block time** finds free slots in your working hours, sized by a rough estimate, and shows whether the colleague
involved is free. **Copy proposal** copies a time to suggest; with booking turned on in Settings → Scheduling, **Book**
puts one Busy "Focus time" event on your own calendar, with no one invited, and Undo for 10 minutes.

*The problem it solves:* "let's catch up after the holidays" and "can you look at this before Friday" are easy to agree
to and easy to lose: there's no date to remind you, and no time set aside to do it.

<img src="docs/images/features/schedule-remind.png" alt="Remind me, with a date suggested from the conversation" width="600">

<img src="docs/images/features/schedule-block.png" alt="Block time, with free slots and a colleague's availability" width="900">
</details>

<details>
<summary><b>Clients and topics, not inboxes</b></summary>

Work is organised by client (who it's for) and topic (what it's about): engagements, opportunities, events, internal
work, and themes that cut across clients. Each topic page shows the open loops, what needs attention, upcoming
meetings (with Prep me), the latest documents and decisions, with tabs for the detail, its Copilot sessions, your own
notes and links, and an Ask tab that answers about that topic only. WorkStation suggests new topics when work keeps
coming up.

*The problem it solves:* not everything is a project, and email and Teams are organised by date, not by the work.

<img src="docs/images/features/topic.png" alt="A topic page" width="900">
</details>

<details>
<summary><b>Files: every document, in the right place</b></summary>

Every document in one place, newest activity first: ones you've opened in your work browser, filed in your client
folders, shared in email and Teams, found for a topic, and your OneNote pages. Each file's client and topic is checked
against the file itself: its name, where it lives in SharePoint or OneDrive, and the conversations it was shared in.

*The problem it solves:* client documents are spread across SharePoint sites, OneDrive and email attachments, and a
search turns up lookalikes from other clients.

<img src="docs/images/features/files.png" alt="Files" width="900">
</details>

<details>
<summary><b>Conversations, summarised in plain English</b></summary>

One list across email, Teams chats, Viva Engage and meeting recaps, grouped by week, with quick filters for what needs
you, what you're waiting on and what's just FYI, and a reading pane. Each conversation is summarised: what it's about,
what's asked of you, what's been promised and what was decided, with a link back to Outlook, Teams or Viva Engage.

*The problem it solves:* the same piece of work is split across channels, and long threads take time to reread.

<img src="docs/images/features/conversations.png" alt="Conversations with the reading pane" width="900">
</details>

<details>
<summary><b>Viva Engage, filtered for you</b></summary>

The Engage threads that matter to you, from your Following feed and across the whole network: ones you're in, ones
about your clients and topics, ones on subjects you follow, and ones started by the people you work with most. Each
shows its community and why it's there. Everything else on Engage is left alone.

*The problem it solves:* Engage is a firehose, and the posts that matter to your work get lost.

<img src="docs/images/features/viva-engage.png" alt="Viva Engage threads" width="900">
</details>

<details>
<summary><b>Search across everything</b></summary>

Fast search across conversations, AI summaries, meetings, files (including documents you've had open), OneNote pages,
your Copilot sessions and people, with phrases, OR and exclusions, and filters for channel, period, client and topic.
Press <kbd>/</kbd> from anywhere to start.

*The problem it solves:* Outlook, Teams, OneNote and SharePoint each search separately, and none of them knows about
your clients and topics.

<img src="docs/images/features/search.png" alt="Search results" width="900">
</details>

<details>
<summary><b>Ask: a conversation with your work</b></summary>

Ask things like "What needs me today?" or "Where is this project up to?". WorkStation answers from your
conversations, topics and calendar first, then searches Microsoft 365 live when it needs to, shows what it looked at
and links back to the source. Attach Word, PowerPoint, Excel, PDF files or images to a question. It's read-only: it
can't send or change anything.

*The problem it solves:* simple questions about your own work otherwise need several searches and a lot of reading.

<img src="docs/images/features/ask.png" alt="Ask, answering a question" width="900">
</details>

<details>
<summary><b>Your Copilot sessions, matched to your work</b></summary>

Your Microsoft 365 Copilot Chat conversations and Cowork tasks, matched to clients and topics like everything else:
week by week, Chat or Cowork, how many were for client work, and which topics you use Copilot for most. Titles and
Cowork's progress summaries only, never your prompts or the answers.

*The problem it solves:* Copilot keeps sessions in one long list by date, with nothing to say which piece of work each
was for.

<img src="docs/images/features/copilot.png" alt="Copilot sessions" width="900">
</details>

<details>
<summary><b>Profile: it learns how you work</b></summary>

WorkStation builds up what it knows about you: your role, clients, the people you work with, how you work, your
preferences, expertise and writing style. It proposes one fact at a time for you to confirm, correct or reject, and
only uses the facts you've confirmed. Work only, never personal attributes.

*The problem it solves:* a generic assistant doesn't know you. This one gets better at helping you over time.

<img src="docs/images/features/profile.png" alt="Profile" width="900">
</details>

<details>
<summary><b>People, as they really work</b></summary>

Who you deal with, as an orbit around you (the closer, the more you talk) or as a table, with their directory photos.
Hover anyone for their role, team and manager, which channel they actually use to reach you, and what you're working
on together.

*The problem it solves:* knowing whether to email or message someone, who they work for, and what you have on
together.

<img src="docs/images/features/people.png" alt="People, as an orbit" width="900">
</details>

<details>
<summary><b>Your work patterns</b></summary>

Where your time goes over the last week, 4 weeks or 12 weeks: meeting hours by client and topic, focus time,
after-hours work, how quickly you reply and to whom, your typical day and a weekday-by-hour heatmap, each against the
previous period. **Things on my plate** charts what was added to your lists and what was cleared each day.

*The problem it solves:* there's no simple view of whether your week matches your priorities, client by client.

<img src="docs/images/features/work-patterns.png" alt="My work patterns" width="900">
</details>

<details>
<summary><b>Token burn: usage at a glance</b></summary>

Your GitHub Copilot premium requests, your Copilot Cowork credits (your own use and the shared allowance), and this
month's Azure cost against your subscription's credit, each with the daily pace and when it will run out.

*The problem it solves:* there's no simple way to see how much AI capacity and Azure credit you've used until it's
gone.

<img src="docs/images/features/token-burn.png" alt="Token burn" width="900">
</details>

<details>
<summary><b>Name crimes</b></summary>

A light-hearted tally of product names written wrong in your email, chats, meetings and files (CoPilot, Co-Work,
Agent365 and friends), checked against a public dictionary, with the most abused products, who did it, a most-wanted
list and each person's rap sheet. Your own content and automated mail don't count.

*The problem it solves:* none, really. But it's a gentle nudge to get product names right in customer-facing work.

<img src="docs/images/features/name-crimes.png" alt="Name crimes" width="900">
</details>

<details>
<summary><b>Install it in minutes, and stay up to date</b></summary>

One installer, no admin rights, with its own database. A setup wizard connects Microsoft 365 the way you choose (sign in
with Microsoft, or a small Logic App it deploys in your Azure subscription) and lets you choose an AI provider. Once a day WorkStation checks for a new
version and gets it ready in the background; it installs in about a minute, without the installer, and shows what's
new. It keeps managed Azure models up to date, too.

*The problem it solves:* a useful tool is no use to anyone if it takes a developer to set it up and keep it current.

<img src="docs/images/features/about-updates.png" alt="About: version and updates" width="900">
</details>

<details>
<summary><b>Backup and restore: move to a new PC without starting again</b></summary>

Turn on daily backup and WorkStation saves an encrypted copy of your work in a folder OneDrive or Google Drive for
desktop already syncs, or any folder you choose. On a new PC, setup starts by asking whether to restore: choose the
folder, enter your recovery passphrase, pick a backup, then reconnect what needs signing in. Sign-ins and keys are
never in the backup. It keeps 30 daily backups and up to a year of monthly ones.

*The problem it solves:* a lost or replaced PC shouldn't take your history, notes and settings with it.
</details>

## Get it

You need:

- **A Windows 10 or 11 PC with Microsoft Edge.** No admin rights.
- **Your Microsoft 365 account**, connected [one of two ways](docs/outlook-sign-in.md). You choose:
  - **Sign in with Microsoft:** Outlook mail and calendar. No Azure subscription needed. You need an application
    (client) ID from an app registration, and your organisation may need to approve it.
  - **Logic App in your Azure subscription:** Outlook, Teams, files, tasks and more. You need an Azure subscription you
    can create resources in.
- **An AI provider:** Azure AI Foundry, GitHub Copilot or ChatGPT. With a Logic App and an Azure AI model, the two
  typically cost a few dollars a month.

To use Claude instead of Azure's models, you also need one of these:

- [Claude Code](https://code.claude.com/docs/en/setup) installed, with an account it can sign in to. WorkStation runs
  your copy, and use counts towards your own plan's limits.
- An [Anthropic API key](https://platform.claude.com/settings/keys). Anthropic bills what you use, separately from any
  Claude plan.

For backup (optional), OneDrive or Google Drive for desktop, or any other folder such as a USB disk.

Download `WorkStation-Setup-<version>.exe` from the
[latest release](https://github.com/loryanstrant/WorkStation/releases/latest), run it, and follow
[Installing WorkStation](docs/install.md). With the Logic App it takes about 30 minutes, most of it WorkStation's own
setup creating what it needs in Azure. Then [Getting started](docs/getting-started.md) covers your first day.

The release workflow signs and timestamps new Windows builds through Azure Artifact Signing
([code signing policy](CODE_SIGNING_POLICY.md)). Earlier downloads are unchanged. Windows may still show
"Windows protected your PC"; check the download's publisher before choosing **More info → Run anyway**.

## How it fits together

- **Your PC** runs WorkStation, its database and its window, which only listens on `127.0.0.1`. It collects every 15
  minutes while it's running.
- **Microsoft 365** is reached the way you choose. **Sign in with Microsoft** reads Outlook mail, calendar and your
  profile straight from Microsoft. A **Logic App in your own Azure subscription** relays to Microsoft 365's Work IQ
  connectors under your own sign-in, with no app registration or admin consent, and stores nothing.
- **Your chosen AI model** (Azure AI Foundry, GitHub Copilot, ChatGPT, Claude Code or a Claude API key) reads conversations to find what's asked of you and to answer questions.

WorkStation reads Microsoft 365; it can't change it, apart from saving an email draft, posting a Teams reply or
booking a block on your calendar, each off until you turn it on and only when you click. Once a day it sends usage counts and a random installation ID, which
links reports across days and survives updates. You can turn reporting off in Settings → Privacy. Daily backup, off
until you turn it on, saves an encrypted copy of your data in a folder you choose.
[PRIVACY.md](PRIVACY.md) has the detail, and [How WorkStation works](docs/how-it-works.md) has the rest.

## Documentation

| Page | For |
| --- | --- |
| [Installing WorkStation](docs/install.md) | What you need, installing, setup, updating and troubleshooting |
| [Getting started](docs/getting-started.md) | Your first day, a daily routine, and finding your way around |
| [Connecting Microsoft 365](docs/outlook-sign-in.md) | The two ways to connect, what each gives you, and registering an app |
| [How WorkStation works](docs/how-it-works.md) | What each feature collects and does, in detail |
| [Privacy](PRIVACY.md) | What's stored, what leaves your PC, and the usage summary |
| [Building and developing](docs/development.md) | Building the app and installer, and the demo data |
| [Releasing](docs/releasing.md) | How a version gets from source to a release |
| [Contributing](CONTRIBUTING.md) | Issues, pull requests and how they reach a release |
| [Changelog](CHANGELOG.md) and [Roadmap](ROADMAP.md) | What's changed, and what's next |

## Help and feedback

WorkStation is a personal project, shared as is and not covered by any support agreement. Bug reports, questions and
ideas are welcome as [issues](https://github.com/loryanstrant/WorkStation/issues/new/choose); see
[SUPPORT.md](SUPPORT.md). For security problems, follow [SECURITY.md](SECURITY.md).

Open a pull request against `main` on GitHub. We review and merge changes here. A merged change can be tried
from source before it ships in a release. See [Contributing](CONTRIBUTING.md).

## The name

WorkStation is the work edition of **Station**, the self-hosted "second brain" I run at home
([loryanstrant.com/station](https://www.loryanstrant.com/station)). Station is named after the character from *Bill &
Ted's Bogus Journey*: two little creatures who together form a superintelligent being, and who build robot versions of
Bill and Ted that work on their own but can still be controlled by them. That's the idea here too: a helper that does
the legwork on its own, while you stay in charge.

## Licence

[MIT](LICENSE). Built on Microsoft Work IQ, Azure Logic Apps and Azure AI Foundry; WorkStation isn't affiliated with or
endorsed by Microsoft.