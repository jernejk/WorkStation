Based on 0.9.4 (`68df7a8`).

## What people will see

- **Mark item done** or **c** clears just the request or promise you picked. An Undo notice names the item for 12 seconds. Press **u** on a list row while the latest notice is visible, or use **Done for you** later.
- Expand the row to see the full request and choose **Conversation actions** to clear the whole conversation. The effect is explained before the buttons. Keyboard focus stays in the list.
- Schedule, the **b** shortcut, time estimates and collection warnings from 0.9.4 remain available.
- **Tasks** and the other three views wait for real counts. A failed request offers Retry. Narrow windows have a scrollable Menu, search shortcuts and help that fits.
- Looks Done withholds suggestions if any citation is malformed or belongs to a different item. It still uses stored quotes in first-cited order.

## Why

The demo’s old Done selection hid a request and two promises together. The item API and action history already support a reversible, single-item change. The old evidence reader could turn a numeric 7.10 into a reference to 7.1 or silently drop a stray ID. In a prior offline replay, all 170 well-formed responses were unchanged. Adding an unrelated ID to each of 71 proposals caused the guard to reject all 71. These were artificial corruptions.

## Risks and boundaries

The conversation checkbox, bulk controls and x/e/a/d shortcuts go away on Asked of me. Explicit conversation actions still have no Undo. Changing filters clears the previous result, including quick round trips. Background refresh keeps existing rows mounted. A bad citation can suppress a useful suggestion, including a potential duplicate, until a new check. Missing or null references still allow a duplicate based on the offered pair. ID validation cannot verify meaning or attribution. No migration or change to models, prompts, batch size or past proposals. Independent confirmation of the proposed model changes has not run.

## Checks

- Python 3.12, SQLite, `python -m pytest -q` with Node on PATH. **831 passed, 11 skipped, 6 failed**. Same failures as the 807-pass baseline (11 skipped, 6 failed). Three Windows data protection checks (Copilot usage, model settings and setup) and three time-sensitive checks (background bookings, Cowork usage and Today).
- `npm --prefix frontend run build -- --configLoader runner` passed TypeScript and Vite on both versions. Existing large-chunk and AskPage import warnings remain.
- Fresh fictional demo databases, headless WebKit 26.5, playwright-core 1.61.1, Alt+Tab. **35/35** planned and **11/11** additional checks passed at 390, 800, 960, 1024 and 1280 CSS pixels. The focused demo checks also passed on separate fresh servers, **9/9** in `check-asks.js`, **8/8** in `check-usability.js` and **1/1** in `check-polling.js` under `scripts/demo/`. Schedule passed **5/5** checks on both baseline and branch, covering Remind me, conversation title, Block time via **b**, focus restoration and the narrow dialog. **69/69** browser checks on the branch. No calendar bookings were made. No external requests. Windows WebView2 remains unverified.

To repeat the focused checks, build the frontend and start `python -B scripts/demo/serve.py --tz <IANA time zone>` for each script. Call its default export with a fresh Playwright page. Stop the demo after each script to discard its database.

## Screenshots (fictional demo data)

**Mark item done, with Undo**

![Mark item done, with Undo](https://raw.githubusercontent.com/jernejk/WorkStation/pr-assets-looks-done/looks-done/pr/done.png)

**Expanded ask with Conversation actions**

![Expanded ask with Conversation actions](https://raw.githubusercontent.com/jernejk/WorkStation/pr-assets-looks-done/looks-done/pr/item.png)

**Narrow window: scrollable Menu**

![Narrow window: scrollable Menu](https://raw.githubusercontent.com/jernejk/WorkStation/pr-assets-looks-done/looks-done/pr/menu.png)

**Tasks wait for real counts**

![Tasks wait for real counts](https://raw.githubusercontent.com/jernejk/WorkStation/pr-assets-looks-done/looks-done/pr/pending.png)

**A failed load offers Retry**

![A failed load offers Retry](https://raw.githubusercontent.com/jernejk/WorkStation/pr-assets-looks-done/looks-done/pr/retry.png)

A short tour of the changes: https://workstation-looks-done.surge.sh

🤖 Generated with [Claude Code](https://claude.com/claude-code)
