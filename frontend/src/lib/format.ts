import type { EngageWhy, Source, Status } from "../api/types";
import { LOCALE } from "./locale";

// This device's own time zone (WorkStation runs on it, so it's the same one the server uses).
const TZ = Intl.DateTimeFormat().resolvedOptions().timeZone;

export function time(iso: string | null): string {
  if (!iso) return "";
  return new Date(iso)
    .toLocaleTimeString(LOCALE, { hour: "numeric", minute: "2-digit", timeZone: TZ })
    .replace(/\s?(am|pm)/i, (m) => m.trim().toLowerCase());
}

export function dateTime(iso: string | null): string {
  if (!iso) return "";
  return new Date(iso).toLocaleString(LOCALE, {
    weekday: "short",
    day: "numeric",
    month: "short",
    hour: "numeric",
    minute: "2-digit",
    timeZone: TZ,
  });
}

export function day(iso: string | null): string {
  if (!iso) return "";
  return new Date(iso).toLocaleDateString(LOCALE, { weekday: "long", day: "numeric", month: "long", timeZone: TZ });
}

export function ago(iso: string | null): string {
  if (!iso) return "never";
  const mins = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.round(mins / 60);
  if (hrs < 24) return `${hrs}h ago`;
  const days = Math.round(hrs / 24);
  return days === 1 ? "yesterday" : `${days}d ago`;
}

export function until(iso: string): string {
  const mins = Math.round((new Date(iso).getTime() - Date.now()) / 60000);
  if (mins <= 0) return "now";
  if (mins < 60) return `in ${mins}m`;
  const hrs = Math.floor(mins / 60);
  return hrs < 24 ? `in ${hrs}h ${mins % 60}m` : dateTime(iso);
}

/** When a long background booking runs: "Until 4 Dec" once it's started, "30 Oct – 4 Dec" before then. */
export function bookingRange(e: { start: string; end: string }, now = Date.now()): string {
  const start = new Date(e.start);
  const end = new Date(new Date(e.end).getTime() - 1); // an end at midnight belongs to the day before
  if (shortDate(start) === shortDate(end)) return `${time(e.start)} – ${time(e.end)}`;
  return start.getTime() <= now ? `Until ${shortDate(end)}` : `${shortDate(start)} – ${shortDate(end)}`;
}

/** A background booking seen out of the day it's in (Search): always its dates, "30 Oct – 4 Dec". */
export function bookingDates(e: { start: string; end: string }): string {
  const end = new Date(new Date(e.end).getTime() - 1);
  return shortDate(new Date(e.start)) === shortDate(end)
    ? `${dateTime(e.start)} – ${time(e.end)}`
    : `${shortDate(new Date(e.start))} – ${shortDate(end)}`;
}

function shortDate(d: Date): string {
  return d.toLocaleDateString(LOCALE, { day: "numeric", month: "short", timeZone: TZ });
}

export const SOURCE_LABEL: Record<Source, string> = { mail: "Email", chat: "Teams", engage: "Viva Engage", recap: "Meeting recap" };
export const SOURCE_APP: Record<Source, string> = { mail: "Outlook", chat: "Teams", engage: "Viva Engage", recap: "Outlook" };
export const ENGAGE_WHY: Record<EngageWhy, { label: string; hint: string }> = {
  me: { label: "You're in it", hint: "You posted, replied or were mentioned" },
  topic: { label: "About your work", hint: "Mentions one of your clients, topics or themes" },
  interest: { label: "Your interests", hint: "Mentions one of your Viva Engage interests (Settings)" },
  people: { label: "People you work with", hint: "Started or answered by people you deal with a lot" },
};

export const STATUS_LABEL: Record<Status, string> = {
  waiting_on_me: "Needs you",
  waiting_on_others: "Waiting on others",
  fyi: "FYI",
  done: "Done",
  acknowledged: "Acknowledged",
  dismissed: "Dismissed",
  unknown: "Not analysed",
};

/** What I marked an item in Asked of me, I said I'd or Waiting on others. */
export const ASIDE_LABEL: Record<string, string> = { done: "done", not_needed: "no longer needed", on_hold: "on hold", merged: "merged", tidied: "tidied" };

/** A conversation's items that are still open: leaves out the ones I've marked done, no longer needed or on hold. */
export function stillOpen<T extends { state?: string }>(items: T[] | undefined | null): T[] {
  return (items ?? []).filter((a) => !a.state || a.state === "open");
}

export const STATUS_HINT: Record<Status, string> = {
  waiting_on_me: "Needs you — you owe a reply or action",
  waiting_on_others: "Waiting on others — the ball is in their court",
  fyi: "FYI — for information, no action ever expected",
  done: "Done — completed",
  acknowledged: "Acknowledged — seen and noted, nothing more to do",
  dismissed: "Dismissed — not doing this or no longer needed",
  unknown: "Not analysed yet",
};

/** What closing a whole conversation with each button does, and how they differ. Shown when you hover them. */
export const CLOSE_HINT: Record<"done" | "acknowledged" | "dismissed", string> = {
  done: "✓ Done: you've dealt with it. The conversation and everything listed from it leave your lists. If someone writes in it again, WorkStation looks at it afresh.",
  acknowledged:
    "◎ Acknowledge: you've seen it and there's nothing for you to do. It leaves your lists like Done, but records that you didn't need to act. If someone writes in it again, WorkStation looks at it afresh.",
  dismissed:
    "✕ Dismiss: not for you, or you're not doing it. It leaves your lists and is hidden from Conversations (tick Show dismissed to see it). If someone writes in it again, WorkStation looks at it afresh.",
};

// Status is shown as shape + word, never colour alone.
export const STATUS_SHAPE: Record<Status, string> = {
  waiting_on_me: "●",
  waiting_on_others: "◐",
  fyi: "○",
  done: "✓",
  acknowledged: "◎",
  dismissed: "✕",
  unknown: "·",
};

export const STATUS_CLASS: Record<Status, string> = {
  waiting_on_me: "bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300",
  waiting_on_others: "bg-brand-100 text-brand-800 dark:bg-brand-900/50 dark:text-brand-200",
  fyi: "bg-slate-100 text-slate-600 dark:bg-slate-700 dark:text-slate-300",
  done: "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-300",
  acknowledged: "bg-sky-100 text-sky-800 dark:bg-sky-900/40 dark:text-sky-300",
  dismissed: "bg-slate-100 text-slate-500 dark:bg-slate-800 dark:text-slate-400",
  unknown: "bg-slate-100 text-slate-500 dark:bg-slate-700 dark:text-slate-400",
};

export function importanceDots(n: number): string {
  return n > 0 ? "●".repeat(Math.min(n, 5)) : "";
}

/** How long a rotating tip or fact stays up: long enough to read it at a relaxed pace (about 15 characters a second,
 * plus a moment to take it in), between 8 and 13 seconds. */
export function readingMs(text: string | null | undefined): number {
  return Math.min(13000, Math.max(8000, 2500 + (text?.length ?? 0) * 65));
}

export const intervalLabel = (minutes: number) => minutes >= 60 && minutes % 60 === 0
  ? `${minutes / 60} ${minutes === 60 ? "hour" : "hours"}` : `${minutes} minutes`;
