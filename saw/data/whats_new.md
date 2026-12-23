# What's new: the highlights WorkStation shows after an update

When someone opens WorkStation for the first time after updating it, it shows the highlights of every version since the one
they had, newest first, then asks for the oath. Keep each to one or two lines, about what they can now do and why
it helps them, not how it works. One to three per version; CHANGELOG.md has the full list.

Use a numbered heading matching the release, as in the changelog. Unnumbered draft sections are never shown.

A version's feature video (#204) goes under its heading as "Video: <version>.webm", the file in
frontend/public/whats-new, recorded with scripts/demo/record.py. It plays at the top of What's new, and About plays the
newest one again.

## 0.9.6

Video: 0.9.6.webm

- **Choose your AI provider.** You can now use ChatGPT or GitHub Copilot. The provider you choose receives work content for Ask and automatic analysis.
- **Get back to work faster.** Topics opens faster, pages refresh after a restart and Teams retries a slow chat list.
- **Carry on in Ask.** Type your next question while you wait. If the connection drops, Ask checks for the answer when you're back.

## 0.9.5

Video: 0.9.5.webm

- **See what's asked and when it's due.** Needs you on Today shows the request and its date, without opening the conversation.
- **Starts faster.** Today loads less when WorkStation opens; other pages load when you first open them.
- **Copilot prompts keep their links, and drafts keep up with your edits.** All of this release is from Jernej Kavka. Thank you!

## 0.9.4

Video: 0.9.4.webm

- **Schedule things for later.** ⏰ Schedule sets a reminder, suggesting when from what was said, or finds free time on your calendar and checks whether a colleague is free (their free/busy only, never stored). Booking a block on your calendar is off until you turn it on. Thanks to Jernej Kavka.
- **Told when collecting stops.** If Microsoft 365 needs signing in again, every page says so, and how to fix it.
- **Lower Azure AI costs.** Background reading now uses Azure's half-price Flex tier; anything you click answers as quickly as before.

## 0.9.3

- **Choose how often it refreshes.** Every 15 minutes to every 4 hours, in Settings → Collection, and Settings now has tabs.
- **Take things out of a topic.** Remove an unrelated conversation or document from a topic without deleting it, and it stays out.
- **Usage reports now carry an installation ID.** A random ID, made on your PC, lets reports from the same installation be counted together. Still counts only; turn it off in Settings → Privacy.

## 0.9.2

- **Says why you're not on the best AI model.** Settings → AI model now explains when Microsoft's Free Tier is holding you back, and the menu tells you when Azure needs you to sign in again.
- **Updates install again.** Copies that couldn't install 0.9.1 now update as they should.

## 0.9.1

- **Videos of what's new.** After an update, What's new now plays a short video of the new features, muted. Watch 0.9's again any time from About → Version and updates.

## 0.9.0

Video: 0.9.0.webm

- **Replies written for you.** Say in a line what you want, and your AI model drafts a reply to an email or a Teams chat for you to edit. Copy it, or turn on saving to Outlook Drafts or posting in Teams in Settings.
- **Updates that look after themselves.** WorkStation is now on GitHub, and new versions install by themselves at a quiet moment.
- **An anonymous daily usage summary.** Counts only, to show which features matter. About shows exactly what's sent; turn it off in Settings → Privacy.

## 0.8.0

- **Your organisation, not ours.** WorkStation now works for anyone: check your organisation in Settings (or the card on Today), add any other domains your colleagues use, and the partners you work alongside. People, Today, Name crimes and the AI all follow it.
- **One manager.** Your manager comes from your directory profile, or choose someone yourself in Settings.

## 0.7.1

- **Update notes, at a glance.** Browse short cards grouped by theme. Expand the details you want, with Update now above the notes.

## 0.7.0

- **Lists that clear themselves.** Clear one item at a time, and WorkStation spots what looks done, with the messages it went on, for you to confirm. Done for you (under Manage) shows everything done on your behalf, with Undo.
- **Things on your plate.** Work patterns shows what was added to your lists and what was cleared, day by day.
- **Fewer surprises.** Week-long bookings no longer count as meetings, Open in Teams goes to the right chat, and your AI model is kept up to date for you.

## 0.6.5

- **Ask, tidier.** Tables in answers show as tables, and conversations get a sensible name from what they're about. Rename one any time with ✎.
- **Topics without the wait.** Add a client or topic and it's there at once; WorkStation matches your conversations in the background and tells you when it's done.

## 0.6.4

- **A shorter wrap-up that starts with what you did.** Wrap up my day now opens with what you got done today, then what's left and the few things to do first tomorrow.

## 0.6.3

- **Start and wrap up your day.** Two buttons on Today: one for what today holds and what to prepare first, one for what came in and what to do first tomorrow.

## 0.6.2

- **Goodbye, Contoso and Fabrikam.** The made-up example clients are gone, unless you've made them your own.
- **Clients get Notes & links and Ask.** Keep notes on a client and ask about it, as you can on a topic.
- **New topics on the fly.** Type a new name in any conversation's topic list and choose New topic.
- **Half-hour working hours.** Start at 8:30 or finish at 5:30 if that's how you work.

## 0.6.1

- **A friendlier start.** Setup asks how far back to go, sets up the Edge extension with you, and each page introduces itself the first time you open it.
- **Tips and facts slow down.** Each one now stays up long enough to read.

## 0.6.0

- **Station @ Work is now WorkStation.** Same app, same data and settings, new name. Updates now come from the WorkStation folder on the LoryanStrant SharePoint site.

## 0.5.7

- **Update now.** New versions download in the background, just the parts that changed. When the menu says a version is ready, choose **Update now**: WorkStation reopens on it in about a minute, with no installer to run.
- **GitHub Copilot credits, if you use it.** Connect them in setup or on **Token burn** with a token GitHub fills in for you, and WorkStation checks it before saving.

## 0.5.6

- **Your week, your way.** Set your working hours and days, the day your week starts and the English WorkStation writes in, in **Settings → Your week and language**. Work patterns now uses your hours.
- **Wherever you are.** Dates, numbers and currencies follow your computer's own format, and setup suggests the Azure region nearest you.
- **A friendlier setup.** A new **Make it yours** step, and the conductor in a different pose, with a different fact, on every page.

## 0.5.5

- **Token burn.** Your Cowork and GitHub Copilot credits and your Azure costs now have a page of their own, under You. Click any meter in the menu to get there.
- **Your time, wherever you are.** Work patterns and every time WorkStation shows now follow your computer's time zone, not Sydney's.
- **Tidier Settings and setup.** Settings is grouped, and each group folds away; setup tells you what it's doing while you wait.

## 0.5.4

- **Meet the conductor.** WorkStation has a new look.
- **What's new, after every update.** Like this: each time you update, WorkStation tells you what's changed since your version.
- **Something to read while you wait.** Meeting prep and the other longer jobs now say what they're doing, with a handy tip (or a fact) while you wait.

## 0.5.3

- **Smoother setup for colleagues.** Choosing a subscription shows its progress, and connections no longer say they failed when they worked.

## 0.5.2

- **WorkStation tells you when there's a new version.** No more checking the shared folder: a note appears in the menu, with what's new.

## 0.5.1

- **A tidier menu.** Pages are grouped by what you're doing, with icons, and "About me" is now your **Profile**.
- **Tag themes yourself.** Mark a conversation or Copilot session with a theme as well as its topic, and WorkStation keeps your choice.

## 0.5.0

- **Start in Copilot.** Asks that Copilot could help with get a ✨: one click gives you a ready-made prompt with the context and links.
- **Your Copilot sessions, sorted by client.** The new **Copilot** page matches your Copilot Chat conversations and Cowork tasks to your clients and topics.
- **Arrange Today your way.** Put each section where you want it, and choose which lists start open.

## 0.4.1

- **Keep an eye on your Azure credit.** See what your subscription has cost this month, and whether it's on course to run over.

## 0.4.0

- **Less scrolling.** Conversations are grouped by week, and Today's sections can be moved or hidden.
