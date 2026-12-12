import assert from "node:assert/strict";
import test from "node:test";
import { dueBucket, dueLabel, hasDue } from "./due.ts";

// Run this file under both a negative and a positive UTC offset (npm test does):
// Date.parse("2026-12-09") is UTC midnight, which is 8 December west of UTC.
const MONDAY = new Date(2026, 11, 7, 9, 0); // Monday 7 December 2026, local time

test("a date-only due keeps its own day west of UTC", () => {
  assert.equal(dueLabel("2026-12-09", "en-US"), "Wed, Dec 9");
  assert.deepEqual(dueBucket("2026-12-09", new Date(2026, 11, 7)), [2, "Due this week"]);
  assert.deepEqual(dueBucket("2026-12-09", new Date(2026, 11, 9)), [1, "Due today"]);
  assert.deepEqual(dueBucket("2026-12-09", new Date(2026, 11, 10)), [0, "Overdue"]);
});

test("due today is its own group, away from the rest of this week", () => {
  assert.deepEqual(dueBucket("2026-12-06", MONDAY), [0, "Overdue"]);
  assert.deepEqual(dueBucket("2026-12-07", MONDAY), [1, "Due today"]);
  assert.deepEqual(dueBucket("2026-12-07T17:00:00", MONDAY), [1, "Due today"]);
  assert.deepEqual(dueBucket("2026-12-08", MONDAY), [2, "Due this week"]);
  assert.deepEqual(dueBucket("2026-12-14", MONDAY), [2, "Due this week"]);
  assert.deepEqual(dueBucket("2026-12-15", MONDAY), [3, "Later"]);
  assert.deepEqual(dueBucket(null, MONDAY), [4, "No date"]);
});

test("the day changes at local midnight, not UTC midnight", () => {
  const late = new Date(2026, 11, 7, 23, 59);
  const midnight = new Date(2026, 11, 8, 0, 0);
  assert.deepEqual(dueBucket("2026-12-07", late), [1, "Due today"]);
  assert.deepEqual(dueBucket("2026-12-08", late), [2, "Due this week"]);
  assert.deepEqual(dueBucket("2026-12-07", midnight), [0, "Overdue"]);
  assert.deepEqual(dueBucket("2026-12-08", midnight), [1, "Due today"]);
});

test("a value with a time is still read as a moment", () => {
  assert.equal(dueLabel("2026-12-09T12:00:00Z", "en-US"), "Wed, Dec 9");
});

test("free text stays text", () => {
  assert.equal(dueLabel("next week", "en-US"), "next week");
  assert.equal(dueLabel("none", "en-US"), "none");
  assert.equal(dueLabel(null), "");
  assert.equal(hasDue("none"), false);
  assert.deepEqual(dueBucket("next week", MONDAY), [3, "Later"]);
});
