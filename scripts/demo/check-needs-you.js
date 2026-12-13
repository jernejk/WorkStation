/** Pass a fresh Playwright Page and scripts/demo/serve.py's URL. Run in Brisbane and Los Angeles. */
import assert from "node:assert/strict";

export default async function checkNeedsYou(page, base = "http://127.0.0.1:8836") {
  assert.equal(new URL(base).hostname, "127.0.0.1");
  const status = await (await page.request.get(`${base}/api/status`)).json();
  assert.equal(status.me?.email, "alex.morgan@strantheavy.example", "Use the fictional demo only");
  const today = await (await page.request.get(`${base}/api/today`)).json();
  const panel = page.locator("#needs-you");
  const rows = panel.locator("[data-row]");
  const first = rows.first();
  const toggle = first.locator("button[aria-expanded]:not([data-topic-chip])");
  const fits = (locator) => locator.evaluate((el) =>
    el.clientWidth > 0 && el.scrollWidth <= el.clientWidth + 1 && el.scrollHeight <= el.clientHeight + 1);
  const checkWidth = async () => {
    for (const selector of ["html", "main", "#needs-you", "#needs-you [data-row]"]) {
      assert(await page.locator(selector).evaluateAll((els) => els.length && els.every((el) =>
        el.scrollWidth <= el.clientWidth + 1)), `Horizontal overflow in ${selector}`);
    }
  };

  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto(base);
  await first.waitFor();
  const all = panel.getByRole("button", { name: /^Show all / });
  if (await all.count()) await all.click();
  assert.equal(await rows.count(), today.needs_me.length);
  for (const width of [1280, 390]) {
    await page.setViewportSize({ width, height: 844 });
    await checkWidth();
    for (const [i, thread] of today.needs_me.entries()) {
      const row = rows.nth(i);
      const ask = thread.asks.find((a) => !a.state || a.state === "open");
      assert(await fits(row.getByText(ask.text, { exact: true })), `Clipped ask at ${width}: ${ask.text}`);
      // Compare with local noon, so parsing a date as a UTC instant fails west of UTC.
      const label = await page.evaluate((day) => "Due " + new Date(day + "T12:00").toLocaleDateString(
        undefined, { weekday: "short", month: "short", day: "numeric" }), ask.due);
      assert(await fits(row.getByText(label, { exact: true })), `Clipped due date at ${width}`);
      assert(await row.getByRole("button", { name: `${ask.text} ${label}` }).isVisible());
      const name = await row.getAttribute("aria-label");
      assert(name.includes(ask.text) && name.includes(label));
    }
  }
  assert.equal(await page.locator("#recent, #waiting").getByText(/^Due /).count(), 0);
  const menu = page.getByRole("button", { name: "Menu", exact: true });
  await menu.click();
  await page.getByRole("navigation").waitFor();
  await menu.click();
  await first.press("Enter");
  assert.equal(await toggle.getAttribute("aria-expanded"), "true");
  await first.press("ArrowLeft");
  assert.equal(await toggle.getAttribute("aria-expanded"), "false");
  await first.press("x");
  assert(await first.getByRole("checkbox").isChecked());
  await first.press("x");
  const chip = first.locator("[data-topic-chip]");
  const { client, project } = today.needs_me[0];
  assert((await chip.getAttribute("title")).includes(`${client} · ${project}`));
  await first.press("t");
  await page.getByRole("listbox", { name: "Clients and topics" }).waitFor();
  await page.keyboard.press("Escape");
  assert(await chip.evaluate((el) => document.activeElement === el));

  // Change only the response in this browser. A closed ask must never supply the headline or its date.
  const done = { text: "Already handled", state: "done", due: "2026-12-01" };
  const open = { text: "Check the revised training dates", due: "next week" };
  // Other demo checks can move a conversation out of Needs you. Give each case its own row.
  const sample = today.needs_me[0];
  today.needs_me = [
    [done, open],
    [{ text: "Check room availability", due: " none " }],
    [done],
    [{ text: "Read the notes" }, { text: "Confirm the room", due: "Friday morning" }],
    [
      { text: "Confirm the next meeting", due: "next week" },
      { text: "Prepare the agenda", due: "2026-12-12" },
      { text: "Send the plan", due: "2026-12-09T01:30:00Z" },
    ],
    [
      { text: "Finish the later task", due: "2026-12-10" },
      { text: "Check the earlier task", due: "2026-12-08" },
    ],
  ].map((asks, i) => ({ ...sample, key: `demo-request-${i}`, asks }));
  const info = await (await page.request.get(`${base}/api/status`)).json();
  await page.route("**/api/status", route => route.fulfill({ json: {
    ...info, update: { available: true }, ai_check: { reason: "signin" },
  }}));
  await page.route("**/api/updates", route => route.fulfill({ json: {
    available: true, latest: { version: "9.9.9" }, ready: true,
  }}));
  await page.route("**/api/today", (route) => route.fulfill({ json: today }));
  await page.reload();
  await first.getByText(open.text).waitFor();
  await page.getByText("Azure sign-in needed", { exact: true }).waitFor();
  await page.getByText("Version 9.9.9 is ready", { exact: true }).waitFor();
  assert.equal(await menu.getAttribute("aria-expanded"), "false");
  assert(await first.getByText("Due next week").isVisible());
  assert.equal(await rows.nth(1).getByText(/^Due /).count(), 0);
  assert.equal(await rows.nth(2).getByText(/^Due /).count(), 0);
  assert.equal(await panel.getByText(done.text).count(), 0);
  assert(await rows.nth(3).getByRole("button", { name: "Confirm the room Due Friday morning" }).isVisible());
  const localDay = await page.evaluate(() =>
    new Date("2026-12-09T01:30:00Z").toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" }));
  assert((await rows.nth(4).getByText(/^Due /).innerText()).includes(localDay));
  assert(await rows.nth(4).getByText("Send the plan", { exact: true }).isVisible());
  assert(await rows.nth(5).getByText("Check the earlier task", { exact: true }).isVisible());
  await checkWidth();
  await page.getByRole("button", { name: "Comfortable", exact: true }).click();
  await panel.getByText(open.text).waitFor();
  assert(await panel.getByText("Due next week").isVisible());
  assert.equal(await panel.getByText(done.text).count(), 0);
}
