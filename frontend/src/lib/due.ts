/** A due value that means something ("2026-10-12", "12 Oct 2026"); "none" and "" do not. */
export function hasDue(d?: string | null) {
  return !!d && !["null", "none"].includes(d.trim().toLowerCase());
}

const DATE_ONLY = /^(\d{4})-(\d{2})-(\d{2})$/;

/**
 * A due date as a date, if it is one; free text stays text.
 * A date without a time ("2026-12-09") is a calendar day, not UTC midnight: read
 * that way, it shows as the day before everywhere west of UTC.
 */
export function dueDate(d?: string | null): Date | null {
  if (!hasDue(d)) return null;
  const text = d!.trim();
  const day = DATE_ONLY.exec(text);
  if (day) return new Date(Number(day[1]), Number(day[2]) - 1, Number(day[3]));
  const t = Date.parse(text);
  return Number.isNaN(t) ? null : new Date(t);
}

/** The calendar day of a date, in this device's time zone, so days count across DST and offsets. */
function dayNumber(d: Date): number {
  return Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()) / 86400000;
}

/** [sort key, group name] for a due value; the day is counted in this device's time zone. */
export function dueBucket(d?: string | null, now: Date = new Date()): [number, string] {
  if (!hasDue(d)) return [4, "No date"];
  const when = dueDate(d);
  if (!when) return [3, "Later"];
  const days = dayNumber(when) - dayNumber(now);
  if (days < 0) return [0, "Overdue"];
  if (days === 0) return [1, "Due today"];
  if (days <= 7) return [2, "Due this week"];
  return [3, "Later"];
}

export function dueLabel(d?: string | null, locale?: string): string {
  const when = dueDate(d);
  if (!when) return d ?? "";
  return when.toLocaleDateString(locale, { weekday: "short", day: "numeric", month: "short" });
}
