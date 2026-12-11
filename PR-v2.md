Based on 0.9.4 (`68df7a8`). This PR contains both rounds of Looks Done changes.

## What people will see

- **The proof sits beside each suggestion.** Asked of me and Review now show the saved quote behind "Looks done", who wrote it and a link to the conversation. Reading the evidence no longer takes a click.
- **Credit for work someone else did.** When a teammate did the work, the item goes under "May no longer be needed" with their name, separate from "Looks done". It stays out of Done all.
- **A cancelled meeting doesn't close the work.** If the only evidence is a meeting cancellation, the item stays open: "Meeting cancelled. Work still open." Mixed cancellation evidence goes to individual review and stays out of Done all.
- **Incomplete checks are visible.** Missing, duplicated or malformed AI replies and invalid references are counted apart from completed checks. Valid answers in the same reply are kept. "Check what I've done" retries incomplete items, oldest first. Raw model replies are never shown.
- **Done clears one item.** **Mark item done** (or **c**) clears just the request or promise you picked, with a 12-second Undo (**u**). Clearing a whole conversation sits behind an explained **Conversation actions** button.
- **Honest lists.** Counts wait for real results. A failed load offers Retry. Narrow windows get a scrollable Menu.
- **Every citation must belong.** Looks Done withholds a suggestion if any citation is malformed or belongs to another item.

## Prompt

A stricter Looks Done wording ships as a frozen candidate only. It covers cancelled meetings, who did the work and direct evidence. It is reachable only through the dry-run script's `--preview-prompt` flag. The production check keeps the current prompt and rejects a substituted template. Its comparison with the current prompt has not run yet.

## Risks and boundaries

- Cancellation detection is a narrow English pattern. Paraphrases, cancellations in another conversation and subtle reversals can slip past it.
- The first reference is not always the strongest. AI explanations can still credit the wrong person. The UI never infers who did the work from a message's author.
- The conversation checkbox, bulk controls and x/e/a/d shortcuts go away on Asked of me. Conversation actions have no Undo.
- A bad citation can suppress a useful suggestion until the next check.
- No Windows app or live mailbox test.

## Checks

- Python 3.12 with SQLite, `python -m pytest -q`: **866 passed, 11 skipped, 6 failed**. The same 6 fail on 0.9.4 (807 passed): three Windows data-protection tests and three date-sensitive tests.
- `npm --prefix frontend run build -- --configLoader runner` passes TypeScript and Vite.
- Headless WebKit (playwright-core 1.61.1) on a fresh fictional demo per script: **46/46**. The new `scripts/demo/check-looks-done.js` has 20 checks: source links, attributed work, cancellation, partial replies, manual retry, multi-source and legacy answers, a 390 px view and the Schedule controls. The existing Asked of me (9), usability (8), polling (1) and refresh-frequency (8) checks also pass.

## Screenshots (fictional demo data)

**Before: Review**

![Before: Review](https://raw.githubusercontent.com/jernejk/WorkStation/pr-assets-looks-done/looks-done/v2/before-review.png)

**After: the quote beside the suggestion**

![After: Review](https://raw.githubusercontent.com/jernejk/WorkStation/pr-assets-looks-done/looks-done/v2/after-review.png)

**Credit for a teammate's work**

![Credit](https://raw.githubusercontent.com/jernejk/WorkStation/pr-assets-looks-done/looks-done/v2/after-credit.png)

**Meeting cancelled, work still open**

![Cancellation](https://raw.githubusercontent.com/jernejk/WorkStation/pr-assets-looks-done/looks-done/v2/after-cancellation.png)

**An incomplete check**

![Incomplete](https://raw.githubusercontent.com/jernejk/WorkStation/pr-assets-looks-done/looks-done/v2/after-incomplete.png)

A short tour: https://workstation-looks-done.surge.sh

🤖 Generated with [Claude Code](https://claude.com/claude-code)
