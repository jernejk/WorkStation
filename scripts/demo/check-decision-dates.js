/** Use the pilot chat with a recent question about rooms after older decisions. */
export default async function checkDecisionDates(page, base = "http://127.0.0.1:8765") {
  const get = async path => (await page.request.get(base + path)).json();
  if ((await get("/api/status")).me?.email !== "alex.morgan@strantheavy.example") throw Error("This check needs the fictional demo");
  const { id } = (await get("/api/projects")).projects.find(p => p.name === "Copilot pilot: wave 2");
  const { decisions } = (await get("/api/projects/" + id)).loops;
  const decision = decisions.find(d => d.text.startsWith("Clinical Support"));
  if (!decision.decided_at || decision.decided_at >= decision.ts) throw Error("Expected an older decision");
  await page.goto(`${base}/topics/${id}?tab=decisions`);
  const row = page.locator("li").filter({ hasText: decision.text });
  await row.getByRole("button", { name: /\d{4}/ }).waitFor();
  await page.getByRole("button", { name: /Wave 2 comms · conversation active/i }).waitFor();
  return { passed: ["dated original decision", "labelled conversation activity"] };
}
