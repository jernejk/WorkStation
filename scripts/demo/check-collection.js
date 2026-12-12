/** Run against a fresh demo. It has no worker, so only the requested state can happen without a fixture. */
export default async function checkCollection(page, base = "http://127.0.0.1:8765") {
  const original = await (await page.request.get(base + "/api/status")).json();
  if (original.me?.email !== "alex.morgan@strantheavy.example") throw Error("This check needs the fictional demo");
  const passed = [];
  const status = page.getByRole("status", { name: "Collection" });
  const check = async text => {
    await status.getByText(text, { exact: false }).waitFor();
    passed.push(text);
  };
  await page.goto(base);
  await check("Up to date");
  for (const [state, label] of [["running", "Running"], ["error", "Failed"], ["partial", "Partial · Couldn't update Teams, Calendar"]]) {
    const run = { ...original.last_run, status: state, failed_sources: state === "partial" ? ["Teams", "Calendar"] : [] };
    const patch = state === "running" ? { running_run: { ...run, finished_at: null } } : { last_run: run };
    await page.route("**/api/status", r => r.fulfill({ json: { ...original, ...patch } }));
    await page.reload();
    await check(label);
    await page.unroute("**/api/status");
  }
  await page.getByRole("button", { name: "Retry", exact: true }).click();
  await check("Queued");
  return { passed };
}
