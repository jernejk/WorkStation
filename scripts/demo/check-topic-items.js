/** Item changes on a fresh demo topic, including the source saved by Looks Done. */
export default async function checkTopicItems(page, base = "http://127.0.0.1:8765") {
  const get = async path => (await page.request.get(base + path)).json();
  if ((await get("/api/status")).me?.email !== "alex.morgan@strantheavy.example") throw Error("This check needs the fictional demo");
  const passed = [];
  const { projects } = await get("/api/projects");
  const { id } = projects.find(p => p.name === "Copilot pilot: wave 2");
  const path = "/api/projects/" + id;
  const loops = (await get(path)).loops;
  const ask = loops.asks.find(a => a.text.startsWith("Send the champion list"));
  const card = page.getByRole("region", { name: "Open loops" });
  const button = card.getByRole("button", { name: /Send the champion list and three training dates/ });
  const requests = card.getByRole("link", { name: /Requests/ });
  const detail = card.getByRole("region", { name: "Open item" });
  await page.goto(base + "/topics/" + id);
  for (const action of ["Mark item done", "On hold"]) {
    await button.click();
    await detail.getByRole("button", { name: action, exact: true }).click();
    const undo = page.getByRole("button", { name: "Undo", exact: true });
    await undo.waitFor();
    const changed = (await get(path)).loops;
    if (!(await requests.innerText()).includes("1 item") || changed.asks.some(a => a.id === ask.id) ||
        changed.asks.length !== loops.asks.length - 1 || changed.theirs.length !== loops.theirs.length)
      throw Error("The change must affect only the chosen request");
    await undo.click();
    await button.waitFor();
    if (!(await requests.innerText()).includes("2 items")) throw Error("Undo did not restore the count");
    passed.push(action + " and Undo");
  }
  await page.setViewportSize({ width: 390, height: 800 });
  await page.goto(base + "/topics/" + projects.find(p => p.name === "Intranet proposal").id);
  await card.getByRole("button", { name: /Review the intranet pricing/ }).click();
  await detail.locator("blockquote").filter({ hasText: "The executive meeting has been cancelled." }).waitFor();
  if (await card.evaluate(el => el.scrollWidth > el.clientWidth)) throw Error("Narrow topic overflow");
  passed.push("source quote on a narrow topic");
  return { passed };
}
