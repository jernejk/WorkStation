/** Use a fresh scripts/demo/serve.py --no-model. */
export default async function checkPlainPrep(page, base = "http://127.0.0.1:8765") {
  const get = async path => (await page.request.get(base + path)).json();
  const status = await get("/api/status");
  if (status.me?.email !== "alex.morgan@strantheavy.example" || status.llm.enabled) throw Error("Use the demo with --no-model");
  const { id } = (await get("/api/projects")).projects.find(p => p.name === "Copilot pilot: wave 2");
  const { events } = await get("/api/projects/" + id);
  const meeting = events.find(e => e.id === "demo-evt-wave2-planning");
  await page.clock.setFixedTime(Date.parse(meeting.start) - 3600000);
  await page.goto(`${base}/topics/${id}?tab=meetings`);
  await page.getByRole("button", { name: "Prep me" }).first().click();
  const brief = page.getByRole("dialog");
  await brief.getByText("Plain brief").waitFor();
  for (const name of ["Who’s invited", "Earlier meetings", "Open loops", "Have these open"]) {
    await brief.getByRole("heading", { name }).waitFor();
  }
  if ((await brief.innerText()).includes("SAW_")) throw Error("Technical configuration in brief");
  if (!await brief.getByRole("link", { name: /Open invitation/ }).count()) throw Error("No invitation link");
  await page.setViewportSize({ width: 390, height: 800 });
  if (await brief.evaluate(el => el.scrollWidth > el.clientWidth)) throw Error("Narrow brief overflow");
  await brief.getByRole("link", { name: "Settings" }).click();
  await page.waitForURL("**/settings#model");
  await brief.waitFor({ state: "hidden" });
  return { passed: ["plain brief", "attendees, loops, series and documents", "invitation link", "narrow layout", "model settings"] };
}
