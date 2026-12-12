import { LOCALE } from "./locale.ts";

export function hasDue(d?: string | null) {
  return !!d && !["", "null", "none"].includes(d.trim().toLowerCase());
}

/** A due date as a date, if it is one ("2026-10-12", "12 Oct 2026"); free text stays text. */
export function dueDate(d?: string | null): Date | null {
  if (!hasDue(d)) return null;
  const value = d!.trim();
  const date = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (date) {
    const [, y, m, day] = date.map(Number);
    const local = new Date(y, m - 1, day);
    return local.getMonth() === m - 1 && local.getDate() === day ? local : null;
  }
  const t = Date.parse(value);
  return Number.isNaN(t) ? null : new Date(t);
}

export function dueBucket(d?: string | null, now = new Date()): [number, string] {
  if (!hasDue(d)) return [4, "No date"];
  const when = dueDate(d);
  if (!when) return [3, "Later"];
  const today = new Date(now);
  today.setHours(0, 0, 0, 0);
  const next = new Date(today);
  next.setDate(today.getDate() + 8);
  if (when < today) return [0, "Overdue"];
  if (when < next) return [1, "Due this week"];
  return [2, "Later"];
}

export function dueLabel(d?: string | null): string {
  const when = dueDate(d);
  if (!when) return d ?? "";
  return when.toLocaleDateString(LOCALE, { weekday: "short", day: "numeric", month: "short" });
}
