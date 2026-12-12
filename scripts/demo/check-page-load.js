/** Exercise a page file disappearing during an update, using the built fictional demo. */
export default async function checkPageLoad(page, base) {
  const status = await (await page.request.get(base + "/api/status")).json();
  if (status.me?.email !== "alex.morgan@strantheavy.example") throw Error("Use the fictional demo");
  await page.goto(base);
  await page.locator("#needs-you [data-row]").first().waitFor();
  await page.route("**/AskPage-*.js", route => route.fulfill({ status: 404, body: "" }), { times: 1 });
  const ask = page.locator('nav a[href="/ask"]');
  await ask.click();
  const reload = page.getByRole("button", { name: "Reload WorkStation" });
  await reload.waitFor();
  if (!await ask.isVisible() || await page.locator("#needs-you").count()) throw Error("Unexpected page after failed load");
  await reload.click();
  await page.locator("main textarea").first().waitFor();
  if (await reload.count()) throw Error("Reload did not recover Ask");
}
