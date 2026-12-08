import { useEffect, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from "react";
import { createPortal } from "react-dom";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { BlockBooked, ScheduledItem, ScheduledPill, ScheduleOptions, SchedulePerson, ScheduleSlots } from "../api/types";
import { dateTime } from "../lib/format";
import {
  availabilityText,
  AVAILABILITY_DOT,
  dayLabel,
  minutesLabel,
  pillText,
  reasonText,
  shiftedTime,
  slotRange,
  zoneName,
  weekendName,
  zonedIso,
  zonedParts,
} from "../lib/schedule";
import { initials } from "../lib/ui";
import { useDrawer } from "./ThreadDrawer";
import { useToast } from "./Toast";

export type ScheduleMode = "remind" | "block";
type Notify = ReturnType<typeof useToast>;

const DEVICE_TZ = Intl.DateTimeFormat().resolvedOptions().timeZone;
/** Focus to the panel itself before a button disables itself while it works (a disabled button can't keep focus). */
const holdFocus = () => (document.querySelector("[role=dialog][aria-labelledby=schedule-h]") as HTMLElement | null)?.focus();
/** "Brisbane" for "Australia/Brisbane", "New York" for "America/New_York". */
const zoneCity = (tz: string) => (tz.split("/").pop() || tz).replace(/_/g, " ");
const chip = (on: boolean) =>
  `rounded-full border px-3 py-1 text-xs font-medium ${
    on
      ? "border-brand-500 bg-brand-50 text-brand-800 dark:border-brand-400 dark:bg-brand-950/50 dark:text-brand-200"
      : "border-slate-300 text-slate-700 hover:bg-slate-100 dark:border-slate-600 dark:text-slate-200 dark:hover:bg-slate-700"
  }`;
const choiceClass = (on: boolean) =>
  `flex w-full flex-col items-start gap-0.5 rounded-lg border px-3 py-2 text-left text-sm ${
    on
      ? "border-brand-500 bg-brand-50 ring-1 ring-brand-500 dark:border-brand-400 dark:bg-brand-950/50 dark:ring-brand-400"
      : "border-slate-200 hover:border-slate-300 hover:bg-slate-50 dark:border-slate-600 dark:hover:bg-slate-700/50"
  }`;

/** "⏰ Mon 4 Jan, 9:00 am" on a card: its next reminder (amber once it's due) or "📅 Wed 2:00 pm" for a block. */
export function ScheduledChip({ s }: { s: ScheduledPill }) {
  const style =
    s.kind === "block"
      ? "border border-brand-300 text-brand-700 dark:border-brand-600 dark:text-brand-300"
      : s.due
        ? "bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-200"
        : "bg-brand-50 text-brand-700 dark:bg-brand-950/50 dark:text-brand-200";
  const what = s.kind === "block" ? `Time blocked on your calendar: ${slotRange(s.start, s.end)}` : s.due ? "Your reminder is due" : `You'll be reminded ${dateTime(s.start)}`;
  return (
    <span className={`shrink-0 whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-medium ${style}`} title={what}>
      {pillText(s)}
    </span>
  );
}

/** Take a fresh booking off the calendar again (the Undo on the toast, which outlives the panel). */
export async function undoBlock(id: number, notify: Notify, after: () => void) {
  try {
    await api.post(`/api/schedule/${id}/undo`);
    notify("Taken off your calendar.");
  } catch (e) {
    notify(`Couldn't take it off your calendar. ${(e as Error).message}`, { kind: "error" });
  } finally {
    after();
  }
}

/**
 * Schedule… for a conversation, or one item in it (`followup`). Remind me keeps a reminder in WorkStation only;
 * Block time finds free time and, with Settings → Scheduling → Book blocks on, books one Busy event on my own calendar
 * with no one invited. A time can always be copied as a proposal instead.
 */
export default function Schedule({ thread, followup, mode: asked, onClose }: { thread: string; followup?: number | null; mode?: ScheduleMode; onClose: () => void }) {
  const [opts, setOpts] = useState<ScheduleOptions | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [mode, setMode] = useState<ScheduleMode | null>(asked ?? null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let live = true;
    const q = new URLSearchParams({ thread });
    if (followup) q.set("followup", String(followup));
    api
      .get<ScheduleOptions>(`/api/schedule/options?${q}`)
      .then((o) => {
        if (!live) return;
        setOpts(o);
        // Focus work opens on Block time, but only when it can actually be booked.
        setMode((m) => m ?? (o.block.focus && o.block.can_book ? "block" : "remind"));
      })
      .catch((e) => live && setErr((e as Error).message));
    return () => {
      live = false;
    };
  }, [thread, followup]);

  const box = useRef<HTMLDivElement>(null);
  // Focus goes into the panel, and back to where it was when it closes, so a card's shortcuts can't act behind it.
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    box.current?.focus();
    return () => before?.focus?.();
  }, []);
  // The panel is on top, so Escape is its own: caught before the drawer's listener (capture phase) and stopped there,
  // so it closes the panel only. While saving it does nothing.
  useEffect(() => {
    const esc = (e: KeyboardEvent) => {
      if (e.key !== "Escape") {
        // Focus has slipped out of the panel (a control it was on went away): bring it back, and keep this key from
        // the page's own shortcuts behind the panel.
        if (box.current && !box.current.contains(document.activeElement)) {
          box.current.focus();
          if (e.key !== "Tab") {
            // Tab carries on from the panel to its first control; anything else mustn't reach the page behind.
            e.stopImmediatePropagation();
            e.preventDefault();
          }
        }
        return;
      }
      e.stopImmediatePropagation();
      e.preventDefault();
      if (!busy) onClose();
    };
    window.addEventListener("keydown", esc, true);
    return () => window.removeEventListener("keydown", esc, true);
  }, [onClose, busy]);

  /** Tab stays in the panel; and no key typed here reaches the page's own shortcuts. */
  function keys(e: ReactKeyboardEvent<HTMLDivElement>) {
    e.stopPropagation();
    if (e.key !== "Tab" || !box.current) return;
    const items = Array.from(
      box.current.querySelectorAll<HTMLElement>("button:not([disabled]), a[href], input:not([disabled]), select:not([disabled]), textarea:not([disabled])"),
    );
    if (!items.length) return;
    const [first, last] = [items[0], items[items.length - 1]];
    if (e.shiftKey && (document.activeElement === first || document.activeElement === box.current)) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault();
      first.focus();
    }
  }

  return createPortal(
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4" onMouseDown={() => !busy && onClose()}>
      <div
        ref={box}
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-labelledby="schedule-h"
        className="max-h-[calc(100vh-2rem)] w-full max-w-xl space-y-3 overflow-y-auto rounded-xl border border-slate-200 bg-white p-5 shadow-2xl outline-none dark:border-slate-600 dark:bg-slate-800"
        onMouseDown={(e) => e.stopPropagation()}
        onKeyDown={keys}
      >
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="eyebrow">Schedule</div>
            <h2 id="schedule-h" className="mt-0.5 truncate text-lg font-semibold" title={opts?.title ?? undefined}>
              {opts ? opts.title || "(no subject)" : "Loading…"}
            </h2>
          </div>
          <button type="button" className="text-slate-400 hover:text-slate-700 dark:hover:text-slate-200" onClick={onClose} aria-label="Close" disabled={busy}>
            ✕
          </button>
        </div>

        {opts && mode && (
          <>
            <div role="radiogroup" aria-label="How" className="flex rounded-lg bg-slate-100 p-1 dark:bg-slate-900/60">
              {(
                [
                  ["remind", "⏰ Remind me"],
                  ["block", "📅 Block time"],
                ] as const
              ).map(([v, label]) => (
                <button
                  key={v}
                  type="button"
                  role="radio"
                  aria-checked={mode === v}
                  disabled={busy}
                  onClick={() => setMode(v)}
                  className={`flex-1 rounded-md px-3 py-1.5 text-sm font-semibold ${
                    mode === v ? "bg-white text-slate-900 shadow-sm dark:bg-slate-700 dark:text-white" : "text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-slate-200"
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
            {mode === "remind" ? (
              <RemindPanel o={opts} setBusy={setBusy} onDone={onClose} />
            ) : (
              <BlockPanel o={opts} setBusy={setBusy} onDone={onClose} />
            )}
          </>
        )}
        {err && <p className="text-sm text-red-600 dark:text-red-400">{err}</p>}
      </div>
    </div>,
    document.body,
  );
}

type Choice = "suggested" | "tomorrow" | "next_week" | "manual";

function RemindPanel({ o, setBusy, onDone }: { o: ScheduleOptions; setBusy: (b: boolean) => void; onDone: () => void }) {
  const { refresh } = useDrawer();
  const notify = useToast();
  const suggested = o.show.suggestions ? o.suggestion : null;
  const [choice, setChoice] = useState<Choice>(o.pending ? "manual" : suggested ? "suggested" : "tomorrow");
  const start = o.pending ? zonedParts(o.pending.start, o.tz) : { date: zonedParts(o.presets[0]?.at ?? o.now, o.tz).date, time: o.reminder_time };
  const [date, setDate] = useState(start.date);
  const [hhmm, setHhmm] = useState(start.time);
  const [note, setNote] = useState(o.pending?.note ?? o.note ?? "");
  const [saving, setSaving] = useState<"" | "save" | "cancel">("");
  const [err, setErr] = useState<string | null>(null);

  const preset = o.presets.find((p) => p.key === choice);
  const at = choice === "suggested" && suggested ? suggested.at : preset ? preset.at : date && hhmm ? zonedIso(date, hhmm, o.tz) : null;
  const passed = !!at && new Date(at).getTime() < Date.now();
  const weekend = at ? weekendName(zonedParts(at, o.tz).date) : null;
  // A time the clocks skip that day (2:30 when they go from 2:00 to 3:00) becomes the time after the change, as the
  // server reads it too: say so rather than surprise.
  const shifted = choice === "manual" && date && hhmm ? shiftedTime(date, hhmm, o.tz) : null;
  const who = o.person?.split(" ")[0];

  async function save() {
    if (!at) return;
    holdFocus();
    setSaving("save");
    setBusy(true);
    setErr(null);
    try {
      const item = await api.put<ScheduledItem>("/api/schedule/remind", {
        thread: o.thread,
        at,
        tz: o.tz,
        source: choice === "suggested" ? "suggested" : choice === "manual" ? "manual" : "preset",
        note: note.trim() || null,
        followup_id: o.followup_id ?? undefined,
        person: o.person ?? undefined,
      });
      notify(`I'll remind you ${dateTime(item.start)}`);
      refresh();
      onDone();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setSaving("");
      setBusy(false);
    }
  }

  async function cancel() {
    if (!o.pending) return;
    holdFocus();
    setSaving("cancel");
    setBusy(true);
    setErr(null);
    try {
      await api.post(`/api/schedule/${o.pending.id}/cancel`);
      notify("Reminder cancelled.");
      refresh();
      onDone();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setSaving("");
      setBusy(false);
    }
  }

  return (
    <div className="space-y-3">
      <p className="text-xs muted">Only you see this. Nothing is sent{who ? ` to ${who}` : ""} or added to your calendar.</p>
      {o.pending && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-brand-50 px-3 py-2 text-sm dark:bg-brand-950/40">
          <span>
            ⏰ Reminder set for <span className="font-semibold">{dateTime(o.pending.start)}</span>
          </span>
          <button type="button" className="btn-secondary px-2.5 py-0.5 text-xs" onClick={cancel} disabled={!!saving}>
            {saving === "cancel" ? "Cancelling…" : "Cancel reminder"}
          </button>
        </div>
      )}

      <div className="eyebrow">When</div>
      <div className="space-y-2">
        {suggested && (
          <button type="button" role="radio" aria-checked={choice === "suggested"} className={choiceClass(choice === "suggested")} onClick={() => setChoice("suggested")}>
            <span className="font-semibold">Suggested · {dateTime(suggested.at)}</span>
            {(suggested.quote || suggested.words) && (
              <span className="text-xs muted">
                {[suggested.who ?? (suggested.from_me ? "You" : null), suggested.said_at ? dayLabel(zonedParts(suggested.said_at, o.tz).date) : null].filter(Boolean).join(" · ")}
                {(suggested.who || suggested.from_me || suggested.said_at) && ": "}“{suggested.quote || suggested.words}”
              </span>
            )}
            {suggested.assumed && suggested.why && <span className="text-xs text-amber-700 dark:text-amber-300">Assumed: {suggested.why}</span>}
          </button>
        )}
        <div className="grid gap-2 sm:grid-cols-2">
          {o.presets.map((p) => (
            <button key={p.key} type="button" role="radio" aria-checked={choice === p.key} className={choiceClass(choice === p.key)} onClick={() => setChoice(p.key)}>
              <span className="font-semibold">{p.label}</span>
              <span className="text-xs muted">{dateTime(p.at)}</span>
            </button>
          ))}
        </div>
        <div className={choiceClass(choice === "manual")}>
          <button type="button" role="radio" aria-checked={choice === "manual"} className="text-sm font-semibold" onClick={() => setChoice("manual")}>
            Pick a date
          </button>
          <div className="mt-1 flex w-full flex-wrap items-end gap-2">
            <label className="text-xs muted">
              Date
              <input type="date" className="input mt-0.5 py-1" value={date} onChange={(e) => (setDate(e.target.value), setChoice("manual"))} onFocus={() => setChoice("manual")} />
            </label>
            <label className="text-xs muted">
              Time
              <input type="time" className="input mt-0.5 py-1" value={hhmm} onChange={(e) => (setHhmm(e.target.value), setChoice("manual"))} onFocus={() => setChoice("manual")} />
            </label>
          </div>
        </div>
      </div>
      <p className="text-xs muted">
        {weekend && <span className="text-amber-700 dark:text-amber-300">That's a {weekend}. </span>}
        {shifted && <span className="text-amber-700 dark:text-amber-300">The clocks change then, so it'll be {shifted}. </span>}
        {passed && <span className="text-red-600 dark:text-red-400">That time has passed. </span>}
        Time zone: {zoneName(o.tz)}
        {o.tz !== DEVICE_TZ && ` (this PC: ${zoneName(DEVICE_TZ)})`}
      </p>

      <label className="block text-sm">
        <span className="eyebrow">Reminder note</span>
        <textarea className="input mt-1 min-h-[3.5rem]" value={note} onChange={(e) => setNote(e.target.value)} placeholder="What to do when it's due" />
        <span className="text-xs muted">You'll see it on Today when the reminder is due.</span>
      </label>

      <div className="flex flex-wrap items-center gap-2 pt-1">
        <button type="button" className="btn-primary" onClick={save} disabled={!!saving || !at || passed}>
          {saving === "save" ? "Saving…" : o.pending ? "Reschedule" : "Remind me"}
        </button>
        {at && !passed && <span className="text-xs muted">{dateTime(at)}</span>}
      </div>
      {err && <p className="text-sm text-red-600 dark:text-red-400">{err}</p>}
    </div>
  );
}

const orgText = (p: SchedulePerson) => (p.org === "internal" ? "Internal" : p.org_name || (p.org === "partner" ? "Partner" : "External"));

function Avatar({ name }: { name: string }) {
  return (
    <span aria-hidden className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-slate-200 text-[9px] font-bold text-slate-700 dark:bg-slate-600 dark:text-slate-100">
      {initials(name)}
    </span>
  );
}

function BlockPanel({ o, setBusy, onDone }: { o: ScheduleOptions; setBusy: (b: boolean) => void; onDone: () => void }) {
  const { refresh } = useDrawer();
  const notify = useToast();
  const b = o.block;
  const checkable = b.availability ? b.people.filter((p) => p.checkable) : [];
  const outside = b.people.filter((p) => !p.checkable);
  const [minutes, setMinutes] = useState(b.minutes);
  const [withWho, setWith] = useState<string[]>(() => checkable.filter((p) => p.default).map((p) => p.email).slice(0, b.max_people));
  const [adding, setAdding] = useState(false);
  // The answer, with what it was asked for (length and people), so it's only used for exactly that.
  const [found, setFound] = useState<(ScheduleSlots & { asked: string }) | null>(null);
  const [loading, setLoading] = useState(true);
  const [pick, setPick] = useState(0);
  const [again, setAgain] = useState(0);
  const [booking, setBooking] = useState(false);
  const [copied, setCopied] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const withKey = withWho.join("|");
  const asked = `${minutes}|${withKey}|${again}`;

  useEffect(() => {
    let live = true;
    setLoading(true);
    // Forget the last answer at once: a slot found for another length or other people must never be booked or copied,
    // even if this look fails.
    setFound(null);
    setPick(0);
    const q = new URLSearchParams({ thread: o.thread, minutes: String(minutes) });
    for (const e of withWho) q.append("with", e);
    if (o.followup_id) q.set("followup", String(o.followup_id));
    api
      .get<ScheduleSlots>(`/api/schedule/slots?${q}`)
      .then((r) => {
        if (!live) return;
        setFound({ ...r, asked });
        setPick(0);
      })
      .catch((e) => live && setErr((e as Error).message))
      .finally(() => live && setLoading(false));
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [o.thread, o.followup_id, minutes, withKey, again]);

  // Only a slot from the answer for exactly what's chosen now (length and people), in the same render the choice
  // changes, and not while a new answer is on its way.
  const slot = !loading && found && found.asked === asked ? (found.slots[pick] ?? null) : null;
  const person = (email: string) => b.people.find((p) => p.email.toLowerCase() === email.toLowerCase());
  const notShared = new Set((found?.not_shared ?? []).map((e) => e.toLowerCase()));
  const chosen = withWho.map(person).filter((p): p is SchedulePerson => !!p);
  const more = checkable.filter((p) => !withWho.includes(p.email));

  async function book() {
    if (!slot) return;
    holdFocus();
    setBooking(true);
    setBusy(true);
    setErr(null);
    try {
      const r = await api.post<BlockBooked>("/api/schedule/block", {
        thread: o.thread,
        start: slot.start,
        end: slot.end,
        followup_id: o.followup_id ?? undefined,
        note: o.note ?? undefined,
        person: o.person ?? undefined,
      });
      const left = r.undo_until ? new Date(r.undo_until).getTime() - Date.now() : 0;
      notify(`Booked on your calendar: ${r.item.event_title || b.title}, ${slotRange(r.item.start, r.item.end)}`, {
        id: `block-${r.item.id}`,
        ms: Math.max(left, 6000),
        action: left > 0 ? { label: "Undo", run: () => undoBlock(r.item.id, notify, refresh) } : undefined,
      });
      r.warnings.forEach((w, i) => notify(w, { id: `block-${r.item.id}-${i}`, kind: "error", ms: 12000 }));
      refresh();
      onDone();
    } catch (e) {
      // The slot may have been taken since (409): look again, so what's offered is still free.
      setErr((e as Error).message);
      setAgain((n) => n + 1);
    } finally {
      setBooking(false);
      setBusy(false);
    }
  }

  async function copy() {
    if (!slot) return;
    // With the time zone: "2:00–3:00 pm" alone means different times to people in different places.
    await navigator.clipboard.writeText(`Would ${slotRange(slot.start, slot.end)} (${zoneCity(DEVICE_TZ)} time) work for you?`);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 2000);
  }

  const footnote =
    found?.availability === "unavailable"
      ? "Couldn't check colleagues' availability; slots are from your calendar only."
      : found?.availability === "ok"
        ? "Free/busy only, checked just now. Nothing is saved."
        : "From your calendar, checked just now. Nothing is saved.";

  return (
    <div className="space-y-3">
      <div>
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <span className="eyebrow">Length</span>
          {b.estimated && (
            <span className="text-xs muted">
              {minutesLabel(b.minutes)}
              {b.focus && " · focus"}, estimated from the conversation
            </span>
          )}
        </div>
        <div role="radiogroup" aria-label="Length" className="mt-1 flex flex-wrap gap-1.5">
          {b.lengths.map((m) => (
            <button key={m} type="button" role="radio" aria-checked={minutes === m} className={chip(minutes === m)} onClick={() => setMinutes(m)}>
              {minutesLabel(m, false)}
            </button>
          ))}
        </div>
      </div>

      {b.people.length > 0 && (
        <div>
          <div className="eyebrow">With</div>
          <div className="mt-1 flex flex-wrap items-center gap-1.5">
            {chosen.map((p) => (
              <span key={p.email} className="inline-flex items-center gap-1.5 rounded-full border border-slate-300 py-0.5 pl-1 pr-1.5 text-xs font-medium dark:border-slate-600">
                <Avatar name={p.name} />
                {p.name} <span className="font-normal muted">· {orgText(p)}</span>
                {notShared.has(p.email.toLowerCase()) && <span className="font-normal text-amber-700 dark:text-amber-300">· Availability not shared</span>}
                <button type="button" className="ml-0.5 text-slate-400 hover:text-slate-700 dark:hover:text-slate-200" aria-label={`Remove ${p.name}`} onClick={(e) => {
                  // The button goes with the chip, and a removed element takes focus to the page with it (no blur is
                  // fired): move focus into the panel first, so its keys stay here.
                  (e.currentTarget.closest("[role=dialog]") as HTMLElement | null)?.focus();
                  setWith(withWho.filter((x) => x !== p.email));
                }}>
                  ✕
                </button>
              </span>
            ))}
            {b.availability && more.length > 0 && (
              <span className="relative">
                <button
                  type="button"
                  className="rounded-full border border-dashed border-slate-300 px-2.5 py-0.5 text-xs font-medium text-brand-700 hover:bg-slate-50 disabled:opacity-50 dark:border-slate-600 dark:text-brand-300 dark:hover:bg-slate-700"
                  aria-expanded={adding}
                  disabled={withWho.length >= b.max_people}
                  title={withWho.length >= b.max_people ? `Up to ${b.max_people} people at a time` : "Check someone else's availability too"}
                  onClick={() => setAdding((v) => !v)}
                >
                  + Add person
                </button>
                {adding && (
                  <span className="absolute left-0 top-full z-10 mt-1 block w-64 rounded-lg border border-slate-200 bg-white p-1 shadow-lg dark:border-slate-600 dark:bg-slate-800">
                    <span className="block px-2 py-1 text-[11px] muted">From this conversation · up to {b.max_people - withWho.length} more</span>
                    {more.map((p) => (
                      <button
                        key={p.email}
                        type="button"
                        className="flex w-full items-center gap-2 rounded px-2 py-1.5 text-left text-sm hover:bg-slate-100 dark:hover:bg-slate-700"
                        onClick={(e) => {
                          // The menu (and this option) goes: focus moves into the panel first, as for Remove.
                          (e.currentTarget.closest("[role=dialog]") as HTMLElement | null)?.focus();
                          setWith([...withWho, p.email]);
                          setAdding(false);
                        }}
                      >
                        <Avatar name={p.name} />
                        <span className="min-w-0 flex-1 truncate">{p.name}</span>
                        <span className="text-xs muted">{orgText(p)}</span>
                      </button>
                    ))}
                  </span>
                )}
              </span>
            )}
            {outside.map((p) => (
              <span
                key={p.email}
                className="inline-flex items-center gap-1.5 rounded-full border border-dashed border-slate-300 py-0.5 pl-1 pr-2 text-xs text-slate-400 dark:border-slate-600 dark:text-slate-500"
                aria-disabled="true"
              >
                <Avatar name={p.name} />
                {p.name} · {p.org_name || "external"} · External availability isn't checked
              </span>
            ))}
          </div>
          {!b.availability && b.people.some((p) => p.checkable) && (
            <p className="mt-1 text-xs muted">
              Colleagues' availability isn't checked. Turn it on in{" "}
              <Link to="/settings#scheduling" className="underline" onClick={onDone}>
                Settings › Scheduling
              </Link>
              .
            </p>
          )}
        </div>
      )}

      <div>
        <div className="eyebrow">{found?.due ? `Free on your calendar before ${dayLabel(found.due)}` : "Free on your calendar"}</div>
        {loading && !found ? (
          <p className="mt-1 text-sm muted">Looking at your calendar…</p>
        ) : found && !found.slots.length ? (
          <p className="mt-1 text-sm muted">
            No free {minutesLabel(minutes, false)} {found.due ? `before ${dayLabel(found.due)}` : "in the days WorkStation looks ahead"}. Try a shorter length.
          </p>
        ) : (
          <div role="radiogroup" aria-label="Free times" className={`mt-1 space-y-1.5 ${loading ? "opacity-60" : ""}`}>
            {found?.slots.map((s, i) => (
              <button key={s.start} type="button" role="radio" aria-checked={pick === i} className={choiceClass(pick === i)} onClick={() => (setPick(i), setCopied(false))}>
                <span className="flex w-full flex-wrap items-baseline justify-between gap-x-2">
                  <span className="font-semibold">{slotRange(s.start, s.end)}</span>
                  {chosen.length > 0 && s.everyone_free && <span className="text-[11px] font-medium text-emerald-700 dark:text-emerald-300">Everyone free</span>}
                </span>
                <span className="text-xs muted">{reasonText(s.reason)}</span>
                {chosen.some((p) => !notShared.has(p.email.toLowerCase())) && (
                  <span className="mt-0.5 flex flex-wrap gap-x-3 gap-y-0.5">
                    {chosen
                      .filter((p) => !notShared.has(p.email.toLowerCase()))
                      .map((p) => {
                        const st = s.people[p.email] ?? s.people[p.email.toLowerCase()] ?? "unknown";
                        return (
                          <span key={p.email} className="inline-flex items-center gap-1 text-xs text-slate-600 dark:text-slate-300">
                            <i aria-hidden className={`inline-block h-2 w-2 rounded-full ${AVAILABILITY_DOT[st]}`} />
                            {availabilityText(p.name, st)}
                          </span>
                        );
                      })}
                  </span>
                )}
              </button>
            ))}
          </div>
        )}
        <p className="mt-1 text-xs muted">{footnote}</p>
      </div>

      {slot && (
        <div className="rounded-lg border border-slate-200 px-3 py-2 text-sm dark:border-slate-600">
          <div className="eyebrow">On your calendar</div>
          <p className="mt-0.5 font-semibold">{b.title}</p>
          <p className="text-xs muted">{slotRange(slot.start, slot.end)} · Busy · no one invited · no Teams link</p>
          <p className="mt-1 text-xs muted">
            Teams shows Busy, not Focusing.{" "}
            {b.details ? "The body gets the item, links and a Copilot prompt, if your calendar connector takes one." : "The body is empty."}
          </p>
          <p className="mt-1 text-xs muted">
            Your calendar connector may not let WorkStation mark it private, so people who can see your calendar's details may see the title. Outlook adds your usual reminder.
          </p>
        </div>
      )}

      {b.off_reason === "setting" && (
        <p className="text-xs muted">
          🔒 Booking is off. Turn on Book blocks on my Outlook calendar in{" "}
          <Link to="/settings#scheduling" className="underline" onClick={onDone}>
            Settings › Scheduling
          </Link>{" "}
          to book from here. You can still copy a time to propose it.
        </p>
      )}
      {b.off_reason === "unsupported" && (
        <p className="text-xs text-amber-700 dark:text-amber-300">
          🔒 WorkStation can't book on your calendar: {b.unsupported || "your connection doesn't allow it"}. To try again, turn Book blocks off and on in{" "}
          <Link to="/settings#scheduling" className="underline" onClick={onDone}>
            Settings › Scheduling
          </Link>
          .
        </p>
      )}
      {b.off_reason === "not_connected" && (
        <p className="text-xs muted">
          🔒 WorkStation isn't connected to Microsoft 365 yet, so it can't book. Set up the connection in{" "}
          <Link to="/settings#connection" className="underline" onClick={onDone}>
            Settings › Connection
          </Link>
          . You can still copy a time to propose it.
        </p>
      )}

      <div className="flex flex-wrap items-center gap-2 pt-1">
        <button type="button" className="btn-primary" onClick={book} disabled={!b.can_book || !slot || booking || loading}>
          {booking ? "Booking…" : "Book on my calendar"}
        </button>
        <button type="button" className="btn-secondary" onClick={copy} disabled={!slot} title="Copies a suggested time for you to paste. Nothing is sent or written.">
          {copied ? "✓ Copied" : "Copy proposal"}
        </button>
      </div>
      {err && <p className="text-sm text-red-600 dark:text-red-400">{err}</p>}
    </div>
  );
}
