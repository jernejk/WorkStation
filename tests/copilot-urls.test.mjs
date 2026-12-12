// Run with node --test tests/copilot-urls.test.mjs
import assert from "node:assert/strict";
import test from "node:test";
import { copilotUrls } from "../frontend/src/lib/copilotUrls.ts";

const url = "https://work.example/plan?week=1&day=2#notes";
const file = "https://files.example/Shared Documents/Plan (v2).docx";
for (const [text, present] of [
  ['"URL!"', false],
  ['"URL"!', true],
  ["‘URL’.", true],
  ["'URL!'", false],
  ["“URL”", true],
  ["[Read](URL)next", true],
  ["[Read](URL!)next", false],
  ["[URL],", true],
  ["(URL).", true],
  ["{URL} and <URL>", true],
  ["Read URL!", true],
  ["URL)/revision", false],
  ["URL]/revision", false],
  ["prefixURL", false],
  ["URL-revised and URL, then URL.", true],
]) {
  test(text, () => {
    const prompt = text.replaceAll("URL", url) + "\nSee [plan](" + file + ")next";
    assert.deepEqual([...copilotUrls(prompt, [url, file])], present ? [url, file] : [file]);
  });
}

test("a longer known URL wins over a shorter one with sentence punctuation", () => {
  assert.deepEqual([...copilotUrls(url + "!", [url, url + "!"])], [url + "!"]);
});
