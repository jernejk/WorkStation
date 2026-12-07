/** Slow-response regression for the real Profile hook, using fictional demo data only. */
export default async function checkPolling(page, base = "http://127.0.0.1:8765") {
  const status = await (await page.request.get(`${base}/api/status`)).json();
  if (status.me?.email !== "alex.morgan@strantheavy.example") throw Error("Refusing to test anything except the fictional demo");
  const pattern = "**/api/knowledge";
  let calls = 0;
  let completed = 0;
  let active = 0;
  let peak = 0;
  await page.route(pattern, async (route) => {
    if (route.request().method() !== "GET") return route.continue();
    const data = await (await route.fetch()).json();
    data.status.running = ++calls === 1;
    data.status.enabled = true;
    peak = Math.max(peak, ++active);
    try {
      // Profile polls every five seconds. A six-second response must still be shown.
      if (calls > 1) await new Promise((resolve) => setTimeout(resolve, 6000));
      await route.fulfill({ json: data });
      completed++;
    } finally {
      active--;
    }
  });
  try {
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.goto(`${base}/me`);
    await page.getByRole("button", { name: "Learning…", exact: true }).waitFor();
    await page.getByRole("button", { name: "Learn now", exact: true }).waitFor({ timeout: 19000 });
    if (peak !== 1) throw Error(`Profile overlapped ${peak} automatic requests`);
    return { passed: "slow Profile polling completes without overlapping requests", calls, completed };
  } finally {
    await page.unrouteAll({ behavior: "wait" });
  }
}
