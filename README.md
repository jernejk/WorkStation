# WorkStation review guide

[Download the 64-second video](https://raw.githubusercontent.com/jernejk/WorkStation/pr-assets-review-3bc56f0/WorkStation.mp4) or [open the overview poster](Overview.png). The silent video has onscreen captions and chapter markers. All screens use fictional data.

| Start | Change | Issue | View |
| ---: | --- | --- | --- |
| 0s | [Today shows the whole request and its due date](https://github.com/jernejk/WorkStation/pull/31) | [#16](https://github.com/jernejk/WorkStation/issues/16) | [PNG](pr-31.png) · [GIF](pr-31.gif) · [MP4](https://raw.githubusercontent.com/jernejk/WorkStation/pr-assets-review-3bc56f0/pr-31.mp4) |
| 8s | [Email drafts match the reply type and your edits](https://github.com/jernejk/WorkStation/pull/29) | [#8](https://github.com/jernejk/WorkStation/issues/8) | [PNG](pr-29.png) · [GIF](pr-29.gif) · [MP4](https://raw.githubusercontent.com/jernejk/WorkStation/pr-assets-review-3bc56f0/pr-29.mp4) |
| 24s | [Start in Copilot keeps the links you choose](https://github.com/jernejk/WorkStation/pull/30) | [#9](https://github.com/jernejk/WorkStation/issues/9) | [PNG](pr-30.png) · [GIF](pr-30.gif) · [MP4](https://raw.githubusercontent.com/jernejk/WorkStation/pr-assets-review-3bc56f0/pr-30.mp4) |
| 38s | [History retries the failed week](https://github.com/jernejk/WorkStation/pull/28) | [#26](https://github.com/jernejk/WorkStation/issues/26) | [PNG](pr-28.png) · [GIF](pr-28.gif) · [MP4](https://raw.githubusercontent.com/jernejk/WorkStation/pr-assets-review-3bc56f0/pr-28.mp4) |
| 46.5s | [Today loads less JavaScript](https://github.com/jernejk/WorkStation/pull/32) | [#27](https://github.com/jernejk/WorkStation/issues/27) | [PNG](pr-32.png) · [GIF](pr-32.gif) · [MP4](https://raw.githubusercontent.com/jernejk/WorkStation/pr-assets-review-3bc56f0/pr-32.mp4) |
| 55s | [A repeatable test day at Eastfield](https://github.com/jernejk/WorkStation/pull/34) | [#33](https://github.com/jernejk/WorkStation/issues/33) | [PNG](pr-34.png) · [GIF](pr-34.gif) · [MP4](https://raw.githubusercontent.com/jernejk/WorkStation/pr-assets-review-3bc56f0/pr-34.mp4) |

The recordings show the web app with local stand-ins for Outlook and Copilot. The diagrams explain a failed history step and the production script measurements. The comparison uses the fork’s main branch at `3bc56f0`.

## Try the fictional data

On the [testing branch](https://github.com/jernejk/WorkStation/pull/34), use the project’s Python environment and built frontend. From the repository root, run

```powershell
.venv\Scripts\python.exe scripts\demo\serve.py --testing
```

In **Asked of me**, choose **Eastfield handover** and expand **No date**. Restart the demo to reset it. Leave off `--testing` to keep the usual demo.

## Test the changes together

The Eastfield example also exercises [Today](https://github.com/jernejk/WorkStation/pull/31), [email drafts](https://github.com/jernejk/WorkStation/pull/29) and [Start in Copilot](https://github.com/jernejk/WorkStation/pull/30). The screens below show all six changes applied locally.

![The full Eastfield check and its due date fit at both 1280 and 390 px. Reply all switches from Aisha to three recipients. The two files share a single link.](Eastfield.png)

The completed supervisor check comes first in the conversation. The next open request appears on Today. Reply all hides the stale save action until the recipients are refreshed. Copying the prompt includes the shared attachment link once and the latest email link once.

## Visual guide

### [Today shows the whole request and its due date](https://github.com/jernejk/WorkStation/pull/31)

![Before, two requests in Needs you were cut off. After, both requests and due dates are readable at 1280 px and wrap at 390 px. The subject and topic appear below.](pr-31.png)

<details>
<summary>Compare the desktop and narrow layouts (8 seconds)</summary>

These are the same two requests in the fictional demo, captured on the fork’s main branch and with the change applied.

![Compare the desktop and narrow layouts](pr-31.gif)

</details>

### [Email drafts match the reply type and your edits](https://github.com/jernejk/WorkStation/pull/29)

![Switching from Reply to Reply all pauses saving until the draft is rewritten or restored. Editing a saved reply offers Save changes, which creates a separate Outlook draft.](pr-29.png)

<details>
<summary>Watch Reply all and Save changes (16 seconds)</summary>

Watch the recipients change, then see what happens when the greeting changes after a save. The demo uses fictional mail and a local stand-in for Outlook.

![Watch Reply all and Save changes](pr-29.gif)

</details>

### [Start in Copilot keeps the links you choose](https://github.com/jernejk/WorkStation/pull/30)

![In the pricing example, one conversation and three files produced zero links in the original prompt and all four after the change. Edited prompts can omit a link by choice.](pr-30.png)

<details>
<summary>Watch link selection and manual copying (14 seconds)</summary>

This recording removes the pricing link and switches it back on. A simulated clipboard failure then shows how to copy the full prompt by hand.

![Watch link selection and manual copying](pr-30.gif)

</details>

### [History retries the failed week](https://github.com/jernejk/WorkStation/pull/28)

![Before, a save error dropped week two while History continued to week three. With this fix, History saves week two on retry before moving on. Previously missed mail stays unchanged.](pr-28.png)

<details>
<summary>See the failed week retried (8.5 seconds)</summary>

This example follows three weeks of mail. The same rule applies to Teams chats. The fix protects future runs only.

![See the failed week retried](pr-28.gif)

</details>

### [Today loads less JavaScript](https://github.com/jernejk/WorkStation/pull/32)

![JavaScript on Today fell from 696,368 to 440,670 bytes, down 36.7%. Requests rose from two to six. Opening Ask for the first time added 14,155 bytes. Load time was not measured.](pr-32.png)

<details>
<summary>Watch the JavaScript breakdown (8.5 seconds)</summary>

The chart uses the refreshed baseline `3bc56f0` and includes shared scripts. It measures bytes and requests. Load time remains unmeasured.

![Watch the JavaScript breakdown](pr-32.gif)

</details>

### [A repeatable test day at Eastfield](https://github.com/jernejk/WorkStation/pull/34)

![Run the fictional demo with --testing for four open requests and one completed request. Two attachments share a message link, and Reply all includes three recipients.](pr-34.png)

<details>
<summary>See what the testing option adds (9 seconds)</summary>

Choose Eastfield handover under Asked of me and expand No date. The four open requests cover overdue, today, next workday and undated cases.

![See what the testing option adds](pr-34.gif)

</details>

