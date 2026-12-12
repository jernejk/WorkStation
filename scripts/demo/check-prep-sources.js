/** Use a fresh demo with the canned meeting brief. */
export default async function checkPrepSources(page, base = "http://127.0.0.1:8765") {
  const get = async path => (await page.request.get(base + path)).json();
  if ((await get("/api/status")).me?.email !== "alex.morgan@strantheavy.example") throw Error("This check needs the fictional demo");
  const { id } = (await get("/api/projects")).projects.find(p => p.name === "Copilot pilot: wave 2");
  const path = "/api/events/demo-evt-wave2-planning/prep";
  const { prep } = await get(path);
  await page.clock.setFixedTime(Date.parse(prep.start) - 3600000);
  const open = async () => {
    await page.goto(`${base}/topics/${id}?tab=meetings`);
    await page.getByRole("button", { name: "✓ Brief" }).click();
    await page.getByRole("heading", { name: "Talking points" }).waitFor();
  };
  await open();
  const dialog = page.getByRole("dialog");
  const types = new Set();
  for (const point of [...prep.brief.talking_points, ...prep.brief.before]) {
    const row = dialog.locator("li").filter({ hasText: point.text });
    const src = prep.sources[point.ref];
    if (src) {
      types.add(src.type);
      if (src.key) await row.getByRole("button").waitFor();
      else if (await row.getByRole("link").getAttribute("href") !== src.url) throw Error("Wrong source URL");
    } else {
      await row.getByText("Suggestion", { exact: true }).waitFor();
    }
  }
  for (const type of ["file", "meeting", "conversation"]) if (!types.has(type)) throw Error("Expected " + type);
  await page.route(url => url.pathname === path, route => route.fulfill({ json: { prep: {
    ...prep, brief: { ...prep.brief, talking_points: ["Old point", { text: "Unverified point", ref: "c9999" }], before: ["Old reminder"] },
  } } }));
  await page.setViewportSize({ width: 390, height: 800 });
  await open();
  for (const text of ["Old point", "Old reminder", "Unverified point"]) {
    await dialog.locator("li").filter({ hasText: text }).getByText("Suggestion", { exact: true }).waitFor();
  }
  return { passed: ["conversation", "file", "earlier meeting", "suggestions", "legacy brief", "missing source"] };
}
