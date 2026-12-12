// Run with node --test tests/due.test.mjs
import assert from "node:assert/strict";
import test from "node:test";
import { setFirstDay } from "../frontend/src/lib/locale.ts";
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

for (const zone of ["America/Los_Angeles", "Pacific/Auckland"]) {
  test("due groups use local midnight and my week start in " + zone, (t) => {
    process.env.TZ = zone;
    const saved = new Map();
    const descriptor = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
    t.after(() => {
      if (descriptor) Object.defineProperty(globalThis, "localStorage", descriptor);
      else delete globalThis.localStorage;
    });
    Object.defineProperty(globalThis, "localStorage", { configurable: true, value: {
      setItem: (k, v) => saved.set(k, v), getItem: k => saved.get(k) ?? null, removeItem: k => saved.delete(k),
    } });
    setFirstDay(0);
    const now = new Date(2026, 2, 7, 23, 59);
    assert.equal(dueBucket("2026-03-06T23:59:59", now)[1], "Overdue");
    assert.equal(dueBucket("2026-03-07", now)[1], "Due today");
    assert.equal(dueBucket("2026-03-07T23:59:59", now)[1], "Due today");
    assert.equal(dueBucket("2026-03-08T23:59:59", now)[1], "This week");
    assert.equal(dueBucket("2026-03-09", now)[1], "Later");
    assert.equal(dueBucket("when ready", now)[1], "Later");
    assert.equal(dueBucket(null, now)[1], "No date");
    setFirstDay(6);
    assert.equal(dueBucket("2026-03-08", now)[1], "Later");
    setFirstDay(null);
  });
}
