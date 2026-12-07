/** Browser regression checks for the fictional demo only. Pass a Playwright Page and demo base URL. */
export default async function checkUsability(page, base = "http://127.0.0.1:8765") {
  const status = await (await page.request.get(`${base}/api/status`)).json();
  if (status.me?.email !== "alex.morgan@strantheavy.example") throw Error("Refusing to edit anything except the fictional demo");
  const check = (condition, message) => { if (!condition) throw Error(message); };
  const removedUrl = `${base}/api/projects/2/removed`;
  const removed = async () => (await page.request.get(removedUrl)).json();
  check((await removed()).length === 0, "Start with a clean fictional removal list");
  await page.setViewportSize({ width: 1440, height: 1000 });

  // A slow initial exclusion-list read must not replace a newer mutation result.
  let mutated = false;
  const held = [];
  const removedPattern = "**/api/projects/2/removed";
  await page.route(removedPattern, async (route) => {
    if (route.request().method() === "POST") { mutated = true; return route.continue(); }
    if (!mutated) { held.push(route); return; }
    return route.continue();
  });
  await page.goto(`${base}/topics/2?tab=documents`);
  const removeButtons = page.getByRole("button", { name: /^Remove from this topic:/ });
  await removeButtons.first().waitFor();
  await removeButtons.first().click();
  await page.getByRole("button", { name: "Undo", exact: true }).waitFor();
  for (const route of held) await route.fulfill({ json: [] });
  await page.waitForTimeout(100);
  check((await page.getByRole("button", { name: /Manage removed items \(1\)/ }).count()) === 1, "Old response overwrote removed items");
  await page.getByRole("button", { name: "Undo", exact: true }).click();
  await page.waitForFunction(() => document.body.textContent.includes("Automatic matching allowed again"));
  check((await removed()).length === 0, "Undo did not clear the saved exclusion");
  await page.unroute(removedPattern);

  // Loading another topic must not expose the previous topic's remove buttons.
  let delayed = null;
  const topicPattern = "**/api/projects/1";
  await page.route(topicPattern, (route) => { delayed = route; });
  await page.locator("aside").getByRole("link", { name: /Copilot pilot: wave 2/ }).click();
  await page.waitForURL("**/topics/1");
  await page.waitForTimeout(100);
  check((await page.locator("main").getByRole("button", { name: /^Remove from this topic:/ }).count()) === 0,
    "Previous topic's rows remain actionable during navigation");
  for (let n = 0; n < 40 && !delayed; n++) await page.waitForTimeout(50);
  check(delayed, "Expected the delayed topic read");
  await delayed.continue();
  await page.getByRole("heading", { name: /^Copilot pilot: wave 2/ }).waitFor();
  await page.unroute(topicPattern);

  // Global Undo must not reload the previous topic into the current topic page.
  await page.goto(`${base}/topics/2?tab=documents`);
  await removeButtons.first().waitFor();
  await removeButtons.first().click();
  await page.getByRole("button", { name: "Undo", exact: true }).waitFor();
  await page.locator("aside").getByRole("link", { name: /Copilot pilot: wave 2/ }).click();
  await page.getByRole("heading", { name: /^Copilot pilot: wave 2/ }).waitFor();
  const obsoleteReads = [];
  const track = (request) => { if (request.method() === "GET" && request.url() === `${base}/api/projects/2`) obsoleteReads.push(request.url()); };
  page.on("request", track);
  await page.getByRole("button", { name: "Undo", exact: true }).click();
  await page.waitForFunction(() => document.body.textContent.includes("Automatic matching allowed again"));
  check(obsoleteReads.length === 0, "Undo requested an obsolete page reload");
  check((await page.getByRole("heading", { name: /^Copilot pilot: wave 2/ }).count()) === 1, "Undo replaced the current topic");
  page.off("request", track);

  // Existing Settings links and unfinished field values work across tab changes.
  await page.goto(`${base}/settings?add=topic`);
  const newName = page.locator("#t-new-name");
  await newName.waitFor({ state: "visible" });
  await page.waitForFunction(() => document.activeElement?.id === "t-new-name");
  await newName.fill("Fictional pending topic");
  await page.getByRole("tab", { name: "WorkStation", exact: true }).click();
  await page.getByRole("tab", { name: "Clients and topics", exact: true }).click();
  check(await newName.inputValue() === "Fictional pending topic", "Tab switch lost an unfinished edit");
  const previousModel = await page.locator("#model-h button").getAttribute("aria-expanded");
  await page.getByRole("button", { name: "Expand this tab", exact: true }).click();
  check(await page.locator("#model-h button").getAttribute("aria-expanded") === previousModel, "Expansion affected a hidden tab");
  await page.getByRole("tab", { name: "History and runs", exact: true }).click();
  await page.goBack();
  await page.waitForFunction(() => document.querySelector("#settings-tab-work")?.getAttribute("aria-selected") === "true");
  check(await page.getByRole("tab", { name: "Clients and topics", exact: true }).getAttribute("aria-selected") === "true", "Back did not select the previous tab");
  await page.goForward();
  await page.waitForFunction(() => document.querySelector("#settings-tab-past")?.getAttribute("aria-selected") === "true");

  // An older completion waiting on a reload cannot overwrite a later working notice.
  const config = (await (await page.request.get(`${base}/api/config/projects`)).json()).find((p) => p.id === 2);
  await page.goto(`${base}/settings#topics`);
  const topicName = page.locator("#t2-name");
  await topicName.waitFor({ state: "visible" });
  let mode = "first";
  let holdNext = false;
  let completionRead = null;
  const rematchPattern = "**/api/config/rematch";
  const projectsPattern = "**/api/config/projects";
  await page.route(rematchPattern, (route) => {
    if (mode === "first") holdNext = true;
    return route.fulfill({ json: { running: mode === "working", error: false } });
  });
  await page.route(projectsPattern, (route) => {
    if (holdNext && !completionRead) { completionRead = route; holdNext = false; return; }
    return route.continue();
  });
  const save = () => topicName.locator("..").locator("..").getByRole("button", { name: "Save", exact: true }).click();
  await topicName.fill(`${config.name} first check`);
  await save();
  for (let n = 0; n < 60 && !completionRead; n++) await page.waitForTimeout(100);
  check(completionRead, "Expected the old completion's delayed reload");
  mode = "working";
  await topicName.fill(`${config.name} second check`);
  await save();
  await page.waitForFunction((name) => document.body.textContent.includes(`Saved ${name} second check. Matching conversations in the background`), config.name);
  await completionRead.continue();
  await page.waitForTimeout(300);
  check((await page.getByText(new RegExp(`second check\\. Matching conversations in the background`)).count()) === 1,
    "Old completion replaced the newer matching notice");
  mode = "done";
  await topicName.fill(config.name);
  await save();
  await page.waitForFunction((name) => document.body.textContent.includes(`Saved ${name}. Conversations matched.`), config.name);
  await page.unroute(rematchPattern);
  await page.unroute(projectsPattern);
  check((await removed()).length === 0, "Demo still has a saved exclusion after checks");
  return { passed: ["stale removal-list response", "topic navigation scope", "Undo after topic navigation", "Settings field retention",
    "direct Add topic link", "scoped expansion", "back and forward", "newer notice wins"] };
}
