/** Confirm the first open ask and its own deadline fit without expanding, in both display densities. */
export default async function checkNeedsYou(page, base, shot = async () => {}, before = false) {
  const { needs_me } = await (await page.request.get(base + "/api/today")).json();
  const asks = needs_me.map(t => t.asks.find(a => !a.state));
  if (!asks.length || !asks.some(a => a?.text.startsWith("Send the champion list"))) throw Error("Use the fictional demo");
  const panel = page.locator("#needs-you");
  const check = (ok, why) => { if (!ok) throw Error(why); };
  await page.goto(base);
  await panel.locator("[data-row]").first().waitFor();
  const expand = panel.getByRole("button", { name: /^Show all/ });
  if (await expand.count()) await expand.click();
  for (const width of [1280, 390]) {
    await page.setViewportSize({ width, height: 800 });
    await panel.evaluate(el => {
      const main = el.closest("main");
      main.scrollTop += el.getBoundingClientRect().top - main.getBoundingClientRect().top;
    });
    await shot("16-needs", width);
    if (before) continue;
    check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth && document.querySelector("main").scrollWidth <= document.querySelector("main").clientWidth), "Page wider than " + width);
    const rows = panel.locator("[data-row]");
    check(await rows.count() === asks.length, "Missing rows");
    for (const [index, ask] of asks.entries()) {
      if (!ask) continue;
      const row = rows.nth(index);
      const text = row.getByText(ask.text, { exact: true });
      check(await text.evaluate(el => el.scrollWidth <= el.clientWidth && el.scrollHeight <= el.clientHeight), "Ask is clipped");
      check(!!await row.getByText(/^(Due |Overdue · )/).count() === !!ask.due, "Missing or unrelated deadline");
    }
  }
  if (before) return;
  await page.evaluate(() => localStorage.setItem("saw_density", "comfortable"));
  await page.reload();
  const first = asks[0];
  await panel.getByText(first.text, { exact: true }).first().waitFor();
  check(await panel.getByText(/^(Due |Overdue · )/).count() > 0, "Comfortable view lacks deadlines");
  check(await panel.evaluate(el => el.scrollWidth <= el.clientWidth), "Comfortable rows overflow");
  return { passed: 6 + 4 * asks.filter(Boolean).length };
}
