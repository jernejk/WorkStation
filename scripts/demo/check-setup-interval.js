/** A fresh fictional demo only. No live profiles or usage data. */
export default async function checkSetupInterval(page, base, shot = async () => {}, before = false) {
  const status = await (await page.request.get(base + "/api/status")).json();
  if (status.me?.email !== "alex.morgan@strantheavy.example") throw Error("Use the fictional demo");
  await page.route("**/api/setup/edge-profiles", r => r.fulfill({ json: { profiles: [], selected: [] } }));
  await page.route("**/api/copilot-usage", r => r.fulfill({ json: { configured: false } }));
  // A new install enters through the app guard. The demo already has a completed profile for later reads.
  await page.route("**/api/setup", r => new URL(page.url()).pathname === "/"
    ? r.fulfill({ json: { needed: true } }) : r.continue());
  const click = name => page.getByRole("button", { name }).click();
  for (const [minutes, label] of [[60, "hour"], [15, "15 minutes"], [30, "30 minutes"], [120, "2 hours"], [240, "4 hours"]]) {
    const response = await page.request.put(base + "/api/settings/app", { data: { collect_interval_minutes: minutes } });
    if (!response.ok()) throw Error("Saving demo settings failed");
    await page.goto(base + (minutes === 60 ? "/" : "/setup"));
    await page.waitForURL(base + "/setup");
    await click("Keep the current model");
    await click("Continue without browser history");
    await click(/Skip: I don't use/);
    await click("Save and continue");
    await page.getByRole("heading", { name: "Make it yours" }).waitFor();
    await click("Save and continue");
    await page.getByRole("heading", { name: "All set" }).waitFor();
    if (!before) await page.getByText("WorkStation collects every " + label, { exact: false }).waitFor();
    if (minutes === 60) {
      await page.addStyleTag({ content: "section.card > .mt-5 { visibility: hidden }" }); // rotating trivia
      await page.evaluate(() => scrollTo(0, 0));
      await shot("19-setup");
      if (before) return;
      await page.getByRole("link", { name: "Change how often in Settings" }).click();
      await page.getByLabel("Refresh every", { exact: true }).waitFor();
    }
  }
  return { passed: 7 };
}
