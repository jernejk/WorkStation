/** Run with a fresh scripts/demo/serve.py and a WebKit page. */
export default async function checkWorkCounts(page, base = "http://127.0.0.1:8765") {
  const get = async path => (await page.request.get(base + path)).json();
  if ((await get("/api/status")).me?.email !== "alex.morgan@strantheavy.example") throw Error("This check needs the fictional demo");
  const passed = [];
  const topic = (await get("/api/projects")).projects.find(p => p.name === "Copilot pilot: wave 2");
  for (const scope of ["", "project", "client"]) {
    const id = scope === "client" ? topic.client_id : topic.id;
    const path = !scope ? "/" : scope === "client" ? `/clients/${id}` : `/topics/${id}`;
    const query = scope ? `?${scope}_id=${id}` : "";
    const lists = await get("/api/asks" + query);
    lists.tasks = await get("/api/tasks" + query);
    for (const view of ["asks", "mine", "theirs", "tasks"]) {
      await page.goto(base + path);
      await page.evaluate(v => localStorage.setItem("saw_asks_view", v === "asks" ? "tasks" : "asks"), view);
      const count = lists[view].length;
      const href = "/asks?" + (scope ? `${scope}=${id}&` : "") + "view=" + view;
      const link = page.locator(`a[href="${href}"]`).first();
      if (!new RegExp(`\\b${count}\\b`).test(await link.innerText())) throw Error(`Wrong count for ${href}`);
      await link.click();
      const selected = page.getByRole("group", { name: "What to show" }).locator('[aria-pressed="true"] span');
      await selected.waitFor();
      const rows = view === "tasks" ? page.getByRole("region", { name: "Tasks", exact: true }).locator("li") : page.locator("li[data-row]");
      if (await selected.innerText() !== String(count) || await rows.count() !== count) throw Error(`Wrong list for ${href}`);
      passed.push(`${scope || "Today"} ${view} opens ${count} rows`);
    }
  }
  return { passed };
}
