/**
 * What the pages do when WorkStation doesn't answer. Pass a fresh Playwright Page and the address of a fresh
 * scripts/demo/serve.py. The page reaches it through a line this check can cut, as a restart would.
 */
import assert from "node:assert/strict";
import net from "node:net";

/** A way through to the demo. Cutting it drops every connection and refuses new ones. */
export async function openLine(base) {
  const demo = new URL(base);
  const sockets = new Set();
  const server = net.createServer((browser) => {
    const onward = net.connect(Number(demo.port), demo.hostname);
    for (const [from, to] of [[browser, onward], [onward, browser]]) {
      sockets.add(from);
      from.on("error", () => {}).on("close", () => { sockets.delete(from); to.destroy(); }).pipe(to);
    }
  });
  const listen = (port) => new Promise((resolve) => server.listen(port, "127.0.0.1", resolve));
  await listen(0);
  const { port } = server.address();
  return {
    base: `http://127.0.0.1:${port}`,
    cut: () => new Promise((resolve) => { server.close(resolve); sockets.forEach((s) => s.destroy()); }),
    mend: () => listen(port),
  };
}

export default async function checkRecovery(page, base = "http://127.0.0.1:8765") {
  const status = await (await page.request.get(`${base}/api/status`)).json();
  assert.equal(status.me?.email, "alex.morgan@strantheavy.example", "Use the fictional demo only");
  const line = await openLine(base);
  await page.clock.install();
  const later = (seconds) => page.clock.fastForward(seconds * 1000);

  const alert = page.getByRole("alert");
  const down = alert.filter({ hasText: "WorkStation isn't answering" });
  const tryAgain = page.getByRole("button", { name: "Try again", exact: true });
  const notice = page.getByRole("status").getByText(/may not have gone through/);
  const rows = page.locator("#needs-you [data-row]");
  let sent = [];
  page.on("request", (r) => sent.push(`${r.method()} ${new URL(r.url()).pathname}`));
  const count = (request) => sent.filter((r) => r === request).length;
  const readToday = () => count("GET /api/today");
  /** To another page without loading the window again. */
  const go = (path) => page.evaluate((p) => { history.pushState({}, "", p); dispatchEvent(new PopStateEvent("popstate")); }, path);
  /** Mended, the page finds out by itself: nobody presses anything. */
  const recover = async () => { await line.mend(); await later(30); await down.first().waitFor({ state: "detached" }); };

  const checks = {
    async "one dropped read isn't noticed"() {
      await page.route("**/api/today", (r) => r.abort("connectionreset"), { times: 1 });
      await page.goto(line.base);
      await rows.first().waitFor();
      assert.deepEqual([readToday(), await alert.count()], [2, 0]);
    },

    async "a page opened for the first time waits for WorkStation, then opens"() {
      await line.cut();
      await page.getByRole("link", { name: "People", exact: true }).click(); // its code isn't loaded yet
      await down.waitFor();
      await recover();
      await page.getByRole("heading", { name: /^People/ }).waitFor();
      await page.goto(line.base);
      await rows.first().waitFor();
    },

    async "but an open panel stays, as it can hold an unsaved email"() {
      const panel = page.getByRole("dialog");
      await rows.first().press("o");
      await panel.getByRole("combobox", { name: "Status", exact: true }).waitFor(); // loaded, so only the page has a problem
      await line.cut();
      await go("/files");
      await down.waitFor();
      await recover();
      await alert.getByText("This page couldn’t load").waitFor();
      assert(await panel.isVisible());
      await page.keyboard.press("Escape");
      await page.getByRole("button", { name: "Reload WorkStation" }).click();
      await page.getByRole("heading", { name: /^Files/ }).waitFor();
      await page.goto(line.base);
      await rows.first().waitFor();
    },

    async "WorkStation's own reason is shown, and waits for Try again"() {
      await page.route("**/api/today", (r) => r.fulfill({ status: 500, json: { detail: "The demo said no." } }), { times: 1 });
      sent = [];
      await page.reload();
      await alert.getByText("The demo said no.").waitFor();
      await later(30);
      assert.equal(readToday(), 1);
      await tryAgain.click();
      await rows.first().waitFor();
      assert.equal(await alert.count(), 0);
    },

    async "what was loaded stays, and refreshes when WorkStation is back"() {
      const before = await rows.count();
      await line.cut();
      await later(60);
      await down.getByText(/^Last updated /).waitFor();
      assert.equal(await rows.count(), before);
      await tryAgain.click();
      assert(await page.getByRole("button", { name: "Trying…" }).isDisabled());
      await tryAgain.waitFor();
      await recover();
      assert.equal(await rows.count(), before);
    },

    async "a change is sent once, and the list shows what came of it"() {
      const needsMe = async () => (await (await page.request.get(`${base}/api/today`)).json()).needs_me.length;
      const changes = () => sent.filter((r) => r.startsWith("PATCH ")).length;
      const [before, title] = [await needsMe(), await rows.first().getAttribute("aria-label")];
      sent = [];
      await line.cut();
      await rows.first().press("e");
      await notice.waitFor();
      await down.waitFor();
      await recover();
      assert.deepEqual([changes(), await needsMe(), await rows.first().getAttribute("aria-label")], [1, before, title]);
      // This one goes through, but the answer to it is lost.
      await page.route("**/api/threads/*", async (r) => { await r.fetch(); await r.abort("connectionreset"); }, { times: 1 });
      await rows.first().press("e");
      await page.waitForFunction((was) => document.querySelector("#needs-you [data-row]").getAttribute("aria-label") !== was, title);
      assert.deepEqual([changes(), await needsMe()], [2, before - 1]);
    },

    async "a button can be pressed again after it fails"() {
      const run = page.getByRole("button", { name: "Run now", exact: true });
      await page.goto(`${line.base}/settings`);
      await page.route("**/api/run", (r) => r.abort("connectionreset"), { times: 1 });
      await run.click();
      await notice.waitFor();
      await run.click({ trial: true }); // waits until it could be, without pressing it
      await page.goto(line.base);
      await rows.first().waitFor();
    },

    async "an interest can't replace the saved ones before they've loaded"() {
      const path = "/api/engage/interests"; // adding one saves the whole list
      const card = page.locator("#engage");
      const add = card.getByRole("button", { name: "Add", exact: true });
      assert((await page.request.put(base + path, { data: { interests: ["Copilot Studio"] } })).ok());
      await page.route(`**${path}`, (r) => r.fulfill({ status: 500, json: { detail: "The database is busy" } }), { times: 1 });
      await page.goto(`${line.base}/settings#engage`);
      await card.getByRole("textbox", { name: "Interest" }).fill("Power Automate");
      await card.getByText("The database is busy").waitFor();
      assert(await add.isDisabled());
      await card.getByRole("button", { name: "Try again" }).click();
      await add.click();
      await card.getByText("Power Automate").waitFor();
      assert.deepEqual((await (await page.request.get(base + path)).json()).interests, ["Copilot Studio", "Power Automate"]);
      await page.goto(line.base);
      await rows.first().waitFor();
    },

    async "a window you can't see doesn't keep asking"() {
      const show = (visible) => page.evaluate((v) => {
        Object.defineProperty(document, "hidden", { configurable: true, value: !v });
        document.dispatchEvent(new Event("visibilitychange"));
      }, visible);
      await page.waitForLoadState("networkidle");
      sent = [];
      await show(false);
      for (let n = 0; n < 3; n++) await later(60);
      assert.equal(readToday(), 0);
      await Promise.all([page.waitForResponse("**/api/today"), show(true)]);
      assert.equal(readToday(), 1);
    },

    async "a read that never answers is given up on"() {
      await page.route("**/api/threads?*", () => {}, { times: 1 });
      await Promise.all([page.waitForRequest("**/api/threads?*"), page.goto(`${line.base}/conversations`)]);
      await later(90);
      await alert.getByText("WorkStation is taking too long to answer").waitFor();
      await tryAgain.click();
      await page.locator("[data-row]").first().waitFor();
    },

    async "every page but Ask says so, and none is left loading or looks empty"() {
      const paths = ["/", "/asks", "/topics", "/topics/1", "/clients/1", "/conversations", "/people", "/files", "/patterns", "/name-crimes",
        "/copilot", "/search?q=wave", "/me", "/done-for-you", "/token-burn", "/settings", "/about"];
      const wrong = /Loading|Failed to fetch|\b0 open\b|\b0%|\bNot set\b|\bNone(:| yet)|\bNo topics yet\b/;
      const honest = async (where) => {
        const says = () => page.locator("main").innerText();
        for (let n = 0; n < 20 && /Loading/.test(await says()); n++) await later(1); // opening a card reads what's in it
        const text = await says();
        assert(!wrong.test(text), `${where} says "${text.match(wrong)}"`);
      };
      await page.route("**/api/**", (r) => r.abort("connectionrefused"));
      for (const path of paths) {
        await go("/help"); // reads nothing, so the last page's message has gone
        await page.getByRole("heading", { name: "Help", exact: true }).waitFor();
        assert.equal(await down.count(), 0);
        await go(path);
        if (path === "/token-burn") await page.getByRole("button", { name: "Expand all" }).click();
        for (let n = 0; n < 50 && !(await down.count()); n++) await later(1);
        await down.first().waitFor({ timeout: 5000 }).catch(() => assert.fail(`${path} didn't say WorkStation isn't answering`));
        await honest(path);
        for (const tab of path === "/settings" ? await page.getByRole("tab").all() : []) {
          await tab.click();
          await page.getByRole("button", { name: "Expand this tab" }).click();
          await honest(`Settings, ${await tab.innerText()},`);
        }
      }
      await page.unroute("**/api/**");
      await later(30);
      await down.first().waitFor({ state: "detached" });
    },
  };

  try {
    for (const [name, check] of Object.entries(checks)) {
      await check().catch((e) => { throw Error(`${name}: ${e.message}`, { cause: e }); });
    }
    return { passed: Object.keys(checks) };
  } finally {
    await line.cut();
  }
}
