/** Keep the same local Wednesday in every browser time zone. */
export default async function checkDates(page, base, shot = async () => {}, before = false) {
  const noon = await page.evaluate(() => new Date(2026, 11, 9, 12).getTime());
  await page.clock.setFixedTime(noon);
  await page.addInitScript(() => localStorage.setItem("saw_week_start", "0"));
  await page.route((url) => url.pathname === "/api/asks", async route => {
    const data = await (await route.fetch()).json();
    const dates = ["2026-12-08", "2026-12-09", "2026-12-09T17:00:00", "2026-12-10", "2026-12-14", "After approval", null];
    data.asks = dates.map((due, i) => ({ ...data.asks[i], due, state: "open", proposal: null, check_notice: null }));
    data.theirs = data.mine = [];
    await route.fulfill({ json: data });
  });
  await page.goto(base + "/asks");
  const items = page.locator("li[data-row]");
  await items.first().waitFor();
  await shot("10-17-dates");
  await items.first().evaluate(el => el.scrollIntoView({block: "start"}));
  await shot("10-17-dates", 390);
  if (before) return;
  const main = (await page.locator("main").innerText()).toLowerCase();
  for (const group of ["overdue · 1", "due today · 2", "this week · 1", "later · 2", "no date · 1"]) {
    if (!main.includes(group)) throw Error("Missing group " + group);
  }
  if (await items.getByText(/Wed,? 9 Dec/).count() !== 2) throw Error("Incorrect local date");
  if (!main.includes("after approval")) throw Error("Missing free-text deadline");
  return { passed: 7 };
}
