# WorkStation changelog

Key changes in each version, newest first. Shown on WorkStation's **About** page and shared as a PDF beside the installer.

## Next version

### Choosing your AI

- **Use Claude through Claude Code**: run WorkStation's AI on your own Claude plan; no images in Ask.

  Choose Claude Code in setup or Settings → AI model. WorkStation runs the Claude Code you installed, and signing in
  happens with Anthropic. Use counts towards your plan's limits, or is billed to your API key if Claude Code uses one.
  Ask can't save memories with it.

- **Use Claude with an API key**: run WorkStation's AI on your own Anthropic API key, with images in Ask.

  Choose Claude API key in setup or Settings → AI model, paste the key, load its models, then test and save. Anthropic
  bills what you use, separately from any Claude plan. **Remove the key** forgets it.

### Connecting Microsoft 365

- **Sign in with Microsoft**: read Outlook mail and calendar without an Azure subscription, or keep using the Logic App.

  Your organisation may ask an administrator to approve it. You need an application ID from an app registration.

- **Switch either way**: change how WorkStation connects in Settings → Connection and accounts, keeping what's been collected.

- **See what isn't connected**: with direct sign-in, pages that would look empty say Teams, files or tasks aren't included.

### Backup and restore

- **Daily encrypted backup**: save your work in a folder OneDrive or Google Drive syncs, or any folder you choose.

  Turn it on in setup or **Settings → Backup**. Only your recovery passphrase opens it, so keep that somewhere safe.
  Sign-ins and keys aren't included. It keeps 30 daily backups and up to a year of monthly ones.

- **Restore from a backup**: move to a new PC, or start again after a problem, without fetching everything again.

  Setup now starts by asking whether to restore, then lists what to reconnect. Restoring replaces what's on the PC,
  and asks you first.

## 0.9.6 – 23 December 2026

### Everyday use

- **Follow changes on GitHub**: see which contributions have been accepted before the next release.

- **Sign in with ChatGPT**: use an eligible ChatGPT plan for WorkStation and choose a model in setup or Settings.

- **Use GitHub Copilot**: choose a model from your Copilot subscription during setup or switch later in Settings → AI model.

- **Topics opens faster**: with thousands of conversations, Topics loads in about a third of the time and a theme in about a sixth.

- **Pages catch up by themselves**: if WorkStation stops answering, the page keeps what it had loaded and refreshes when WorkStation is back.

  **Try again** checks straight away. If a list or your settings can't load, the page tells you what happened.

- **Know whether a change went through**: if the connection drops while you mark something done or move it to a topic, WorkStation checks the list again.

  WorkStation warns you if it can't confirm the change. It never sends the change again on its own.

- **Ask picks up where you left off**: Ask checks for your answer when the connection returns and offers **Try again** if there's no answer.

  While you wait, you can type your next question or open another conversation.

### Fixes

- **Azure setup**: choose a region your subscription supports. WorkStation looks nearby if the model is unavailable there.

- **When the AI model is busy**: Ask tells you how long it will wait before trying again and explains if it has to stop.

- **Run now works again after a failure**: you can try another collection straight away without reopening Settings.

- **Interests and Edge profiles are kept**: Settings loads the ones you've saved before you add another, so you keep the whole list.

- **Lists load once**: Today, Conversations, Asked of me and Done for you no longer load the same list twice after you change something.

- **Name crimes**: every misspelling counts, even when the same name appears twice in one message.

- **Teams retries a slow chat list**: if the chat list times out at the gateway, WorkStation waits five seconds and tries once more.

## 0.9.5 – 14 December 2026

### Everyday use

- **Needs you on Today**: see what you're asked to do and when it's due without opening the conversation.

  If a conversation has two things due, the earlier one shows with its own date. On a narrow window the request wraps onto another line.

- **Faster start**: Today loads less code when WorkStation opens, because pages such as Ask load when you first open them.

  If a page can't load after an update, **Reload WorkStation** tries again.

### Fixes

- **Start in Copilot keeps its links**: the prompt you copy includes the links it lists, and you can copy it by hand if the clipboard doesn't work.

- **Email drafts keep up with your changes**: switching between Reply and Reply all asks you to write the reply again, and you can save your edits as a new Outlook draft.

- **Fetching older mail and chats**: if saving a week of mail or a Teams chat fails, WorkStation tries that same week again instead of leaving a gap.

- **Switching meetings and conversations**: when you switch quickly, a slow answer can no longer replace the brief or conversation you're reading.

## 0.9.4 – 11 December 2026

### Everyday use

- **Schedule a conversation for later**: **⏰ Schedule** sets a reminder, suggesting a date from what was said, or finds free time on your calendar to do it.

  Reminders stay on your PC and show on Today when they're due, with a Windows notification. Block time finds up to three free slots in your working hours, shows whether a colleague is free in each, and copies a proposal to send them. With **Settings → Scheduling → Book blocks on my Outlook calendar** on, **Book** puts a private Focus time block on your own calendar, with nobody invited; Undo takes it off again. Contributed by Jernej Kavka.

- **Lower Azure AI costs**: reading conversations, follow-up checks, learning and topic suggestions in the background now use Azure's Flex tier, which costs half as much for the same AI model.

  Background results can arrive a little later when Azure is busy. Anything you click, like Ask, drafts and Prep me, answers as quickly as before.

- **Told when collection stops working**: if your Microsoft 365 connections need signing in again, or collecting keeps failing, a banner on every page and a tray notification say so.

  The banner says how long it's been and how to fix it, with a link to your WorkStation resources in the Azure portal, and **Check again** tries straight away. Before, the only sign was a red dot beside Last run.

- **Tidier clients and topics in Settings**: inactive ones are hidden until you ask for them, and you can make several active or inactive with one Save.

  **Show inactive** lists them again, greyed out. **Choose active topics…** (or clients) ticks several on or off, and conversations are matched again once.

### Fixes

- **No client or topic clears themes too**: choosing it on a conversation or Copilot session now takes its themes off as well, and they stay off.

## 0.9.3 – 7 December 2026

### Everyday use

- **Choose how often WorkStation refreshes**: every 15 minutes, 30 minutes, 1 hour, 2 hours or 4 hours, in Settings → Collection.

  **Run now** still checks straight away.

- **Remove an item from a topic**: take an unrelated conversation or document out of a topic without deleting it.

  It stays out when topics are matched again, and its other topics and client are kept. **Undo**, or **Manage removed items**, lets automatic matching put it back.

- **Settings has tabs**: WorkStation, You and what WorkStation reads, Clients and topics, and History and runs.

  Links to a setting still open the right card, and switching tabs keeps anything you haven't saved.

- **Profile uses its space**: each category's card is only as tall as its list, and suggestions use the full width.

- **Profile finishes updating on slow connections**: it no longer stays on **Learning** after learning has finished.

- **Topic changes carry on in the background**: after saving a topic, you can leave the page or edit another one while conversations are matched. If matching fails or is slow, it says so.

- **About links to the project on GitHub**, with Getting started, Issues and Discussions.

### Releases

- **Signed by Strant Consulting**: the installer and WorkStation.exe are now signed and timestamped, so Windows shows who published them.

  Windows may still warn about a new download for a while; check the publisher says **Strant Consulting Pty Ltd** before choosing **Run anyway**. Earlier versions aren't signed.

### Privacy

- **Usage reports now carry an installation ID**: the daily usage summary includes a random ID for your installation, so reports from the same installation can be counted together.

  It's created on your PC, isn't based on your name, account or hardware, and stays the same across updates. Reports still hold counts only, never names or content. Turn reporting off at any time in **Settings → Privacy**; nothing is sent while it's off. [PRIVACY.md](https://github.com/loryanstrant/WorkStation/blob/main/PRIVACY.md) has the detail.

## 0.9.2 – 4 December 2026

### Updates

- **Update now works again from 0.9.0**: copies updated from the SharePoint folder couldn't install 0.9.1, and went back to 0.9.0 with "the process cannot access the file".

  Those copies were built with a different version of Python, and Update now couldn't replace a file WorkStation keeps open. Every version is now built the same way, and Update now lets go of that file before it swaps.

### AI model

- **Says why you're not on the best model**: Settings → AI model now says when your Azure subscription is on Microsoft's Foundry Free Tier, which has no quota for gpt-6.1-sol and can't ask for any.

  Microsoft moves a subscription to a higher tier by itself, from how much it's used and its payment history. WorkStation checks each day and moves to the better model as soon as it can.

- **Tells you when Azure needs you to sign in again**: if your Azure sign-in expires, WorkStation can't keep your AI model up to date. A note in the menu now says so, with **Sign in**, and Settings says why it expired when Microsoft gives a reason.

- **gpt-4.1-mini found again**: WorkStation now finds gpt-4.1-mini's quota, which Azure names differently, so it can fall back to it if it ever needs to.

## 0.9.1 – 2 December 2026

### What's new

- **A short video of what's new**: after an update, What's new plays a short video of the new features, muted. Turn it off from the dialog, or watch it again from About → Version and updates.
- **Pictures on the release page**: each version's GitHub release shows screenshots of what's changed.

## 0.9.0 – 2 December 2026

### Updates

- **Updates install themselves**: Once a new version has downloaded, WorkStation installs it at a quiet moment, so you don't have to click **Update now**.

  It installs when WorkStation starts after you sign in to Windows, or once you've been away from your PC for 15 minutes and nothing is being collected. It takes under a minute, reopens on the new version and shows What's new; if the new version doesn't start, the previous one comes back. Versions that need the installer still ask. To choose the moment yourself, turn off **Install updates by themselves** in **About → Version and updates**.

- **Updates come from GitHub**: WorkStation is now open source, and new versions are released on GitHub. WorkStation checks there once a day by itself.

  The installer, the changelog and every earlier version are on the releases page (About → Version and updates links to it). Update now downloads one small file of just what changed when you're a version behind. Nothing about you is sent: the check is an ordinary download. The installation guide and Getting started are pages beside the code on GitHub now, with new screenshots.

- **Starts when you sign in**: The installer now ticks **Start WorkStation when I sign in** and says why: WorkStation only collects while it's running.

  Running the installer over an earlier version shows what you have now, so if you turned it off in the tray it stays off. Unticking it in the installer turns it off.

### Privacy

- **An anonymous daily usage summary**: Once a day WorkStation tells its author how it was used, so the features people rely on get the attention: which pages were opened and features used, roughly how long it was open, and whether collections worked.

  It's counts only, never names, content, topics, people or anything that identifies you or your organisation, and each day's summary can't be linked to another's. **About → Usage summary** shows exactly what was last sent and what would go next. To turn it off, go to **Settings → Privacy**; what's been counted is deleted. [PRIVACY.md](https://github.com/loryanstrant/WorkStation/blob/main/PRIVACY.md) has the details.

### Topics

- **Find topics now**: A new button on **Topics** looks for topics straight away, instead of waiting for the once-a-day look.

  It goes back 60 days, so a new install has more to work with, and says what it found: new suggestions, nothing new, not enough read yet, or why the AI model didn't answer.

- **Suggestions you can't miss**: With no topics yet, WorkStation's suggestions open at the top of **Topics**, and the page no longer sends you to Settings to add them yourself.

  When 8 are waiting, the bar says WorkStation won't suggest more until you've been through them.

### Email

- **Draft emails**: Open a conversation and choose **Draft a reply**, or **Write an email** for a Teams chat. Say what you want in a line, and your AI model writes it for you to edit.

  It writes in your voice, from the conversation and what's asked of you, and leaves anything it doesn't know in [brackets] rather than guessing. **Copy** it into Outlook, or turn on **Settings → Email drafts** to **Save to Outlook Drafts**: a reply lands in its own thread, ready to check and send. Saving is off until you turn it on, it's the only thing WorkStation writes in Microsoft 365, and WorkStation never sends anything. Saved drafts are listed in **Done for you**.

- **Reply in Teams**: **↩ Reply** on a Teams item in **Asked of me** (hover the row), or **Reply in Teams** on a chat, writes your next message in that chat for you to edit.

  **Copy** it into Teams, or turn on **Settings → Teams replies** to **Post** it from WorkStation. Post sends exactly what's in the box, as you, to that chat only, and only when you click it. **Undo** takes it back for 10 minutes, and every post is listed in **Done for you**.

### More reliable

- **Starts after any restart**: WorkStation no longer fails with "Postgres didn't start" when Windows reserves its database port.

  Windows features such as WSL, Hyper-V and Docker reserve random blocks of network ports at each start-up, and could take the one WorkStation's database used. It now uses a port outside that range, moves to the next free one if that's taken, and remembers it. If you set `SAW_PG_PORT` to work around this, you can remove it.

### Asked of me

- **Check what I've done**: A new button on **Asked of me** looks at your lists now, instead of waiting for the next collection.

  It tidies what it can by rule, then asks your AI model about each item that has something new since it was last looked at, including items said only minutes ago. It shows its progress, says what it found, and **Review** goes through the suggestions as usual. Nothing comes off a list until you say so.

- **How keen to be**: Choose how readily WorkStation says something's finished, in **Settings → Spotting finished items**.

  **Balanced** is how it has always worked. **Cautious** suggests only what the evidence shows clearly. **Keen** suggests anything the evidence makes likely, looks at new items after an hour rather than three, and lets **Done all** take the fairly clear ones too: more to review, and some you'll say no to. **Done for you** shows which setting each suggestion was made on.

## 0.8.0 – 17 November 2026

### Your organisation

- **Tell WorkStation where you work**: A new **Your organisation** card in Settings, and a step in setup, hold your organisation's name, any other domains your colleagues use, and partners.

  WorkStation fills it in from your directory profile or your sign-in address; nothing about any one organisation is built in. Your sign-in domain is always internal. Partners are organisations you work alongside that aren't clients, such as a vendor or a subcontractor. Already set up? A card on **Today** asks you to check it once. If your colleagues also use a sister company's addresses, add that domain under **Also internal**.

- **Used everywhere**: WorkStation's AI, topics, Today's meetings, Name crimes and Work patterns follow your organisation.

  The AI is told where you work and who your partners are, and never suggests a partner as a client. Today's meetings list who's coming by organisation: clients and others first, then partners, then your own; names come from your clients and partners, else from the email domain. Name crimes has a **Partner** group. Work patterns counts your organisation's own sites as **Time and admin**.

- **People, for any organisation**: Filter by **Internal**, **Partners** or **External**. Rings show which: none for your own organisation, blue for partners, amber for everyone else.

  Someone without a directory photo shows their organisation's icon, fetched from that organisation's own website (never a third-party service) and kept on your computer, else their initials. The coloured ring and the built-in logos for particular organisations are gone, and addresses at a sister organisation are no longer merged into one person.

- **One manager**: WorkStation keeps a single manager, from your directory profile or chosen by you in **Settings → Your organisation**.

  Choosing someone overrides your directory profile and is added to **About me**; **Use the directory's** goes back. People cards, meeting prep and Ask call them your **Manager**. The separate team lead and team (which only some organisations keep, in their own way) are gone, along with the "Team lead (day-to-day)" fact in About me; a "People lead" fact becomes "Manager".

### Tidier

- **No more Station Masters invite**: Setup, About, Help and the guides no longer link to the Station Masters Teams chat.

  The link only worked for people who were already in the chat.

## 0.7.1 – 13 November 2026

### Easier to read

- **Update notes, at a glance**: Browse short cards grouped by theme, and expand only what interests you.

  The update preview, About changelog and welcome dialog use the same cards. **Update now** stays above the notes. Older notes still work, with long descriptions folded away. Unfinished draft notes are not shown.

## 0.7.0 – 12 November 2026

### Your lists

- **Clear one item at a time**: Mark an item done, no longer needed or on hold without closing its conversation.

  Available in **Asked of me**, **I said I'd** and **Waiting on others**. Your choice survives the next collection; **Undo** is in the confirmation notice. Each list counts the items you've put aside. **Close conversation** still clears everything from that conversation.

- **Cleared means cleared**: Items you've put aside stay out of summaries, Ask, meeting prep and conversation lists.

  Open the conversation to see those items greyed out, with the status you chose.

- **Review what looks done**: WorkStation suggests finished items with evidence. You decide what leaves your lists.

  With an AI model set up, **Review** in Asked of me shows each suggestion, its reason and the later messages or meetings behind it. Choose **Done**, **Not yet**, **No longer needed** or **On hold**. Suggestions can also identify duplicates.

  **Not yet** is remembered until new evidence appears. **Done all** clears the clearest suggestions after confirmation. Every decision has **Undo** on Done for you; Wrap up my day includes the count.

- **Less clutter, automatically**: Short-lived promises expire, and duplicate jobs appear once.

  Items such as "I'll be there in two minutes" leave the list once the moment passes. **+1 similar** shows where a duplicate came from. Find both under **Tidied for you** or on Done for you, with evidence and **Undo**. WorkStation never overrides your own decisions.

- **Overdue doesn't mean done**: Late items stay on your list until you decide what to do with them.

  Look for **Overdue: done or still needed?** or **Did this happen?** on an expected catch-up with no later calendar meeting. Use the usual item buttons or **Still needed**.

- **See what changed, and undo it**: Done for you records your decisions and WorkStation's tidy-ups in one place.

  Open **Manage → Done for you** for the newest changes first, including reasons and supporting messages. Undo a change, choose another status or explain your decision. WorkStation learns from those explanations overnight.

### Your workday

- **See what's on your plate**: A daily chart compares items added, items cleared and work still open.

  Open **Work patterns** to see who cleared each item and how the totals compare with the previous period. Switch between your work, **Waiting on others** or all three lists. Tracking starts when you install 0.7.0.

- **Long bookings aren't meetings**: Multi-day bookings no longer inflate meeting hours or make the whole day look busy.

  Bookings longer than 10 hours or spanning days appear above Today's timeline with their dates. They're excluded from meeting time across briefs, prep, Work patterns, Ask and follow-ups. Real meetings during those bookings still count.

### Everyday improvements

- **Catch up on missed versions**: The welcome dialog covers everything since your last version.

  The newest three versions' highlights appear first; expand **and N earlier stops** for older ones. **See everything that changed** includes versions without highlights. The conductor has more to say the longer you've been away.

- **Know what each button does**: Hover over Done, Acknowledge, Dismiss and the item buttons for a short explanation.

  The tips explain whether you clear one item or a whole conversation, and whether a dismissed conversation stays in Conversations.

- **Open the right Teams chat**: Teams links now go to the right message, including in meeting chats.

  Links saved before this version are corrected too.

- **Your AI model stays current**: WorkStation checks your Azure model daily and switches it when needed.

  This includes older installations. **Settings → AI model** shows the current model, and Done for you records each switch. The manual **Upgrade** button and menu note are gone. Models hosted outside Azure are left unchanged.

## 0.6.5 – 10 November 2026

- **Ask shows tables properly**: answers with tables, code, quotes, dividers and indented lists now show them formatted instead of as raw text. Wide tables scroll sideways rather than squashing into narrow columns.
- **Rename Ask conversations**: choose ✎ next to a conversation's name, or double-click it in the list. A name you give is kept.
- **Better names for Ask conversations**: your AI model names a conversation from what it's about after the first answer, and again after the third, instead of using the start of your first question. It never replaces a name you've given.
- **Adding a client or topic is instant**: saving no longer waits while WorkStation matches all your conversations again. A notice says it's been added, and again when your conversations have been matched (in the background). The same goes for editing, deleting, accepting a suggested topic and **New topic** on a conversation.
- **Update now copes with antivirus**: an update could stop with "Access is denied … journal.json" when antivirus was still scanning a file WorkStation had just written, and go back to the version you had. It now waits a moment and carries on, as it already did for the app's own files. This takes effect from the update *after* 0.6.5: the version you're updating from does the swapping.
- **Clearer when an update doesn't work**: instead of the technical error, WorkStation says what happened in plain words, with the detail folded away for reporting. If Windows or antivirus had a file in use, it says to wait a few minutes and choose **Try Update now again** (up to three tries); after that, or if the new version didn't start, it points you to the installer.

## 0.6.4 – 2 November 2026

- **Wrap up my day, shorter and starting with what you did**: it opens with what you got done today (conversations you replied in or closed, meetings held, tasks completed), then one line on what's still open. First thing tomorrow is at most four items, each with a short reason, and the still needs you, can wait and can ignore lists fold into one line each until you open them.

## 0.6.3 – 2 November 2026

- **Start my day and Wrap up my day** (Today, top right): **Start my day** lists today's meetings in order with the one to prepare for first, flags meetings with no agenda, back to back or with people from outside, shows the latest conversation with each meeting's people, and what's waiting on you. **Wrap up my day** sorts what came in today into still needs you, can wait and can ignore, lists what you said you'd do, and gives a short list for first thing tomorrow, with tomorrow's first meetings. Your AI model writes the summary and the notes; without one you get the lists. Nothing is sent anywhere.

## 0.6.2 – 2 November 2026

- **No more Contoso and Fabrikam**: new installs were given two made-up example clients (Contoso and Fabrikam) and their topics, and real conversations could end up under them. New installs now start with no clients; WorkStation suggests your real ones as it learns. If yours still has the examples untouched, they're removed when you update. Ones you've renamed, edited, put notes on or assigned conversations to by hand are kept.
- **Clients get Notes & links and Ask**: a client's page has the same tabs as a topic's. Keep your own notes and links on the client, and ask questions answered about that client and all its topics.
- **New topic from the topic list**: on any conversation, type a name that isn't a topic yet in its topic list and choose **New topic**; it's created (for that conversation's client, if it has one) and assigned in one go.
- **Topic suggestions name their conversations**: instead of "Example 1, Example 2…", a suggestion lists the conversations that suggested it, by title, with where each came from.
- **Half-hour working hours**: start and finish on the half hour (8:30 am to 5:30 pm, say) in **Settings → Your week and language** and setup. Work patterns counts them.
- **Asked of me, easier to switch**: the Asked of me / I said I'd / Waiting on others / Tasks switch is bigger, with each count in a badge.
- **Hover tips**: the menu, the Asked of me switches, the tabs on topics and clients, Today's Customise and Reset, the conversation drawer's "Let WorkStation decide again", and Settings' less obvious buttons (Test, Use .env's values, Save anyway, delete, expand and collapse) say what they do when you hover.
- **Update checks while a new version is uploading**: if WorkStation checks while a new version is still arriving in the folder, it looks again in 15 minutes instead of the next day.

## 0.6.1 – 2 November 2026

- **Setup creates your AI model**: no more Azure AI Foundry by hand. The AI model step checks what your subscription's Foundry quota allows and, with one click, creates an AI resource next to your proxy and deploys the best model it has quota for, tests it and saves it. New Visual Studio subscriptions start on Microsoft's Free Tier, which doesn't include gpt-6.1-sol, so they get gpt-5-mini to start with. WorkStation checks every day, and when Microsoft moves your subscription up a tier, **Settings → AI model** (and a note in the menu) offers **Upgrade** to gpt-6.1-sol: one click deploys it on the same resource, tests it and switches. Your own model still works: **Or use your own model** in setup, or Settings.
- **Setup, how far back**: the last step asks how far back WorkStation should go: the last two weeks, 90 days (the default) or a year. The first collection still reads two weeks so you can start straight away; the rest comes in the background between collections, as **Settings → History** does.
- **Setup, the Edge extension**: the browser step has a **Set up the Edge extension** button. It opens Edge's Extensions page in your work profile with the extension's folder copied, lists the three clicks Edge leaves to you (Developer mode, Load unpacked, paste), and shows a tick as soon as the extension is loaded. Edge extension 1.7.0 says hello when it's loaded and when Edge starts.
- **Setup, connecting Microsoft 365**: the Connect step says that the sign-in page may call the app "from a different organization" (it's Microsoft's own Logic Apps connector) and to accept it. If WorkStation restarts during setup, it remembers your Azure sign-in instead of asking again.
- **Getting to know each page**: the first time you open a page, its help opens by itself (once; the **?** brings it back). After an update, a page that's changed says what's new. **Help → Show page intros again** starts them over. If you used WorkStation before, you only see what's changed.
- **Tips and facts** stay up long enough to read: 8 to 13 seconds depending on length, instead of about 5.
- **Station Masters link** opens the chat in the Teams app too (it said "can't find that team").

## 0.6.0 – 2 November 2026

- **Station @ Work is now WorkStation**: the same app with a new name, on its window, tray icon, Start menu and desktop shortcuts, **Settings → Apps** and the Windows start-up list. Install this version with the installer, `WorkStation-Setup-<version>.exe`, from the new **WorkStation** folder on the LoryanStrant SharePoint site (Station @ Work's OneDrive folder points there). It replaces Station @ Work, moves the app to `%LOCALAPPDATA%\Programs\WorkStation`, and the first time WorkStation opens it moves your data to `%LOCALAPPDATA%\WorkStation`, keeping everything, including your settings, tokens and start at sign-in. Your Azure resources keep their names. The Edge extension (1.6.0) keeps working where it is; reload it in edge://extensions to see the new name. Updates after this come from the new folder.
- **Name crimes**: Work Station and Work-Station now count.

## 0.5.7 – 29 October 2026

- **Update now**: when a new version is in the Station @ Work folder, Station downloads just the files that changed (usually a few hundred KB to a few MB, not the 52 MB installer), checks every one, and says **Version … is ready**. **Update now** (in the menu, or **About → Version and updates**) closes Station, puts the new files in place and opens it again on the new version in about a minute, with **What's new** as usual. No installer, admin prompt or Windows warning. If the new version doesn't start, Station goes back to the one you had and says why, and the installer is still there for any version. This version is installed with the installer, as before; the versions after it can use Update now.
- **GitHub Copilot credits in setup**: a new, optional setup step connects your GitHub Copilot premium requests, for people who use GitHub Copilot (everyone else chooses **Skip**). **Make a GitHub token** opens GitHub with the one permission Station needs (Plan: read-only) already chosen, and Station checks the token with GitHub before saving it, so a mistyped or wrong-account token is never kept. The **GitHub Copilot credits** card on Token burn and **Settings → Connection and accounts** use the same form (no more editing `.env` and restarting), and if GitHub stops accepting your token the card asks for a new one.
- **Setup, connecting Microsoft 365**: **Connect** works however long you've been on the page. The sign-in tab opens the moment you click (it used to wait for Azure, and the browser then blocked it, so nothing seemed to happen), and if it's ever blocked there's a link to open it. Station checks the connections with one request to Azure instead of fourteen, never starts a check before the last one has finished (they used to pile up and slow Azure down until Connect stopped answering), and says so when Azure doesn't answer instead of quietly showing connections as not connected.

## 0.5.6 – 28 October 2026

- **Copilot**: Copilot Chat sessions show the Microsoft Copilot logo, as Cowork tasks show Cowork's.
- **Your week and language**: set your working hours and days (any start and end, any days, such as Sunday to Thursday), the day weeks start on, and the English Station's AI writes in, in **Settings → Your week and language**. Work patterns uses your hours for focus time and after-hours work, instead of always 8 am to 6 pm, Monday to Friday.
- **Setup, made yours**: a new **Make it yours** step sets those and the theme and text size before you start. Every setup page has the conductor in a pose of its own (checking your ticket, laying track, tea with other AIs, walking the cyber dog and more) and its own entirely true historical fact, and pages that wait on Azure or Microsoft 365 move on to another every few seconds.
- **Wherever you are**: dates, times and numbers follow your computer's own format; weeks start on your region's first day; the AI writes in your region's English (British English, unless you're in Australia, New Zealand, the US or Canada); Azure costs show any currency's symbol (£, €, NZ$ and so on); and setup suggests the Azure region nearest you, from a longer list.

## 0.5.5 – 28 October 2026

- **The conductor everywhere**: Station's window and browser tab now show the conductor too. They kept the old target because Edge remembered the icon at its old address.
- **Settings, tidied**: grouped under Station, What Station reads, Clients and topics, and (at the bottom) History and runs. Each group folds away by its heading, and Expand all and Collapse all do the groups too. The shorter cards sit side by side, and cards in a row are the same height. Descriptions use the card's full width, and Run history scrolls in its own box.
- **Token burn**: a new page under You for the Copilot Cowork credits, GitHub Copilot credits and Azure usage cards (moved from Settings), each the page's full width. The usage meters in the sidebar now open it.
- **Add a topic** on the Topics page takes you to Settings, opens Topics and puts you in the box for the new one.
- **Name crimes, tidied**: the dictionary line sits above the totals, the gaps between boxes are even, and Most wanted, the Variants hall of shame (now every product, not just the top 8) and Recent offences scroll in their own boxes.
- **Search**: a conversation that matches in both a message and its summary shows the matching message and who sent it, instead of the summary.
- **Your own time zone**: Station now uses this computer's time zone, instead of always using Sydney's, for Work patterns (working hours, after-hours messages, focus time) and every time and date it shows.
- **Setup, while you wait**: signing in to Azure, finding your subscriptions, creating the proxy, checking connections, testing the AI model and finding your Edge profiles now say what they're doing. If one takes more than a couple of seconds, a tip or an entirely true historical fact takes a turn. There are plenty more of both now, and every fact is about Loryan or Station.

## 0.5.4 – 27 October 2026

- **A new look**: Station's icon is now its conductor, from the Station Masters mascot, in the app, the browser tab, the tray, the installer and the Edge extension.
- **Station Masters**: the Teams chat for people using Station has a name and a mascot. Join it from **About**, **Help**, the end of setup, or either guide.
- **What's new, after every update**: the first time you open Station after updating it, the conductor checks your ticket. You see the highlights of everything since the version you had, with the full list a click away. Then there's a short oath to take.
- **Something to read while you wait**: meeting prep, Start in Copilot, **Learn now** on your Profile and Work patterns now say what they're doing as they go. If it takes a while, you get a useful tip or an entirely true historical fact every few seconds.

## 0.5.3 – October 2026

- **Edge extension 1.5.1**: no more "Extension context invalidated" errors in Edge's extension page after the extension is reloaded or updated while Copilot is open. Update it as before (restart Edge, or **Reload** in edge://extensions).
- **Setup, connections**: Outlook mail, your profile and the other Microsoft 365 connections no longer say "wasn't connected" when the sign-in actually worked.
- **Choosing a subscription** (in setup and Settings → Azure usage): Station looks in all your Azure directories at once and shows how far it's got, then names any directory it skipped because it needs its own sign-in. A directory like that no longer signs you out of Azure.

## 0.5.2 – 27 October 2026

- **New versions**: Station checks the shared Station @ Work folder once a day. When there's a newer version, the sidebar says so; **About** shows what's new and links to the folder, and has **Check now**. Station never downloads or installs anything itself: you still download the installer and run it.
- **About**: your version and update check are now at the top, under "Version and updates".

## 0.5.1 – 27 October 2026

- **About**: the changelog and roadmap use the page's full width instead of wrapping early.
- **Client and topic picker**: wider, so long topic names show in full (they wrap if they must). Hover over a chip or a choice for its full name.
- **Tag a theme**: the same picker lists your themes (such as Station @ Work) for conversations and Copilot sessions. Tick one to tag it alongside the topic, or untick to remove it; Station keeps your choice.
- **Usage meters fold away**: click **Usage** in the sidebar to fold the GitHub Copilot, Cowork and Azure meters. Folded, only those near their limit show (on course to run out before they reset, or 10% or less left); otherwise it says all on track.
- **Menu**: grouped into Your day, Find, You and Manage, with an icon beside each page. Topics and the page of what Station has learned about you, now called **Profile** (was About me), are under You; Manage is just Settings, Help and About.

## 0.5.0 – 27 October 2026

- **Join the Station @ Work chat in Teams**: a link at the end of setup, in Help and About, and in both guides.
- **Topics**: Station's suggested topics now sit in one slim bar at the top, folded away by default, so your topics stay in view. Open it to go through suggestions one at a time, or show them all.
- **Customise Today, more**: move any section across the top, or into the left or right column (drag between them, or pick from a menu), and choose whether each list starts open, closed, or as you last left it.
- **Start in Copilot**: on Asked of me, a ✨ chip marks asks and promises Copilot Chat or Cowork could help with. **✨ Start in Copilot** (on any ask, and beside asks in a conversation) writes a ready-to-paste prompt with the context and links to the conversation and files. Copy it and open Copilot Chat or Cowork.
- **Copilot**: a new page with your Copilot Chat conversations and Cowork tasks, matched to clients and topics. They also appear on topic pages and in Search. Picked up by the Edge extension (update it to 1.5.0) while Copilot is open: titles and summaries only, never your prompts or the answers.

## 0.4.1 – 27 October 2026

- **Azure usage**: what your Azure subscription has cost this month against its monthly credit, with Azure's forecast and how much is Station's. A meter in the sidebar, and detail by resource group in Settings → Azure usage. It warns if the subscription looks like going over its credit.
- Station now remembers your Azure sign-in after it restarts.

## 0.4.0 – 27 October 2026

- **Customise Today**: move sections up or down (or drag them), and hide the ones you don't use. Reset puts everything back.
- **Conversations** are grouped into This week, Last week and Earlier; the last two are folded away until you open them. You can now look back 90 days.
- **People** explains how the orbit is worked out and how often it's updated.
- A **Getting Started guide** (PDF) sits beside the installer.

## 0.3.3 – 27 October 2026

- The changelog is now on the **About** page.
- About no longer lists what isn't being done; that stays in the project's roadmap.

## 0.3.2 – 27 October 2026

- The help **?** now sits just after each page's title, lined up with it, instead of on a row of its own.

## 0.3.1 – 27 October 2026

- New **Help** page under Manage, covering every part of Station.
- A **?** on every page opens guidance for that page, with a link to the full Help.
- Ask now has a page heading like the rest of Station.
- Page descriptions use the full width instead of wrapping early.

## 0.3.0 – 23 October 2026

- First release to testers.
