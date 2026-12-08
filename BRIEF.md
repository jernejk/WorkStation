# Done video: Schedule (WorkStation, issue #11)

- **Mode:** done (one change), 20–30 s.
- **Audience:** the WorkStation maintainer and reviewers of the Schedule pull request.
- **One takeaway:** "After the holidays" becomes a dated reminder, and Block time finds and books time to do the work,
  with a colleague's availability and no one invited.
- **Viewing width:** a GitHub PR page on a laptop; must still read at 844 px landscape on a phone.
- **Brand:** WorkStation's own look (its dark UI and logo, from the repo). Personal template shape: title card, rail
  at the bottom, end card with the PR number, a one-line outro and the URL. No personal name or likeness.
- **Evidence class (every scene):** `Local build · demo data · Microsoft 365 simulated`. The demo world
  (scripts/demo/world.py) is fictional; scripts/demo/serve.py stands in for Microsoft 365 and the AI model, refuses any
  network connection, and the booking goes to a stand-in calendar (world.FakeMcp). Nothing is shown as shipped or live.
- **Outputs:** `schedule-done.mp4` (silent master), `schedule-done-web.mp4` (small web copy), `schedule-done.jpg`
  (poster), `REVIEW.md`. No music: no licensed bed is approved for this brand, so the film is silent.

## Claim table

| id | on screen | value | source | class | qualifier |
|---|---|---|---|---|---|
| C1 | Suggested · Mon, 4 Jan, 9:00 am | "after the holidays", said in December → first working day of January (1 Jan never; 2–3 Jan 2027 a weekend) | saw/schedule_dates.py `first_working_day`; tests/test_schedule_dates.py | Local build | demo data |
| C2 | Assumed: your first working day after New Year | `Cue.why` for the holidays rule | saw/schedule_dates.py `_raw` | Local build | demo data |
| C3 | Only you see this. Nothing is sent to Dana… | Remind me writes `scheduled_item` only | saw/schedule.py `remind` | Local build | — |
| C4 | Everyone free · Mei: free | stand-in free/busy from the demo world | scripts/demo/world.py `FakeMcp.free_busy` | Local build | Microsoft 365 simulated |
| C5 | Busy · no one invited · no Teams link | `block_event`: `attendees_addresses: []`, `isOnlineMeeting: false` | saw/mcp.py `block_event` | Local build | booking to a stand-in calendar |
| C6 | Undo (10 minutes) | `UNDO_WINDOW = 10 min` | saw/schedule.py | Local build | — |
| C7 | #11 Suggest calendar time for tasks | the issue's title, verbatim | github.com/loryanstrant/WorkStation/issues/11 | tracker | — |
| C8 | PR number and URL | from the created PR | GitHub | tracker | checked after the PR exists |

## Storyboard

| # | time | hero line | picture | hand-off |
|---|---|---|---|---|
| 1 | 0.0–2.8 | Schedule · Remind me later, or block the time to do it · #11 | title card | dissolve |
| 2 | 2.8–~12 | "After the holidays" becomes a date / Suggested from the chat. Nothing is sent. | Today → Dana's chat → ⏰ Schedule… → Suggested Mon 4 Jan → Remind me → toast | cut (page change) |
| 3 | ~12–~23 | Block time: free slots, and Mei's availability / One Busy block. No one invited. | Asked of me → Mei's item → ⏰ Schedule… → Block time → Book → toast with Undo | dissolve |
| 4 | last 4 s | PR #N · Follow up on time. Make time for the work. · URL | end card | end |

Transitions used: dissolve (card ↔ footage), the app's own page change inside the footage. Pointer glides to each
target and ripples on a real click.
