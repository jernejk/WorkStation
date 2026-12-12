/** A delayed save must refresh a reopened conversation without changing a different one. */
export default async function checkDrawerStatus(page, base) {
  const get = async path => (await page.request.get(base + path)).json();
  if ((await get("/api/status")).me?.email !== "alex.morgan@strantheavy.example") throw Error("Use the fictional demo");
  const { threads } = await get("/api/projects/1");
  const first = threads.find(t => t.source === "mail" && t.status === "waiting_on_me");
  const other = threads.find(t => t.source === "mail" && t.key !== first.key && t.status !== "dismissed");
  const path = "/api/threads/" + encodeURIComponent(first.key);
  const panel = page.getByRole("dialog");
  const status = panel.getByRole("combobox", { name: "Status", exact: true });
  async function open(thread) {
    await page.locator("[data-row]").filter({ hasText: thread.title }).press("o");
    await panel.getByRole("heading", { name: thread.title, exact: true }).waitFor();
  }
  await page.goto(base + "/topics/1?tab=conversations");
  await open(first);
  for (const target of [first, other]) {
    const next = target === first ? "done" : "waiting_on_others";
    const { promise, resolve } = Promise.withResolvers();
    const hold = route => resolve(route);
    await page.route(base + path, hold);
    await Promise.all([page.waitForRequest(base + path), status.selectOption(next)]);
    const patch = await promise;
    await page.keyboard.press("Escape");
    await open(target);
    const previous = await status.inputValue();
    if (target === first && previous === next) throw Error("The delayed save finished before reopening");
    await Promise.all([page.waitForResponse(base + path), patch.continue()]);
    await page.unroute(base + path, hold);
    if ((await get(path + "/items")).thread.status !== next) throw Error("The demo did not save the status");
    if (target === first) {
      await panel.locator('select[aria-label="Status"] option[value="done"]:checked').waitFor({ state: "attached" });
    } else {
      await panel.getByRole("heading", { name: other.title, exact: true }).waitFor();
      if (await status.inputValue() !== previous) throw Error("An earlier save changed another conversation");
      await page.keyboard.press("Escape");
      await open(first);
      if (await status.inputValue() !== next) throw Error("Reopening did not load the saved status");
    }
  }
  return { passed: ["different conversation stays selected", "fresh status on reopen", "late status on reopen"] };
}
