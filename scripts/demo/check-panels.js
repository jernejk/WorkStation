/** Fictional brief with two real demo conversation links. Delay responses at the browser boundary. */
export async function meetingPage(page, base) {
  const status = await (await page.request.get(base + "/api/status")).json();
  if (status.me?.email !== "alex.morgan@strantheavy.example") throw Error("Use the fictional demo");
  const data = await (await page.request.get(base + "/api/asks")).json();
  const contacts = ["Send the champion list", "Review the intranet pricing"].map(start =>
    data.asks.find(a => a.text.startsWith(start)));
  const sources = Object.fromEntries(contacts.map((a, i) => [i, { type: "conversation", key: a.thread, title: a.title }]));
  const make = headline => ({ generated_at: new Date().toISOString(), sources, counts: { conversation: 2 },
    brief: { headline, before: [], talking_points: [], people: [], watch_outs: [], documents: [],
      open_loops: contacts.map((a, i) => ({ text: a.text, owner: "You", ref: String(i) })) } });
  return { contacts, make };
}

export default async function checkPanels(page, base, shot = async () => {}, before = false) {
  const { contacts, make } = await meetingPage(page, base);
  const check = (ok, why) => { if (!ok) throw Error(why); };
  const headlineA = "Decide whether to approve the second wave.";
  const headlineB = "Prepare the champions for their first training session.";
  const dialogs = page.getByRole("dialog");
  const close = () => dialogs.last().getByRole("button", { name: "Close", exact: true }).first().click();
  const launch = page.getByRole("button", { name: /Prep me|✓ Brief/ });
  let release, first, saved = false, fail = false, calls = 0;
  const delayed = new Promise(resolve => { release = resolve; });
  const path = (url) => url.pathname.startsWith("/api/events/") && url.pathname.endsWith("/prep");
  await page.route(path, async r => {
    const req = r.request();
    first ??= req.url();
    if (req.url() !== first) return r.fulfill({ json: { prep: make(headlineB) } });
    calls++;
    if (req.method() === "GET" && !saved) return r.fulfill({ json: { prep: null } });
    await delayed;
    if (fail) return r.fulfill({ status: 503, json: { detail: "The briefing service is unavailable." } });
    saved = true;
    return r.fulfill({ json: { prep: make(headlineA) } });
  });
  await page.goto(base + "/topics/1?tab=meetings");
  const pending = page.waitForRequest(r => r.method() === "POST" && path(new URL(r.url())));
  await launch.first().click();
  await pending;
  await close();
  await launch.nth(1).click();
  await dialogs.getByText(headlineB).waitFor();
  if (!before) check(await dialogs.getByRole("button", { name: "Refresh" }).isEnabled(), "B inherited A's busy flag");
  const finished = page.waitForResponse(r => r.url() === first);
  release();
  await (await finished).finished();
  await shot("07-brief");
  if (!before) {
    check(await dialogs.getByText(headlineB).isVisible() && !(await dialogs.getByText(headlineA).isVisible()), "Late brief replaced B");
    await close();
    await launch.first().click();
    await dialogs.getByText(headlineA).waitFor();
    check(calls === 2, "Reopening A should use its completed result");
    fail = true;
    await dialogs.getByRole("button", { name: "Refresh" }).click();
    await dialogs.getByRole("alert").waitFor();
    check(await dialogs.getByText(headlineA).isVisible(), "Failure cleared the saved brief");
    await close();
    await launch.nth(1).click();
    await dialogs.getByText(headlineB).waitFor();
    check(!await dialogs.getByRole("alert").count(), "A's error leaked into B");
  }

  let resume, itemUrl;
  const held = new Promise(resolve => { resume = resolve; });
  await page.route("**/api/threads/*/items", async r => {
    itemUrl ??= r.request().url();
    if (itemUrl === r.request().url()) await held;
    return r.continue();
  });
  const cite = i => dialogs.first().getByRole("button", { name: contacts[i].title, exact: true });
  const opening = page.waitForRequest(r => r.url().endsWith("/items"));
  await cite(0).click();
  await opening;
  await close();
  await cite(1).click();
  const second = dialogs.last().getByRole("heading", { name: contacts[1].title, exact: true });
  await second.waitFor();
  const late = page.waitForResponse(r => r.url() === itemUrl);
  resume();
  await (await late).finished();
  await shot("07-drawer");
  if (before) return;
  check(await second.isVisible(), "Late conversation replaced the selected one");
  return { passed: 6 };
}
