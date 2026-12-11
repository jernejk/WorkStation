/** A fresh scripts/demo/serve.py database and WebKit page. Optional shot(locator, name) saves fictional screenshots. */
export default async function checkLooksDone(page, base = "http://127.0.0.1:8765", shot = async () => {}) {
  const status = await (await page.request.get(`${base}/api/status`)).json();
  if (status.me?.email !== "alex.morgan@strantheavy.example") throw Error("This check needs the fictional demo");
  const passed = [];
  const check = (ok, name) => {
    if (!ok) throw Error(name);
    passed.push(name);
  };
  const button = (name) => page.getByRole("button", { name, exact: true });
  const row = (text) => page.locator("li[data-row]").filter({ has: button(text) });
  const textIn = async (loc, text) => (await loc.innerText()).includes(text);
  const summary = page.getByRole("region", { name: "Review suggestions" });
  const review = page.getByRole("region", { name: "Review" });
  const request = "Send day rates for the Kestrel renewal";
  const quote = "Principal 1,850, Senior 1,450, Consultant 1,100 AUD a day, ex GST.";
  const cancellation = row("Review the intranet pricing for the executive meeting");
  const forecast = row("Update next quarter's forecast");
  const incomplete = page.locator("details").filter({ hasText: "incomplete check" });
  await page.goto(`${base}/asks`);
  await summary.waitFor();
  check(await textIn(summary, "2 look done, 1 may no longer be needed"), "Separate completion and release counts");
  check(await textIn(summary.locator("blockquote"), quote), "Original quote in preview");
  await shot(summary, "after-summary");
  check(await textIn(cancellation, "Meeting cancelled. Work still open.") &&
    await textIn(cancellation.locator("blockquote"), "The executive meeting has been cancelled.") &&
    !(await textIn(cancellation, "Looks done")), "Cancellation leaves the work open with the source");
  await shot(cancellation, "after-cancellation");
  await incomplete.locator("summary").click();
  check(await textIn(incomplete, "Update next quarter's forecast") && await textIn(forecast, "Check incomplete."),
    "Incomplete replies are listed separately");
  await shot(incomplete, "after-incomplete");
  await button(request).click();
  check(await textIn(row(request).locator("blockquote"), quote), "Expanded item shows the saved quote");
  await button(request).click();
  await button("Review").click();
  await review.waitFor();
  check(await textIn(review, "You sent Ben") && await textIn(review.locator("figcaption"), "From you") &&
    await textIn(review, "Done all (2)"), "Actor, author and eligible count");
  await shot(review, "after-review");
  await page.keyboard.press("Alt+Tab");
  check(await button("Next suggestion").evaluate(el => el === document.activeElement), "Tab reaches next suggestion");
  await page.keyboard.press("Enter");
  const onSecond = await textIn(review, "prepared the estimate");
  if (!onSecond) await button("Next suggestion").click();
  check(await textIn(review, "Jordan prepared the estimate") && await textIn(review, "May no longer be needed") &&
    await textIn(review.locator("blockquote"), "Sized the shift-hours fix"), "Someone else did the work");
  await shot(review, "after-credit");
  await button("Previous suggestion").click();
  if (!onSecond) await page.keyboard.press("k");
  check(await textIn(review, request), "Click and keyboard navigation");
  await review.locator("figcaption button").click();
  const drawer = page.getByRole("dialog");
  await drawer.getByText(quote, { exact: true }).waitFor();
  check(await textIn(drawer, "Perfect, thanks!"), "Source opens the original conversation");
  await drawer.getByRole("button", { name: "Close", exact: true }).click();
  await page.setViewportSize({ width: 390, height: 844 });
  await review.waitFor();
  check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), "Narrow review fits");
  await shot(review, "after-narrow");
  await page.setViewportSize({ width: 1280, height: 960 });
  await button("Close review").click();
  await cancellation.focus();
  await page.keyboard.press("b");
  const schedule = page.getByRole("dialog");
  const remind = schedule.getByRole("radio", { name: /Remind me/ });
  const block = schedule.getByRole("radio", { name: /Block time/ });
  await block.waitFor();
  check(await block.getAttribute("aria-checked") === "true", "Schedule shortcut opens Block time on an open deliverable");
  await remind.click();
  check(await remind.getAttribute("aria-checked") === "true", "Remind me remains available");
  await page.keyboard.press("Escape");
  await schedule.waitFor({ state: "hidden" });
  await button("Check what I've done").click();
  await incomplete.waitFor({ state: "hidden" });
  check(await forecast.isVisible() && !(await textIn(forecast, "Check incomplete.")), "Manual retry clears warning without closing item");
  check(await textIn(cancellation, "Work still open."), "Retry preserves cancellation note");

  // Stand-ins for a partial batch, a fast job and an older answer where the author reports somebody else's work.
  const job = (url) => url.pathname === "/api/followups/check";
  await page.route(job, (r) => r.fulfill({ json: { status: "done", outcome: {
    rules: {}, checked: 2, invalid: 1, proposed: 0, duplicates: 0, waiting: 0, failed: 0, no_model: false,
  } } }));
  await button("Check what I've done").click();
  await page.getByText(/Checked 2 items.*1 incomplete check/).waitFor();
  check(!await textIn(page.locator("main"), "Nothing new to check"), "Partial result never reports a completed third check");
  await page.unroute(job);
  const asks = (url) => url.pathname === "/api/asks";
  await page.route(asks, async (r) => {
    const response = await r.fetch();
    const data = await response.json();
    const proposal = data.asks.find(a => a.text === request).proposal;
    proposal.reason = "Sam sent Ben the rates.";
    const source = proposal.evidence[0];
    proposal.evidence = [{ who: "Lee", quote: "Sam sent the rates this morning." }, source];
    await r.fulfill({ response, json: data });
  });
  await page.reload();
  await summary.waitFor();
  check(await textIn(summary, "Sam sent Ben") && await textIn(summary.locator("figcaption").first(), "From Lee"),
    "Legacy explanation stays distinct from message author");
  await summary.locator("summary").click();
  check(await summary.getByText("“" + quote + "”", { exact: true }).isVisible(), "Additional sources remain accessible");
  await page.unroute(asks);

  // A second statement may actually release the task. Keep it reviewable, outside Done all.
  await page.route(asks, async (r) => {
    const response = await r.fetch();
    const data = await response.json();
    const item = data.asks.find(a => a.text === request);
    const source = { who: "Sam", quote: "The renewal meeting was cancelled. The rates can wait." };
    item.text = "Send the rates for the renewal meeting";
    item.check_notice = { kind: "meeting_cancelled", source };
    item.proposal.evidence = [source];
    item.proposal.reason = "The meeting was cancelled.";
    await r.fulfill({ response, json: data });
  });
  await page.reload();
  await summary.waitFor();
  check(await textIn(summary, "Check the work separately"), "Mixed evidence warns before review");
  await button("Review").click();
  await review.waitFor();
  check(await textIn(review, "Check the work separately") && !(await textIn(review, "Done all")),
    "Cancellation needs individual review");
  await page.unroute(asks);
  return { passed: passed.length, checks: passed };
}
