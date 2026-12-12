/** Drive the real collection settings using fictional demo data only. */
export default async function checkRefreshFrequency(page, base = "http://127.0.0.1:8765") {
  const status = await (await page.request.get(`${base}/api/status`)).json();
  if (status.me?.email !== "alex.morgan@strantheavy.example") throw Error("Refusing to change anything except the fictional demo");
  const check = (value, message) => { if (!value) throw Error(message); };
  const pattern = "**/api/settings/app";
  const select = page.getByLabel("Refresh every", { exact: true });
  const save = page.locator("#collection").getByRole("button", { name: "Save", exact: true });
  const config = async () => (await page.request.get(`${base}/api/settings/app`)).json();
  const original = (await config()).collect_interval_minutes;
  await page.goto(`${base}/settings#collection`);
  await select.waitFor();
  check(JSON.stringify(await select.locator("option").allTextContents()) === JSON.stringify(["15 minutes", "30 minutes", "1 hour", "2 hours", "4 hours"]), "Wrong interval choices");
  for (const minutes of [30, 60, 120, 240, 15]) {
    await select.selectOption(String(minutes));
    await save.click();
    await page.getByRole("status").filter({ hasText: "Saved. Automatic refresh" }).waitFor();
    check((await config()).collect_interval_minutes === minutes, "Save did not reach the real demo API");
    check((await (await page.request.get(`${base}/api/status`)).json()).interval_minutes === minutes, "Collection status still has the old interval");
  }
  await select.selectOption("120");
  await page.waitForTimeout(5500); // Settings polls status every five seconds.
  check(await select.inputValue() === "120", "Status polling discarded a draft");
  await page.getByRole("tab", { name: "Clients and topics", exact: true }).click();
  await page.getByRole("tab", { name: "WorkStation", exact: true }).click();
  check(await select.inputValue() === "120", "Switching tabs discarded a draft");
  check((await config()).collect_interval_minutes === 15, "Selecting an interval saved without Save");

  let saving = 0;
  await page.route(pattern, async (route) => {
    if (route.request().method() !== "PUT") return route.continue();
    saving++;
    await new Promise((resolve) => setTimeout(resolve, 1500));
    return route.fulfill({ status: 503, json: { detail: "Demo-only failed save" } });
  });
  await save.click();
  await page.getByRole("button", { name: "Saving...", exact: true }).waitFor();
  check(await select.isDisabled(), "Selection changed during save");
  await page.getByRole("alert").filter({ hasText: "Refresh frequency could not be confirmed" }).waitFor();
  check(saving === 1 && await select.inputValue() === "120", "Failed save lost the draft or duplicated a request");
  check((await config()).collect_interval_minutes === 15, "Failed save changed the saved setting");
  await page.unroute(pattern);
  await save.click();
  await page.getByRole("status").filter({ hasText: "Saved. Automatic refresh is every 2 hours" }).waitFor();
  await page.reload();
  await select.waitFor();
  check(await select.inputValue() === "120", "Reload lost the saved interval");
  // The server can commit even when the browser never receives its reply.
  await select.selectOption("240");
  await page.route(pattern, async (route) => {
    if (route.request().method() !== "PUT") return route.continue();
    await route.fetch();
    await route.abort("failed");
  });
  await save.click();
  await page.getByRole("alert").filter({ hasText: "Refresh frequency could not be confirmed" }).waitFor();
  check((await config()).collect_interval_minutes === 240, "Lost-response scenario did not commit");
  check(await select.inputValue() === "240", "Lost response discarded the draft");
  await page.unroute(pattern);
  await save.click();
  await page.getByRole("status").filter({ hasText: "Saved. Automatic refresh is every 4 hours" }).waitFor();
  await page.getByRole("button", { name: "Run now", exact: true }).click();
  await page.getByRole("button", { name: "Queued", exact: true }).waitFor();
  const afterRun = await (await page.request.get(`${base}/api/status`)).json();
  check(afterRun.queued_run?.trigger === "manual" && !afterRun.running_run, "Run now did not queue a manual run");
  check((await config()).collect_interval_minutes === 240, "Run now changed the schedule");
  await page.request.put(`${base}/api/settings/app`, { data: { collect_interval_minutes: original } });
  return { passed: ["all five saved intervals", "draft survives polling and tabs", "explicit save only", "slow saving feedback", "failed save and retry", "lost-response idempotent retry", "reload persistence", "Run now stays manual"] };
}
