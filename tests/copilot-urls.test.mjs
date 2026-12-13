// Run with node --test tests/copilot-urls.test.mjs
import assert from "node:assert/strict";
import test from "node:test";
import { copilotUrls } from "../frontend/src/lib/copilotUrls.ts";
import examples from "./copilot-urls.json" with { type: "json" };

for (const [text, present] of examples.cases) {
  test(text, () => {
    for (const url of examples.urls) {
      const prompt = text.replaceAll("URL", url);
      assert.deepEqual([...copilotUrls(prompt, [url])], present ? [url] : []);
    }
  });
}

test("a longer known URL wins over a shorter one with sentence punctuation", () => {
  const [url] = examples.urls;
  assert.deepEqual([...copilotUrls(url + "!", [url, url + "!"])], [url + "!"]);
});
