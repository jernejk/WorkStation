import type { PersonAvailability, ScheduleSlot, ScheduledPill } from "../api/types";
import { dateTime, time } from "./format";
import { LOCALE } from "./locale";

/** "~15m", "~1h", "~1.5h", "~2h": a rough time, as the Asks badges and Block time show it. */
export function minutesLabel(m: number, rough = true): string {
  const s = m < 60 ? `${m}m` : `${Number((m / 60).toFixed(1))}h`;
  return rough ? `~${s}` : s;
}

/** "15 min", "1 hour", "1.5 hours": for Settings. */
export function lengthLabel(m: number): string {
  if (m < 60) return `${m} min`;
  const h = Number((m / 60).toFixed(1));
  return `${h} hour${h === 1 ? "" : "s"}`;
}

const RANGE = { weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit" } as const;

/** "Wed 9 Dec, 2:00–3:00 pm", in this device's language and region. */
export function slotRange(start: string, end: string | null): string {
  if (!end) return dateTime(start);
  const f = new Intl.DateTimeFormat(LOCALE, RANGE) as Intl.DateTimeFormat & { formatRange?: (a: Date, b: Date) => string };
  // formatRange shares the date and the am/pm between the two times; older engines lack it.
  return f.formatRange ? f.formatRange(new Date(start), new Date(end)) : `${dateTime(start)} – ${time(end)}`;
}

/** "Wed 2:00 pm": a block on a card, where the day of the week is enough. */
export function shortWhen(iso: string): string {
  return new Date(iso).toLocaleString(LOCALE, { weekday: "short", hour: "numeric", minute: "2-digit" });
}

/** Why a slot was offered, in words. */
export function reasonText(r: ScheduleSlot["reason"]): string {
  switch (r.kind) {
    case "before":
      return r.at ? `before your ${time(r.at)}` : "before your next meeting";
    case "after":
      return r.at ? `right after your ${time(r.at)}` : "right after your meeting";
    case "first_thing":
      return "first thing";
    case "longest":
      return "your longest free stretch that day";
    default:
      return "free";
  }
}

export const AVAILABILITY_DOT: Record<PersonAvailability, string> = {
  free: "bg-emerald-500",
  tentative: "bg-amber-400",
  busy: "bg-red-500",
  away: "bg-violet-400",
  outside_hours: "bg-slate-400",
  unknown: "bg-slate-300 dark:bg-slate-600",
};

/** "Tom: free", "outside Tom's working hours". */
export function availabilityText(name: string, s: PersonAvailability): string {
  const first = name.replace(/\(.*?\)/g, "").trim().split(/\s+/)[0] || name;
  return s === "outside_hours" ? `outside ${first}'s working hours` : `${first}: ${s}`;
}

/** The pill on a card: "⏰ Mon 4 Jan, 9:00 am", "⏰ Due …", or "📅 Wed 2:00 pm". */
export function pillText(s: ScheduledPill): string {
  if (s.kind === "block") return `📅 ${shortWhen(s.start)}`;
  return `⏰ ${s.due ? "Due · " : ""}${dateTime(s.start)}`;
}

/** The parts of a moment as a wall clock in time zone `tz`: "2027-01-04" and "09:00". */
export function zonedParts(iso: string | Date, tz: string): { date: string; time: string } {
  const d = typeof iso === "string" ? new Date(iso) : iso;
  try {
    const p = Object.fromEntries(
      new Intl.DateTimeFormat("en-GB", { timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" })
        .formatToParts(d)
        .map((x) => [x.type, x.value]),
    );
    return { date: `${p.year}-${p.month}-${p.day}`, time: `${p.hour}:${p.minute}` };
  } catch {
    const pad = (n: number) => String(n).padStart(2, "0");
    return { date: `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`, time: `${pad(d.getHours())}:${pad(d.getMinutes())}` };
  }
}

/** Time zone `tz`'s offset from UTC, in milliseconds, at a moment (to the minute). */
function offsetAt(ms: number, tz: string): number {
  const p = zonedParts(new Date(ms), tz);
  const [y, mo, d] = p.date.split("-").map(Number);
  const [h, mi] = p.time.split(":").map(Number);
  return Date.UTC(y, mo - 1, d, h, mi) - Math.floor(ms / 60_000) * 60_000;
}

/**
 * The moment a wall clock date and time means in time zone `tz`, as an ISO string. The reminder is in the time zone
 * WorkStation's settings use, which can differ from this device's, so the offset is worked out for that zone. Around a
 * clock change it reads the time as the server does (Python's zoneinfo): a time the clocks skip lands after the change
 * (2:30 becomes 3:30), and a time they repeat is its first occurrence.
 */
export function zonedIso(date: string, hhmm: string, tz: string): string {
  const [y, mo, d] = date.split("-").map(Number);
  const [h, mi] = hhmm.split(":").map(Number);
  const wall = Date.UTC(y, mo - 1, d, h, mi);
  try {
    const DAY = 86_400_000;
    const before = wall - offsetAt(wall - DAY, tz); // with the offset in force before any change that day
    const after = wall - offsetAt(wall + DAY, tz); // ...and after it
    const shows = (t: number) => {
      const p = zonedParts(new Date(t), tz);
      return p.date === date && p.time === hhmm;
    };
    const real = [before, after].filter(shows);
    return new Date(real.length ? Math.min(...real) : before).toISOString();
  } catch {
    return new Date(y, mo - 1, d, h, mi).toISOString();
  }
}

/** The wall clock time a moment shows in `tz`, when it isn't the one asked for (a time the clocks skip), else null. */
export function shiftedTime(date: string, hhmm: string, tz: string): string | null {
  const p = zonedParts(zonedIso(date, hhmm, tz), tz);
  return p.date === date && p.time === hhmm ? null : p.time;
}

/** A time zone as people say it ("Australian Eastern Standard Time"), rather than its IANA name; the name if unknown. */
export function zoneName(tz: string, at: Date = new Date()): string {
  try {
    const part = new Intl.DateTimeFormat(LOCALE, { timeZone: tz, timeZoneName: "long" }).formatToParts(at).find((p) => p.type === "timeZoneName");
    return part?.value || tz;
  } catch {
    return tz;
  }
}

/** Saturday or Sunday, for a "YYYY-MM-DD" day. */
export function weekendName(date: string): string | null {
  const [y, m, d] = date.split("-").map(Number);
  if (!y || !m || !d) return null;
  const day = new Date(Date.UTC(y, m - 1, d));
  const wd = day.getUTCDay();
  return wd === 0 || wd === 6 ? day.toLocaleDateString(LOCALE, { weekday: "long", timeZone: "UTC" }) : null;
}

/** "Fri 11 Dec", for a "YYYY-MM-DD" day. */
export function dayLabel(date: string): string {
  const [y, m, d] = date.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d)).toLocaleDateString(LOCALE, { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });
}
