import assert from "node:assert/strict";
import test from "node:test";
import { dueBucket, dueLabel, hasDue } from "./due.ts";

// Run this file under a negative UTC offset (TZ=America/Los_Angeles) to see the
// bug: Date.parse("2026-12-09") is UTC midnight, which is 8 December there.
test("a date-only due keeps its own day west of UTC", () => {
  assert.equal(dueLabel("2026-12-09", "en-US"), "Wed, Dec 9");
  assert.deepEqual(dueBucket("2026-12-09", new Date(2026, 11, 7)), [1, "Due this week"]);
  assert.deepEqual(dueBucket("2026-12-09", new Date(2026, 11, 9)), [1, "Due this week"]);
  assert.deepEqual(dueBucket("2026-12-09", new Date(2026, 11, 10)), [0, "Overdue"]);
});

test("a value with a time is still read as a moment", () => {
  assert.equal(dueLabel("2026-12-09T12:00:00Z", "en-US"), "Wed, Dec 9");
});

test("free text stays text", () => {
  assert.equal(dueLabel("next week", "en-US"), "next week");
  assert.equal(dueLabel("none", "en-US"), "none");
  assert.equal(dueLabel(null), "");
  assert.equal(dueBucket("next week")[1], "Later");
  assert.equal(hasDue("none"), false);
});
