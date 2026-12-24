# Connecting Microsoft 365: two ways

WorkStation can reach your Microsoft 365 work in two ways. Both are supported, you choose, and you can change your mind
later in **Settings → Connection and accounts**. In some organisations only the Logic App works.

- **Sign in with Microsoft.** WorkStation signs in as you and reads your Outlook mail, calendar and profile straight
  from Microsoft. You don't need an Azure subscription for it.
- **Logic App in your Azure subscription.** A small relay you own reaches Microsoft 365 with your own permissions. It
  covers Outlook, Teams, files, tasks and more.

**Contents**

1. [What each way gives you](#1-what-each-way-gives-you)
2. [Get an Application (client) ID](#2-get-an-application-client-id)
3. [Sign in](#3-sign-in)
4. [If an administrator has to approve it](#4-if-an-administrator-has-to-approve-it)
5. [Change ways, disconnect and remove access](#5-change-ways-disconnect-and-remove-access)
6. [If something goes wrong](#6-if-something-goes-wrong)

## 1. What each way gives you

| | Sign in with Microsoft | Logic App in your Azure subscription |
| --- | --- | --- |
| **What you need** | An Application (client) ID from an app registration | An Azure subscription where you're Owner or Contributor |
| **Azure subscription** | Not needed for the connection | Needed |
| **IT approval** | Many organisations ask an administrator to approve it | No app registration or admin consent |
| **Cost of the connection** | No Azure resources | A Logic App, typically cents or a few dollars a month |
| **Accounts** | Work accounts, and personal Outlook.com accounts if the registration allows them | Your work account |
| **Outlook mail and calendar** | Yes | Yes |
| **Names of mail attachments** | Yes | Yes |
| **Email drafts and calendar blocks** | Yes, each off until you turn it on | Yes, each off until you turn it on |
| **Teams chats and channels, and Teams replies** | Not connected | Yes |
| **Meeting recaps** | Not connected | Yes |
| **Files, tasks and OneNote** | Not connected | Yes |
| **Viva Engage** | Not connected | Yes |
| **People's photos and directory details** | Not connected | Yes |

Pages that would otherwise look empty say what isn't connected.

Either way, you also choose an [AI model](install.md#3-set-up-workstation). With direct sign-in you can use GitHub
Copilot, ChatGPT or an Azure AI Foundry deployment you already have. Having WorkStation create an Azure model for you
is part of the Logic App setup.

## 2. Get an Application (client) ID

Microsoft only lets a registered app ask to read your mail. WorkStation doesn't have a shared registration yet, so
you need the ID of one in your organisation: ask your IT team for it, or register the app yourself.

If you're asking IT, send them this page. If you can't get an ID, use the Logic App.

### Register the app in Microsoft Entra

You need an account in a Microsoft Entra directory that's allowed to register apps. Microsoft's default lets staff do
that, but many organisations turn it off. Microsoft's own
[registration guide](https://learn.microsoft.com/entra/identity-platform/quickstart-register-app) lists what it expects
you to have.

1. Open [entra.microsoft.com](https://entra.microsoft.com) and go to **Entra ID → App registrations → New
   registration**.
2. **Name**: anything you'll recognise, such as `WorkStation`.
3. **Supported account types**:
   - **Single tenant only** for your organisation's accounts. You'll also enter your tenant ID in WorkStation.
   - **Any Entra ID Tenant + Personal Microsoft accounts** if it's for a personal Outlook.com account.
4. Choose **Register**. On the **Overview** page, copy the **Application (client) ID** and, for a single tenant, the
   **Directory (tenant) ID**.
5. Go to **Authentication** and add a redirect URI (**Add Redirect URI**, or **Add a platform** in some versions of the
   portal). Choose **Mobile and desktop applications**, enter `http://localhost` and save.
6. Go to **API permissions → Add a permission → Microsoft Graph → Delegated permissions**, and add the permissions
   below. `User.Read` is usually there already.

| Permission | What it lets WorkStation do |
| --- | --- |
| `User.Read` | Sign you in and read your profile |
| `Mail.Read` | Read your mail |
| `Calendars.Read` | Read your calendar |
| `offline_access` | Keep you signed in between collections |
| `openid`, `profile` | Know which account signed in |
| `Mail.ReadWrite` (optional) | Save drafts to Outlook Drafts, if you turn that on |
| `Calendars.ReadWrite` (optional) | Book blocks on your calendar, if you turn that on |

Don't add a client secret or certificate: WorkStation is a desktop app and doesn't use one.

These are **delegated** permissions: WorkStation can only reach what you can reach, as you, while you're signed in to
it. WorkStation never asks for `Mail.Send`.

`Mail.ReadWrite` is the smallest permission Microsoft offers for saving a draft. It would let an app change or delete
mail; WorkStation only uses it to create drafts.

## 3. Sign in

1. In WorkStation's setup, choose **Sign in with Microsoft**, then **Continue**. Already set up? Go to **Settings →
   Connection and accounts** and choose **Switch to direct sign-in**.
2. Paste the **Application (client) ID**. Enter the tenant ID or your domain if the registration is for one
   organisation only; otherwise leave it blank.
3. Choose **Sign in with Microsoft**. Your browser opens. Sign in, check the permissions and accept.
4. Come back to WorkStation. It shows who you're signed in as.

If you close the browser tab, choose **Cancel** in WorkStation and try again.

You can also put the ID in `.env` as `SAW_GRAPH_CLIENT_ID`, and setup fills it in.

The sign-in is kept on your PC, encrypted for your Windows account. It only goes to Microsoft.

## 4. If an administrator has to approve it

Many organisations don't let people approve an app that reads mail or calendars
([Microsoft's consent settings](https://learn.microsoft.com/entra/identity/enterprise-apps/configure-user-consent)).
This is expected.

1. WorkStation shows a link. Choose **Copy link** and send it to your Microsoft 365 administrator.
2. They open it, sign in and see the app and the permissions it asks for: the read permissions above, plus either write
   permission you've turned on. Approving allows the app for your organisation. Each person still only reaches their own
   mail and calendar.
3. After they approve, their browser goes to `http://localhost` and may show a page that doesn't load. That's expected.
4. Choose **Check again** in WorkStation and sign in.

An administrator can also approve it in Entra: open the app registration's **API permissions** and choose **Grant admin
consent**.

If they say no, or your organisation's rules block the sign-in, use the Logic App.

## 5. Change ways, disconnect and remove access

In **Settings → Connection and accounts → Microsoft 365**:

- **Switch to the Logic App** or **Switch to direct sign-in** at any time. What's been collected stays, and so does the
  other connection's setup. Switching to a way you haven't set up opens its setup, and nothing changes until you finish.
  Use the same Microsoft 365 account for both: with a different one, WorkStation collects nothing and tells you.
- **Disconnect** removes the saved Microsoft sign-in from your PC. If you have a Logic App set up, WorkStation uses it
  again; if not, it stops collecting until you connect again.

Disconnecting in WorkStation doesn't remove the permission you gave at Microsoft. To do that too:

- **Work account:** open [My Apps](https://myapps.microsoft.com), find the app, choose **Manage your application** and
  remove its permissions. If you can't, ask your administrator to remove it under **Enterprise apps** in Entra.
- **Personal account:** open [your account's app permissions](https://account.live.com/consent/Manage) and remove the
  app.
- If you registered the app yourself and don't need it, delete the registration too.

## 6. If something goes wrong

| What you see | What to do |
| --- | --- |
| "Microsoft sign-in didn't finish" | The browser tab was closed, or Microsoft didn't complete the sign-in. **Try again**. If Microsoft asked for an administrator's approval, send them the link shown. |
| "An administrator has to approve this" | See [section 4](#4-if-an-administrator-has-to-approve-it). |
| "Your organisation's sign-in rules blocked access" | Your organisation limits where or how you can sign in. Ask your administrator, or use the Logic App. |
| "Check the application ID, tenant and desktop redirect address" | Check the ID you pasted, the tenant for a single-tenant registration, and that the redirect URI is `http://localhost` under **Mobile and desktop applications**. If Microsoft still asks for a client secret, turn on **Allow public client flows** under **Authentication**. |
| "Choose the same Microsoft account" or "Choose the Microsoft account that owns the mailbox" | WorkStation already holds one mailbox's items. Sign in with that account. |
| "Outlook needs you to sign in again" | A password change or your organisation's rules ended the sign-in. Choose **Sign in again**. |
