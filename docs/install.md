# Installing WorkStation

WorkStation runs on your own Windows PC. Every 15 minutes by default it gathers what's happened across your Microsoft 365 work,
sorts it by client and topic, and works out what needs you, what you're waiting on and what you promised.

You can connect Microsoft 365 [two ways](outlook-sign-in.md): **Sign in with Microsoft** (Outlook mail and calendar) or a
**Logic App in your Azure subscription** (Outlook, Teams, files, tasks and more). With the Logic App, setting up takes
about **30 minutes** the first time:

1. Check you have what you need.
2. Install the app.
3. Go through WorkStation's own setup.

> **Your data stays yours.** Everything WorkStation collects is stored on your PC. A Logic App only passes requests
> through and keeps no content, and the AI model is your own. WorkStation can read your Microsoft 365 data but can't
> change it, apart from things you turn on yourself. See [PRIVACY.md](../PRIVACY.md).

**Contents**

1. [What you need](#1-what-you-need)
2. [Install](#2-install)
3. [Set up WorkStation](#3-set-up-workstation)
4. [How WorkStation runs](#4-how-workstation-runs)
5. [Updating](#5-updating)
6. [Uninstalling](#6-uninstalling)
7. [Using your own AI model](#7-using-your-own-ai-model)
8. [If something goes wrong](#8-if-something-goes-wrong)

## 1. What you need

| You need | Why, and what's enough |
| --- | --- |
| **A Windows 10 or 11 PC with Microsoft Edge** | WorkStation installs just for you. No admin rights are needed. |
| **Your Microsoft 365 account** | WorkStation reads it as you, with your permissions. The Logic App needs a work account. |
| **An AI provider** | Azure AI Foundry, GitHub Copilot or ChatGPT. |

Then one of these, depending on the way you choose:

| Way | You need |
| --- | --- |
| **Sign in with Microsoft** | An [Application (client) ID](outlook-sign-in.md#2-get-an-application-client-id) from your IT team or your own app registration. Your organisation may need to approve it. No Azure subscription is needed for the connection. |
| **Logic App** | An Azure subscription where you're Owner or Contributor. Setup creates the resource group, the Logic App, its connections and, if you want it, the AI model. |

**What it costs.** With the Logic App and an Azure AI model, typically a few dollars a month in all:

- **Logic App:** a Consumption plan, charged per run. WorkStation calls it during collection (every 15 minutes by default; adjustable in Settings), which
  comes to cents or a few dollars a month.
- **AI model:** charged per token. Typical use is a few dollars a month, depending on how much mail and chat you have.

**Pick a region** close to you. Setup puts the Logic App and the AI model there. Azure AI Foundry isn't offered in
every region (there's none in Australia Southeast, for example), so if yours doesn't have it, setup puts the AI model
in the nearest region that does and says so.

> **New subscriptions start on a smaller AI model.** Microsoft puts each subscription on a Foundry quota tier, and new
> ones start on the Free Tier. That tier doesn't include gpt-6.1-sol (the model WorkStation is built with), only
> smaller ones such as gpt-5-mini. Setup checks your tier and creates the best model it allows. WorkStation checks again
> every day and moves you to gpt-6.1-sol by itself once your subscription has it.

## 2. Install

1. Download **`WorkStation-Setup-<version>.exe`** from the
   [latest release](https://github.com/loryanstrant/WorkStation/releases/latest) and run it.
2. If Windows says **"Windows protected your PC"**, choose **More info** and check the publisher before choosing
   **Run anyway**. New release builds use Azure code signing; earlier downloads are unchanged, and signing does not
   guarantee that SmartScreen warnings disappear ([CODE_SIGNING_POLICY.md](../CODE_SIGNING_POLICY.md)).
3. Choose your options:
   - **A desktop shortcut**: handy for opening WorkStation.
   - **Start WorkStation when I sign in**: ticked, and best left that way. WorkStation only collects while it's running,
     so if it doesn't start when you sign in, nothing is collected until you open it. It starts quietly in the tray.
     You can change it later from the tray. (Upgrading keeps whatever you chose there.)

   <img src="images/install/installer-tasks.png" alt="The installer's options: a desktop shortcut, and starting WorkStation at sign-in" width="560">

4. Read the **Privacy** page. WorkStation sends daily usage counts and a random installation ID, never names or
   content. The ID links reports across days and survives updates. Reporting is on unless you turn it off: once
   WorkStation is installed, go to **Settings → Privacy**. Any existing ID stays on your PC for reuse if reporting
   is turned back on.

   <img src="images/install/installer-privacy.png" alt="The installer's privacy page" width="560">

5. Choose **Install**. It installs just for you, in `%LOCALAPPDATA%\Programs\WorkStation`. When it finishes,
   WorkStation opens in its own window and starts its setup.

## 3. Set up WorkStation

Setup is a few short steps. You can stop and come back; it remembers where you got to.

### Choose how to connect Microsoft 365

The first page puts the two ways side by side: **Sign in with Microsoft** and **Logic App in your Azure subscription**.
Neither is chosen for you; pick one and choose **Continue**. The pages after it depend on your choice, and you can go
back, or change later in **Settings → Connection and accounts**.

- **Sign in with Microsoft:** see [the next section](#with-direct-sign-in-sign-in-with-microsoft), then go on to
  [the AI model](#step-4-ai-model).
- **Logic App:** follow steps 1 to 3.

### With direct sign-in: sign in with Microsoft

Paste your **Application (client) ID** (and the tenant ID, if the registration is for one organisation), then choose
**Sign in with Microsoft** and finish in your browser. If an administrator has to approve it, WorkStation gives you a
link to send them. [Connecting Microsoft 365](outlook-sign-in.md) has the detail.

### Step 1: Start

Choose **Set up WorkStation**, or **Restore from a backup** if you're moving to a new PC or starting again after a
problem.

**Restoring:**

1. Choose the folder that holds **WorkStation backups**. OneDrive and Google Drive folders found on this PC are offered
   by name. On a new PC, sign in to the sync app first and let it finish syncing, or make the folder available offline.
2. Enter your recovery passphrase, then pick a backup by its PC name, date and time.
3. Choose **Restore this backup**. First tick that it replaces everything WorkStation has on this PC. WorkStation
   checks the whole backup before changing anything.
4. **Restored** lists what to reconnect. Sign-ins and keys are never in a backup, so setup takes you through only those
   steps, starting with Microsoft 365. Connect the same Microsoft 365 account: with a different one, nothing is
   collected.

A backup made by a newer WorkStation needs you to update first.

### Step 2: Sign in to Azure

Choose **Sign in to Azure**. Your browser opens. Sign in with the account that has your Azure subscription, then come
back to WorkStation.

<img src="images/setup/1-sign-in.png" alt="Setup step 2: sign in to Azure" width="720">

### Step 3: Create your proxy

Pick your subscription, keep the suggested resource group name (**WorkStation**) and choose the region closest to you,
then **Create the proxy**. The regions are the ones your subscription can use for the proxy, grouped by area, with the
one nearest you (from your time zone) already chosen. WorkStation creates the Logic App and its connections in a minute
or two. There's nothing to build by hand.

<img src="images/setup/2-proxy.png" alt="Setup step 3: subscription, resource group and region" width="720">

### Step 4: Connect your Microsoft 365 data

Choose **Connect** on each item and sign in as yourself, with your **work** account. Each one opens a sign-in tab that
closes itself when it's done, and the item gets a tick.

- If **Connect** doesn't work for one, use its **portal** link. In the Azure portal choose **Edit API connection**,
  then **Authorize**, sign in, and **Save**.
- You don't have to connect everything. Anything not connected is skipped, and you can come back to it later.

<img src="images/setup/3-connections.png" alt="Setup step 4: connect each Microsoft 365 connection" width="720">

### Step 5: AI model

Choose a provider here or later in **Settings → WorkStation → AI model**. Check your organisation allows the provider
to receive your work content, including automatic analysis. This choice only changes the model, not how you connect to
Microsoft 365. With direct sign-in and no Azure setup, use GitHub Copilot, ChatGPT or an Azure deployment you already
have.

**GitHub Copilot**

1. Choose **GitHub Copilot**. On the personal account with your Copilot seat, [create a fine-grained token](https://github.com/settings/personal-access-tokens/new).
   Under **Account permissions**, add **Copilot Requests**. No private repository access is needed.
2. Paste the token and choose **Load models**. The first time, the Copilot SDK downloads its runtime from GitHub.
   Your organisation must allow Copilot CLI. The read-only token for the credits display in step 7 is separate.
3. Choose a model and select **Test and save**. The test uses a short sample question. If it fails, check access,
   the token expiry and remaining credits. WorkStation keeps the old provider until the test succeeds.
4. To switch back, choose **Azure AI Foundry** and save your Azure settings. A previous deployment and key are
   kept for you. The collector picks up changes within a minute when idle.

**ChatGPT**

1. Choose **ChatGPT** and **Continue with ChatGPT**. In the browser, select the account and workspace approved
   for your work and allow WorkStation to use your plan. You need an [eligible ChatGPT plan](https://developers.openai.com/siwc/token-sharing-open-source).
2. Return to WorkStation, choose **Load models**, pick one and select **Test and save**. The test uses a short
   sample question. WorkStation sends work content only once you save. Analysis and Ask share your plan allowance.
3. Check [ChatGPT usage](https://chatgpt.com/settings/usage) for limits. Changing provider keeps the sign-in
   available. To disconnect, choose **ChatGPT** and **Sign out**. If ChatGPT was active, analysis uses simpler
   rules until you save a model again. To change accounts, sign out and choose **Use another account**.

**Claude Code (your Claude plan)**

1. [Install Claude Code](https://code.claude.com/docs/en/setup). WorkStation runs your copy; it doesn't include,
   download or update it.
2. Choose **Claude Code (your Claude plan)**. If it isn't signed in, choose **Sign in**. Claude Code opens in its own
   window and you sign in with Anthropic in your browser; WorkStation notices when you're done. You can also run
   `claude auth login` in a terminal, then **Check again**. See
   [how Claude Code signs in](https://code.claude.com/docs/en/authentication).
3. Choose a model, or **Another model** to type its name, and select **Test and save**. The test uses a short sample
   question. WorkStation keeps the old provider until the test succeeds.
4. Use counts towards your own plan's limits, and automatic analysis can use a lot. If Claude Code is using an API
   key, WorkStation says so, and that key is billed instead. What Anthropic does with your data depends on your kind
   of account: see its [data usage](https://code.claude.com/docs/en/data-usage) and
   [legal and compliance](https://code.claude.com/docs/en/legal-and-compliance) pages.

With Claude Code, Ask can't read images or save memories. To stop WorkStation using it, choose **Disconnect**. You
stay signed in to Claude Code.

**Claude API key (pay as you go)**

1. [Create an API key](https://platform.claude.com/settings/keys) in the Claude Console. Anthropic bills what you use,
   separately from any Claude plan.
2. Choose **Claude API key (pay as you go)**, paste the key and choose **Load models**.
3. Choose a model (Claude Opus 5.5 is listed first) and select **Test and save**. The test uses a short sample
   question. WorkStation keeps the old provider until the test succeeds.
4. Automatic analysis can use a lot, so keep an eye on use and cost in the Claude Console. Anthropic's
   [pricing](https://platform.claude.com/docs/en/about-claude/pricing),
   [commercial terms](https://www.anthropic.com/legal/commercial-terms) and
   [API data retention](https://platform.claude.com/docs/en/manage-claude/api-and-data-retention) apply.

With an API key, Ask reads images and saves memories as it does with Azure. To stop WorkStation using the key, choose
**Remove the key**.

**Azure AI Foundry**

With the Logic App setup, WorkStation shows your subscription's quota tier and the model it will create. Choose **Create
my AI model**. In a
minute or so it creates the resource, deploys the model, tests it and saves it. The key is encrypted, so only your
Windows account on this PC can read it.

- On the **Free Tier** it starts with **gpt-5-mini**, and moves to **gpt-6.1-sol** when your subscription has it.
- If Foundry, or a model WorkStation can use, isn't in your proxy's region, it uses the nearest region that has one
  and tells you which. The proxy stays where you put it.
- If your subscription has no quota for any model yet, it says so, with a link to request some. Choose **Skip for
  now** and add the model later.
- Using your own model? Paste its endpoint, deployment name and key under **Or use an existing Azure deployment**, then **Test and
  save** (see [section 7](#7-using-your-own-ai-model)).

<img src="images/setup/4-model.png" alt="Setup step 5: the AI model" width="720">

### Step 6: Your work browser

Tick your **work** Edge profile. WorkStation uses its history to show the documents and pages you use for each client.
Leave personal profiles unticked; they're never read.

Optional: **Set up the Edge extension**, for your Copilot Cowork credits and your Copilot sessions. WorkStation opens
Edge's Extensions page in your work profile and copies the extension's folder:

1. Turn on **Developer mode**.
2. Choose **Load unpacked**.
3. Paste (Ctrl+V) into the Folder box and choose **Select Folder**.

Setup shows a tick as soon as the extension is loaded.

<img src="images/setup/5-browser.png" alt="Setup step 6: tick your work Edge profile" width="720">

### Step 7: GitHub Copilot credits (optional)

Only if you use **GitHub Copilot**. WorkStation can show the premium requests you've used, what's left, and whether
your pace will last until they reset:

1. Sign in to GitHub as the account with your Copilot seat, and choose **Make a GitHub token**. GitHub opens with the
   only permission WorkStation needs (**Plan: read-only**) already chosen.
2. Choose **Generate token** and copy it.
3. Paste it into WorkStation and choose **Test and save**. WorkStation checks it with GitHub before keeping it,
   encrypted.

No GitHub Copilot? Choose **Skip: I don't use GitHub Copilot**.

<img src="images/setup/6-github.png" alt="Setup step 7: GitHub Copilot credits" width="720">

### Step 8: Your organisation

With the Logic App, WorkStation fills in your organisation's name from your sign-in (with direct sign-in, check or type
it), so it can tell colleagues from clients and partners.
Add any other email domains your colleagues use, and any partners you work alongside (a vendor or subcontractor, say),
then **Save and continue**. You can change these later in **Settings**.

<img src="images/setup/7-organisation.png" alt="Setup step 8: your organisation and partners" width="720">

### Step 9: Make it yours

Choose the theme and text size, your working hours and days, the day weeks start on, and the English WorkStation's AI
writes in, then **Save and continue**. All of them can be changed later in **Settings**.

<img src="images/setup/8-make-it-yours.png" alt="Setup step 9: theme, working hours and language" width="720">

### Step 10: Backup (optional)

WorkStation can save an encrypted copy of your work once a day. Choose the folder, type a recovery passphrase of at
least 12 characters twice, and choose **Turn on daily backup**. The first backup starts straight away. **Keep the
passphrase somewhere safe**, such as a password manager: you need it to restore, and nobody can recover it.

Or choose **Not now**. You can turn it on later in **Settings → WorkStation → Backup**. What's in a backup, and what
isn't, is in [PRIVACY.md](../PRIVACY.md#backup-and-restore).

### Step 11: All set

Choose how far back WorkStation should go: **the last two weeks**, **90 days** (the default) or **a year**. Then
choose **Start collecting**. The first collection reads the last two weeks, so give it a few minutes. Anything older
comes in the background between collections, and you can fetch more at any time in **Settings → History**.

<img src="images/setup/9-done.png" alt="Setup step 11: choose how far back, and start collecting" width="720">

Next: [Getting started](getting-started.md) covers your first day and a daily routine.

## 4. How WorkStation runs

- **It lives in the tray**, near the clock. Closing its window doesn't stop it; it keeps collecting in the background.
- **It only collects while it's running**: at your saved refresh interval (15 minutes by default), and straight away when you choose **Collect now** in the
  tray. There's no Windows service. If you quit it, or your PC is off or asleep, nothing is collected, and it catches
  up next time.
- **Keep it starting at sign-in**: right-click the tray icon and tick **Start when I sign in**.
- **The Logic App does nothing on its own.** It has no schedule; it only runs when WorkStation calls it.
- **Tray menu**: Open WorkStation, Collect now, Set up the Edge extension, Start when I sign in, Open app folder, Quit.
- **Changing things later**: **Settings → Connection and accounts** holds how you connect to Microsoft 365, your GitHub
  token and Edge profiles, and **Run setup again** starts setup over. **Settings → Backup** turns daily backup on or off.
  **Settings → AI model** shows the model WorkStation keeps up to date.

### Optional: Copilot sessions and Cowork credits

With its Edge extension, WorkStation can show how many Microsoft 365 Copilot Cowork credits you and your group have
used, and list your Copilot Chat conversations and Cowork tasks on its **Copilot** page:

1. If you didn't in setup, right-click the tray icon and choose **Set up the Edge extension**.
2. Turn on **Developer mode**, choose **Load unpacked**, paste the folder path and choose **Select folder**.
3. Open [Cowork](https://copilot.cloud.microsoft/cowork) on the days you use it. The numbers appear in **Settings**
   within a minute.

The extension only passes on the credit numbers, and the titles, times and Cowork progress summaries of your sessions,
to WorkStation on your PC. It never passes on your prompts or Copilot's answers. Edge only installs extensions from
outside its store by hand or by IT policy, so these clicks can't be automated. New versions of the extension arrive
with WorkStation and take effect when Edge restarts.

## 5. Updating

WorkStation checks for a new version once a day (or choose **Check now** on **About**). When there's one, it downloads
just the files that changed, in the background, and checks each one. Then the bottom of its menu says **Version … is
ready**.

1. Choose **Update now**, in the menu or in **About → Version and updates**, which also shows what's new.
2. WorkStation closes, puts the new version in place and opens again in about a minute, then shows what's new.
   **Everything is kept**: your data, settings, keys and connections.

By default it doesn't wait for you: it installs a ready update when it starts after you sign in to Windows, or after
you've been away for 15 minutes. **About → Version and updates** turns that off.

If the new version doesn't start, WorkStation goes back to the version you had and says why. The installer always
works too: download it from the [releases page](https://github.com/loryanstrant/WorkStation/releases) and run it. It
closes WorkStation, upgrades it in place and opens it again. A few versions say they need the installer; WorkStation
tells you when that's the case.

Occasionally a version asks for one more step, and says so in what's new:

- **Reload the Edge extension**: open `edge://extensions` and choose **Reload** on WorkStation, or restart Edge.
- **Update the proxy**: open **Settings → Connection and accounts** and choose **Run setup again**.

## 6. Uninstalling

1. Windows **Settings → Apps → Installed apps → WorkStation → Uninstall**.
2. Your data stays in `%LOCALAPPDATA%\WorkStation\app`. Delete that folder to remove it too.
3. If you used a Logic App, delete the **WorkStation** resource group in the Azure portal (the Logic App, its
   connections and the AI model), so nothing keeps costing.
4. If you signed in with Microsoft,
   [remove the permission](outlook-sign-in.md#5-change-ways-disconnect-and-remove-access).
5. If you turned on backup, the backups stay where you saved them. Delete the **WorkStation backups** folder if you no
   longer want them.

## 7. Using your own AI model

Setup creates the AI model for you, so this section is only for using a model you already have, or one someone has
given you an endpoint and key for.

| Setting | Use |
| --- | --- |
| Model | **gpt-6.1-sol**, the model WorkStation is built and tested with. **gpt-6-sol** or **gpt-5.6-sol** also work: any model with the **Responses API** and **reasoning**. |
| Deployment type | **Global Standard**: pay per use, and the most capacity. |
| Capacity | **At least 100K tokens per minute**, or 250K if you can. WorkStation analyses up to 6 conversations at once. |
| Reasoning effort (in WorkStation) | **Low**, the default. Higher is slower and costs more, for little gain. |

With Global Standard, your data is stored in the region you choose, but the model may run in any region it's offered
in. If you need processing kept in one geography, choose a **Standard** (regional) deployment instead, where the
model is offered that way. Capacity is usually lower.

To create one:

1. Go to [ai.azure.com](https://ai.azure.com) and sign in with the account that has your subscription.
2. Create a Foundry resource in your subscription, in a new resource group, in your region.
3. In **Models + endpoints**, deploy **gpt-6.1-sol** as **Global Standard**, keeping the deployment name the same as
   the model.
4. Copy the **endpoint**, the **API key** and the **deployment name**.

The endpoint WorkStation needs ends in `/openai/v1`, like `https://<your-resource>.services.ai.azure.com/openai/v1`.
If the portal shows one without it, add it. Paste all three into setup's AI model page, or **Settings → AI model**;
WorkStation tests them before saving.

If the deployment says there's **not enough quota**, lower the capacity (50K still works, just more slowly at first),
or try another region; **East US 2** and **Sweden Central** usually have the most. You can see and request quota in
the Foundry portal under **Quota**.

> **Keep the key private.** Anyone with it can use your model at your cost. Paste it straight into WorkStation, which
> keeps it encrypted.

## 8. If something goes wrong

| What you see | What to do |
| --- | --- |
| "Windows protected your PC" | Choose **More info → Run anyway** ([section 2](#2-install)). |
| Azure sign-in doesn't come back to WorkStation | Finish signing in in the browser, then go back to WorkStation; it notices within a few seconds. If it's still waiting, choose **Sign in to Azure** again. |
| "Create the proxy" fails | The message says why. Usually the account can't create resources in that subscription, or the resource group name is taken. |
| A connection won't connect | Use its **portal** link: **Edit API connection → Authorize → Save**. |
| Direct sign-in doesn't finish, needs approval or has ended | See [Connecting Microsoft 365](outlook-sign-in.md#6-if-something-goes-wrong). |
| "Create my AI model" fails | **No quota**: your subscription can't deploy any model WorkStation uses yet; request quota from the link, or skip and add a model later. **Forbidden** or **policy**: the account can't create AI resources in that subscription; use another subscription or your own model. |
| The AI model test fails | **401**: wrong key. **404**: wrong endpoint or deployment name (the endpoint must end in `/openai/v1`). **429**: not enough quota; raise the deployment's capacity. |
| Nothing new appears | Check WorkStation is running (the tray icon), then **Collect now**. Connections can need signing in again after a password change; **Run setup again** shows which. |
| A red **Microsoft 365 needs signing in again** banner | The Logic App's connections have lost their sign-in, so nothing is being collected. Follow the banner's link to your WorkStation resources in the Azure portal; for each API connection showing **Error**, choose **Edit API connection → Authorize → Save**. Then **Check again**. The tray says so too, once. |
| A backup didn't finish | **Settings → Backup** says why. Check the folder is there, the drive is connected, there's free space and the sync app is running, then **Back up now**. Today shows a notice after a few days without a good backup. |
| "The backup is damaged or incomplete" | Wait for the sync app to finish, or make **WorkStation backups** available offline, then try again or pick an earlier backup. Nothing on the PC is changed. |
| "That recovery passphrase doesn't match" | Check the folder and the passphrase. There's no way to recover a forgotten passphrase: turn backup off and on again to start new backups with a new one. |
| Anything else | See [SUPPORT.md](../SUPPORT.md). The release's `collect-diagnostics.ps1` gathers what's useful, and tray → **Open app folder** → `logs` has WorkStation's log. |
