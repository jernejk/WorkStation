/** Delayed responses in the real prep panel and conversation drawer. Pass a fresh Playwright Page and demo URL. */
export default async function checkPanelResponses(page, base = "http://127.0.0.1:8765") {
  const status = await (await page.request.get(`${base}/api/status`)).json();
  if (status.me?.email !== "alex.morgan@strantheavy.example") throw Error("Only run this check against the fictional demo");
  const check = (ok, message) => { if (!ok) throw Error(message); };
  const panel = page.getByRole("dialog");
  const close = () => panel.getByRole("button", { name: "Close", exact: true }).click();
  const refresh = panel.getByRole("button", { name: "Refresh", exact: true });
  const heading = (name) => panel.getByRole("heading", { name, exact: true });

  // Keep interception active while several requests are outstanding. A one-shot
  // route can release an earlier request when it turns interception off.
  const pattern = /\/api\/(events\/.*\/prep|threads\/.*\/items|ask\/sessions)$/;
  const waiting = new Map();
  let unexpectedPost = false;
  const intercept = (route) => {
    const url = route.request().url();
    const resolve = waiting.get(url);
    if (!resolve && route.request().method() === "POST") {
      unexpectedPost = true;
      return route.abort();
    }
    if (!resolve) return route.fallback();
    waiting.delete(url);
    resolve(route);
  };
  async function hold(url, action) {
    const { promise, resolve } = Promise.withResolvers();
    waiting.set(url, resolve);
    await Promise.all([page.waitForRequest(url), action()]);
    return promise;
  }
  async function reply(route, json, status = 200) {
    await route.fulfill({ status, json });
    // There's no response when the page has cancelled a read it no longer needs.
    await (await route.request().response())?.finished();
    // Let React paint any state changes caused by the delayed response.
    await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  }
  async function checkPanel(title, expected, unwanted) {
    const text = await panel.innerText();
    check(await heading(title).isVisible() && text.includes(expected) && !text.includes(unwanted),
      `Expected ${title} to show only its own content`);
  }

  const project = await (await page.request.get(`${base}/api/projects/1`)).json();
  await page.route(pattern, intercept);
  try {
    await checkMeetings();
    await checkConversations();
  } finally {
    await page.unroute(pattern, intercept);
  }
  return { passed: ["late brief", "late cache miss", "saved brief on reopen", "independent refresh errors and progress",
    "late conversation", "same conversation selected twice", "conversation loading and errors", "reselected conversation ignores old Ask", "Ask navigation"] };

  async function checkMeetings() {
    const [a, b] = project.events.filter((e) => e.id.startsWith("demo-evt-ahead-"));
    const prep = (e, headline) => ({
      prep: {
        event_id: e.id, subject: e.subject, start: e.start, generated_at: e.start, counts: {}, sources: {},
        brief: { headline, people: [], open_loops: [], before: [], talking_points: [], watch_outs: [], documents: [] },
      },
    });
    const prepUrl = (e) => `${base}/api/events/${encodeURIComponent(e.id)}/prep`;
    const prepButton = (e) => page.getByText(e.subject, { exact: true }).locator("../..").getByRole("button", { name: /Prep me|Brief/ });
    const briefA = "Confirm the steering group agenda";
    const briefB = "Book the training room";
    await page.goto(`${base}/topics/1?tab=meetings`);
    const previousLookup = await hold(prepUrl(b), () => prepButton(b).click());
    await page.keyboard.press("Escape");
    const lookup = await hold(prepUrl(a), () => prepButton(a).click());
    const generate = await hold(prepUrl(a), () => lookup.fulfill({ json: { prep: null } }));
    check(generate.request().method() === "POST", "Expected a new brief for the first meeting");
    await panel.getByRole("status").waitFor();
    await close();
    const saved = await hold(prepUrl(b), () => prepButton(b).click());
    await reply(saved, prep(b, briefB));
    await checkPanel(b.subject, briefB, briefA);
    await reply(previousLookup, { prep: null });
    check(!unexpectedPost, "A late lookup started a second brief after reopening the same meeting");
    const idle = await refresh.isVisible();
    await reply(generate, prep(a, briefA));
    await checkPanel(b.subject, briefB, briefA);
    check(idle, "The first meeting left the second one busy");
    await close();
    check((await prepButton(a).innerText()).includes("Brief"), "The finished brief was missing from the index");
    await prepButton(a).click();
    await panel.getByText(briefA).waitFor();

    // A failed refresh must neither hide the second brief nor enable its button early.
    const oldRefresh = await hold(prepUrl(a), () => refresh.click());
    await page.keyboard.press("Escape");
    await prepButton(b).click();
    const newRefresh = await hold(prepUrl(b), () => refresh.click());
    await reply(oldRefresh, { detail: "First refresh failed" }, 503);
    await checkPanel(b.subject, briefB, "First refresh failed");
    check(await panel.getByRole("button", { name: "Preparing…" }).isDisabled(), "An old failure ended the current refresh");
    await reply(newRefresh, { detail: "Second refresh failed" }, 503);
    await panel.getByText("Second refresh failed").waitFor();
    check(await refresh.isEnabled(), "The active failure left Refresh disabled");
  }

  async function checkConversations() {
    // Use the demo's thread titles and summaries, with the first response delivered last.
    await page.goto(`${base}/topics/1?tab=conversations`);
    const [first, second] = project.threads.filter((t) => t.source === "mail" && t.status !== "dismissed");
    const open = (t) => page.locator("[data-row]").filter({ hasText: t.title }).press("o");
    const items = (t) => `${base}/api/threads/${encodeURIComponent(t.key)}/items`;
    const slow = await hold(items(first), () => open(first));
    await close();
    await open(second);
    await heading(second.title).waitFor();
    await checkPanel(second.title, second.summary, first.summary);
    await reply(slow, await (await slow.fetch()).json());
    await checkPanel(second.title, second.summary, first.summary);

    await close();
    // A second shortcut for the same key still starts a fresh selection, even without closing.
    const previous = await hold(items(first), () => open(first));
    const repeat = await hold(items(first), () => open(first));
    await reply(repeat, await (await repeat.fetch()).json());
    await heading(first.title).waitFor();
    await reply(previous, { detail: "Superseded read" }, 503);
    await checkPanel(first.title, first.summary, "Superseded read");
    await close();

    const oldLoad = await hold(items(first), () => open(first));
    await page.keyboard.press("Escape");
    const currentLoad = await hold(items(second), () => open(second));
    await reply(oldLoad, { detail: "First conversation failed" }, 503);
    const loading = panel.getByText("Loading…", { exact: true });
    check(await loading.isVisible() && !(await panel.getByRole("alert").count()), "An old error interrupted the current conversation");
    await reply(currentLoad, { detail: "Second conversation failed" }, 503);
    await panel.getByRole("alert").filter({ hasText: "Second conversation failed" }).waitFor();
    check(!(await loading.isVisible()), "The current conversation stayed busy after failing");
    await close();

    // A late Ask session mustn't change the page behind the next drawer.
    const startAsk = () => hold(`${base}/api/ask/sessions`, () => panel.getByRole("button", { name: "Ask about this" }).click());
    await open(first);
    await heading(first.title).waitFor();
    const oldAsk = await startAsk();
    const original = page.url();
    await close();
    await open(second);
    await heading(second.title).waitFor();
    await reply(oldAsk, { id: 42 });
    check(page.url() === original, "A previous conversation navigated to Ask");
    await checkPanel(second.title, second.summary, first.summary);
    const sameAsk = await startAsk();
    const newLoad = await hold(items(second), () => open(second));
    await reply(newLoad, await (await newLoad.fetch()).json());
    await heading(second.title).waitFor();
    await reply(sameAsk, { id: 43 });
    check(page.url() === original, "Ask navigated after reselecting the same conversation");
    await checkPanel(second.title, second.summary, first.summary);
    const activeAsk = await startAsk();
    const session = await (await activeAsk.fetch()).json();
    await reply(activeAsk, session);
    await page.waitForURL(`${base}/ask?session=${session.id}`);
    check(!(await panel.count()), "Ask left the active drawer open");
  }
}
