/**
 * What Ask does when the AI model is busy, or WorkStation doesn't answer. Pass a fresh Playwright Page and the address of
 * a fresh scripts/demo/serve.py --slow-ai.
 */
import assert from "node:assert/strict";
import { openLine } from "./check-recovery.js";

export default async function checkAskRecovery(page, base = "http://127.0.0.1:8765") {
  const status = await (await page.request.get(`${base}/api/status`)).json();
  assert.equal(status.me?.email, "alex.morgan@strantheavy.example", "Use the fictional demo only");
  const line = await openLine(base);
  await page.clock.install();
  const later = (seconds) => page.clock.fastForward(seconds * 1000);

  const alert = page.getByRole("alert");
  const down = alert.filter({ hasText: "WorkStation isn't answering" });
  /** Mended, the page finds out by itself: nobody presses anything. */
  const recover = async () => { await line.mend(); await later(30); await down.first().waitFor({ state: "detached" }); };

  const chat = page.getByRole("region", { name: "Chat" });
  const box = page.getByRole("textbox", { name: "Your question" });
  const thinking = chat.getByText("Thinking…", { exact: true });
  const answer = chat.getByText(/^Here's what I found/);
  const another = page.getByRole("button", { name: "New conversation", exact: true });
  const newConversation = async () => {
    await another.click();
    await chat.getByText("What do you want to know?").waitFor();
  };
  const ask = async (question) => { await box.fill(question); await box.press("Enter"); };
  const asked = (question) => chat.locator("[aria-live]").getByText(question, { exact: true }).count();

  const checks = {
    async "it says when the AI model is busy"() {
      await page.goto(`${line.base}/ask`);
      await ask("What's keeping everyone busy?");
      await chat.getByText("The AI model is busy. Trying again in 2 seconds…").waitFor();
      await page.keyboard.type("And next week?"); // the next question can be got ready meanwhile
      await answer.waitFor();
      assert.equal(await box.inputValue(), "And next week?");
    },

    async "a failed question can be tried again without adding it twice"() {
      await newConversation();
      await ask("Why did they refuse the quote?");
      await alert.filter({ hasText: "The AI model didn't answer: The demo turned this away" }).getByRole("button", { name: "Try again" }).click();
      await answer.waitFor();
      assert.deepEqual([await asked("Why did they refuse the quote?"), await alert.count()], [1, 0]);
    },

    async "an answer still arrives after the connection drops"() {
      await newConversation();
      await ask("What did Kestrel decide?");
      await thinking.waitFor();
      await line.cut();
      await down.waitFor();
      await recover();
      await answer.waitFor();
      assert.equal(await asked("What did Kestrel decide?"), 1);
    },

    async "a question that couldn't be sent goes back in the box"() {
      await newConversation();
      await line.cut();
      await ask("Who am I waiting on?");
      await down.waitFor();
      assert.equal(await box.inputValue(), "Who am I waiting on?");
      await recover();
      await alert.getByText("it's back in the box").waitFor(); // still says why
      await box.press("Enter");
      await answer.waitFor();
      assert.equal(await alert.count(), 0);
      assert.equal(await asked("Who am I waiting on?"), 1);
    },

    async "another question can be asked while one is being answered"() {
      await newConversation();
      await ask("What changed this week?");
      await thinking.waitFor();
      const first = page.url();
      assert.ok(await another.isEnabled()); // a click would wait for the answer
      await newConversation();
      await ask("What's next?");
      await answer.waitFor();
      assert.notEqual(page.url(), first);
      await page.goto(first);
      await answer.waitFor();
      assert.equal(await asked("What changed this week?"), 1);
    },

    async "it says so when nothing can load, and doesn't look empty"() {
      /** To another page without loading the window again. */
      const go = (path) => page.evaluate((p) => { history.pushState({}, "", p); dispatchEvent(new PopStateEvent("popstate")); }, path);
      await page.route("**/api/**", (r) => r.abort("connectionrefused"));
      for (const path of ["/ask?session=1", "/ask"]) {
        await go("/help"); // reads nothing, so the last page's message has gone
        await page.getByRole("heading", { name: "Help", exact: true }).waitFor();
        assert.equal(await down.count(), 0);
        await go(path);
        for (let n = 0; n < 50 && !(await down.count()); n++) await later(1);
        await down.first().waitFor({ timeout: 5000 }).catch(() => assert.fail(`${path} didn't say WorkStation isn't answering`));
        assert.doesNotMatch(await page.locator("main").innerText(), /Loading|Failed to fetch|No conversations yet/);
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
