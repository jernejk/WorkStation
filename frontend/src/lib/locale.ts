/** Formatting by this device's own language and region (WorkStation runs on it), instead of a fixed one. */
export const LOCALE: string | undefined = undefined;

// 1 January 2024 was a Monday; the server counts days the same way (Monday = 0).
const DAYS = Array.from({ length: 7 }, (_, i) => new Date(2024, 0, 1 + i));

/** "Monday" (or "Mon") for a day counted from Monday = 0, in the device's language. */
export const dayName = (d: number, style: "long" | "short" = "long") => DAYS[((d % 7) + 7) % 7].toLocaleDateString(LOCALE, { weekday: style });

/** "Monday to Friday", "Sunday to Thursday", "every day", or "Monday, Wednesday and Friday". */
export function daysLabel(days: number[]): string {
  const set = new Set(days);
  if (set.size === 7) return "every day";
  if (set.size >= 3)
    for (const start of set) {
      const run = Array.from({ length: set.size }, (_, i) => (start + i) % 7);
      if (run.every((d) => set.has(d))) return `${dayName(start)} to ${dayName(run[run.length - 1])}`;
    }
  const names = [...set].sort((a, b) => ((a - firstDay() + 7) % 7) - ((b - firstDay() + 7) % 7)).map((d) => dayName(d));
  return names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}` : names[0] ?? "";
}

let first: number | null = null;
const WEEK_KEY = "saw_week_start";

/** The device's region's first day of the week (Monday = 0 … Sunday = 6). */
export function regionFirstDay(): number {
  try {
    const loc = new Intl.Locale(navigator.language) as Intl.Locale & {
      getWeekInfo?: () => { firstDay: number };
      weekInfo?: { firstDay: number };
    };
    const f = loc.getWeekInfo?.().firstDay ?? loc.weekInfo?.firstDay; // 1 Monday … 7 Sunday
    if (f) return (f + 6) % 7;
  } catch {
    // Older engines: Monday.
  }
  return 0;
}

/** The first day of the week: my choice (Settings or setup), else my region's (Monday = 0 … Sunday = 6). */
export function firstDay(): number {
  if (first !== null) return first;
  const saved = localStorage.getItem(WEEK_KEY);
  first = saved !== null && /^[0-6]$/.test(saved) ? Number(saved) : regionFirstDay();
  return first;
}

/** Choose the first day of the week, or null to go back to the region's. */
export function setFirstDay(d: number | null) {
  if (d === null) localStorage.removeItem(WEEK_KEY);
  else localStorage.setItem(WEEK_KEY, String(d));
  first = null;
}

/** Midnight at the start of the week containing `now`, by the device's first day of the week. */
export function weekStart(now: Date = new Date()): Date {
  const d = new Date(now);
  d.setHours(0, 0, 0, 0);
  const fromMonday = (d.getDay() + 6) % 7;
  d.setDate(d.getDate() - ((fromMonday - firstDay() + 7) % 7));
  return d;
}
