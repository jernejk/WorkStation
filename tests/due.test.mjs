// Run with node --test tests/due.test.mjs
import assert from "node:assert/strict";
import test from "node:test";
import { dueBucket, dueDate, dueLabel, hasDue } from "../frontend/src/lib/due.ts";

test("a date-only deadline stays on the ninth west of UTC", () => {
  process.env.TZ = "America/Los_Angeles";
  const today = new Date(2026, 11, 9, 17);
  assert.ok(today.getTimezoneOffset() > 0);
  assert.deepEqual(dueDate("2026-12-09"), new Date(2026, 11, 9));
  assert.equal(dueLabel("2026-12-09"), today.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" }));
  assert.equal(dueBucket("2026-12-09", today)[0], 1);
  assert.equal(dueBucket("2026-12-09T01:00:00Z", today)[0], 0);
  assert.equal(dueBucket("2026-12-08T23:59:00", today)[0], 0);
});

test("unstructured or invalid deadlines stay as entered", () => {
  for (const value of ["after the workshop", "2026-02-30", "tomorrow"]) assert.equal(dueLabel(value), value);
  for (const value of [null, " ", "none", "NULL"]) assert.equal(hasDue(value), false);
});
