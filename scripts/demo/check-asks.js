/** Pass a Playwright page in a fresh context and the URL of a fresh scripts/demo/serve.py instance. */
export default async function checkAsks(page, base = "http://127.0.0.1:8765") {
  const status = await (await page.request.get(`${base}/api/status`)).json();
  if (status.me?.email !== "alex.morgan@strantheavy.example") throw Error("This check needs the fictional demo");
  const check = (condition, message) => { if (!condition) throw Error(message); };
  const button = (name) => page.getByRole("button", { name, exact: true });
  const ask = button("Send the champion list and three training dates");
  const row = page.locator("li[data-row]").filter({ has: ask });
  const views = page.getByRole("group", { name: "What to show" });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`${base}/asks`);
  await row.waitFor();
  await button("Menu").press("Enter");
  await page.keyboard.press("Escape");
  check(await button("Menu").evaluate((el) => el === document.activeElement), "Menu lost focus on Escape");

  // The old single-key conversation actions must never run on an item.
  const writes = [];
  const track = (r) => { if (r.method() === "PATCH") writes.push(new URL(r.url()).pathname); };
  page.on("request", track);
  await row.focus();
  for (const key of ["x", "e", "a", "d"]) await page.keyboard.press(key);
  await page.keyboard.press("c");
  await page.getByText(/^Item marked done: Send the champion list/).waitFor();
  await row.waitFor({ state: "detached" });
  page.off("request", track);
  check(writes.length === 1 && /^\/api\/followups\/\d+$/.test(writes[0]), "Expected one item change");
  check(await page.locator("li[data-row]:focus").count() === 1, "Keyboard focus left the list");
  await page.keyboard.press("u");
  await page.getByText("Item restored", { exact: true }).waitFor();
  await row.waitFor();

  // Hold the two responses independently so the assertions do not rely on the network being slow.
  const held = new Map();
  const pattern = (url) => ["/api/asks", "/api/tasks"].includes(url.pathname) && url.searchParams.has("project_id");
  await page.route(pattern, (route) => {
    const key = new URL(route.request().url()).pathname;
    if (held.has(key)) return route.continue();
    held.set(key, route);
  });
  const intercepted = Promise.all(["/api/asks", "/api/tasks"].map((path) =>
    page.waitForRequest((req) => new URL(req.url()).pathname === path)));
  await page.getByLabel("Client or topic", { exact: true }).selectOption({ label: "Agent 365" });
  await page.getByText("Loading…", { exact: true }).waitFor();
  check(await views.locator("button span").count() === 0, "Pending lists have counts");
  await intercepted;
  await held.get("/api/asks").abort();
  await page.getByText("Couldn't load your lists.").waitFor();
  check(!await page.getByText("Nothing here.").isVisible(), "List failure looks empty");
  await button("Retry").click();
  await page.locator("li[data-row]").first().waitFor();

  await views.getByRole("button", { name: /^Tasks/ }).click();
  await page.getByText("Loading tasks…").waitFor();
  await held.get("/api/tasks").abort();
  await page.unroute(pattern);
  await page.getByText("Couldn't load tasks.").waitFor();
  await button("Retry").click();
  await page.getByText("No open tasks.").waitFor();
  check(await views.getByRole("button", { name: /^Tasks/ }).innerText().then((s) => /0$/.test(s)), "Missing zero after success");
  check(await page.evaluate(() => document.querySelector("main").scrollWidth <= innerWidth), "List overflows the window");
  return { passed: ["Menu focus", "item-only shortcut", "focus after Done", "keyboard Undo", "pending counts",
    "list error and retry", "task error and retry", "confirmed empty list", "narrow layout"] };
}
