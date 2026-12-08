import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { ScheduledItem, ScheduleLists } from "../api/types";
import { dateTime, SOURCE_APP } from "../lib/format";
import { slotRange } from "../lib/schedule";
import { useApi } from "../lib/useApi";
import { useDrawer } from "./ThreadDrawer";
import { useToast } from "./Toast";

/** Reminders due now and what's still to come, reloaded when anything changes a conversation (the pills change too). */
export function useScheduleLists() {
  const { version } = useDrawer();
  const res = useApi<ScheduleLists>("/api/schedule", 60000);
  const { reload } = res;
  useEffect(() => {
    if (version) reload();
  }, [version, reload]);
  return res;
}

/** What to call it: my note, else the event's title, else the conversation's. */
const what = (r: ScheduledItem) => r.note || r.event_title || r.title || "(no subject)";

/**
 * Keyboard focus, when a row's button is used: the row is about to change or go (done, cancelled, put off, deleted)
 * and its button is disabled meanwhile, so focus moves to its list's heading first rather than falling to the page.
 */
function focusList(id: "due-now-h" | "scheduled-h", last = false): void {
  const order = id === "due-now-h" ? ["due-now-h", "scheduled-h", "today-h"] : ["scheduled-h", "due-now-h", "today-h"];
  // The row's list goes with its last row: start from the next heading that stays, down to the page's own.
  for (const x of last ? order.slice(1) : order) {
    const el = document.getElementById(x);
    if (el) {
      el.focus();
      return;
    }
  }
}

/** Run one change, say how it went, then reload the lists and the cards. */
function useRun() {
  const { refresh } = useDrawer();
  const notify = useToast();
  // Each row's own request: starting one on another row doesn't free this one, and a second click does nothing.
  const pending = useRef(new Set<number>());
  const [busy, setBusy] = useState<ReadonlySet<number>>(new Set());
  async function run(r: ScheduledItem, path: string, said: (out: ScheduledItem) => string, body?: unknown, last = false) {
    if (pending.current.has(r.id)) return;
    focusList(r.due ? "due-now-h" : "scheduled-h", last);
    pending.current.add(r.id);
    setBusy(new Set(pending.current));
    try {
      const out = await api.post<ScheduledItem>(`/api/schedule/${r.id}/${path}`, body);
      notify(said(out));
    } catch (e) {
      // The server's own words: it says why it refused (e.g. the block was changed in Outlook since).
      notify((e as Error).message, { kind: "error" });
    } finally {
      pending.current.delete(r.id);
      setBusy(new Set(pending.current));
      refresh();
    }
  }
  return { busy, run };
}

/** Due now: reminders whose time has come, at the top of Today until I act on them. */
export function DueNow({ lists }: { lists: ScheduleLists }) {
  const { open } = useDrawer();
  const { busy, run } = useRun();
  return (
    <section className="card border-l-4 border-l-amber-400 p-4" aria-labelledby="due-now-h">
      <h2 id="due-now-h" tabIndex={-1} className="px-1 text-sm font-semibold text-slate-700 outline-none dark:text-slate-200">
        Due now <span className="muted font-normal">({lists.due.length}) · reminders you set</span>
      </h2>
      <ul className="mt-2 divide-y divide-slate-100 dark:divide-slate-700/40">
        {lists.due.map((r) => (
          <li key={r.id} className="space-y-1.5 px-1 py-2.5 text-sm">
            <div className="flex flex-wrap items-baseline gap-x-2">
              {r.person && <span className="font-semibold">{r.person}</span>}
              <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-medium text-amber-800 dark:bg-amber-900/40 dark:text-amber-200">
                ⏰ Due · {dateTime(r.start)}
              </span>
              <button type="button" className="min-w-0 truncate text-xs muted hover:text-brand-700 hover:underline dark:hover:text-brand-300" onClick={() => open(r.thread)}>
                {r.title || "(no subject)"}
              </button>
            </div>
            <p className="text-slate-800 dark:text-slate-100">{what(r)}</p>
            <div className="flex flex-wrap items-center gap-1.5">
              <button type="button" className="btn-secondary px-2.5 py-0.5 text-xs" onClick={() => open(r.thread)}>
                Open
              </button>
              {r.web_url && (
                <a href={r.web_url} target="_blank" rel="noreferrer" className="btn-secondary px-2.5 py-0.5 text-xs">
                  Open in {(r.channel && SOURCE_APP[r.channel]) || "Outlook"} ↗
                </a>
              )}
              <select
                className="input h-7 w-auto py-0 text-xs"
                value=""
                disabled={busy.has(r.id)}
                aria-label={`Remind me later: ${what(r)}`}
                onChange={(e) => {
                  const at = e.target.value;
                  if (at) run(r, "later", (out) => `I'll remind you ${dateTime(out.start)}`, { at }, lists.due.length === 1);
                }}
              >
                <option value="">Remind me later…</option>
                {lists.later.map((l) => (
                  <option key={l.key} value={l.at}>
                    {l.label} · {dateTime(l.at)}
                  </option>
                ))}
              </select>
              <button type="button" className="btn-secondary px-2.5 py-0.5 text-xs" disabled={busy.has(r.id)} onClick={() => run(r, "done", () => "Done.", undefined, lists.due.length === 1)}>
                ✓ Done
              </button>
              <button type="button" className="btn-secondary px-2.5 py-0.5 text-xs" disabled={busy.has(r.id)} onClick={() => run(r, "cancel", () => "Reminder cancelled.", undefined, lists.due.length === 1)}>
                Cancel reminder
              </button>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

const SHOWN = 6;

/** Scheduled: the reminders and calendar blocks still to come, soonest first. */
export function ScheduledList({ items }: { items: ScheduledItem[] }) {
  const { open, refresh } = useDrawer();
  const notify = useToast();
  const { busy, run } = useRun();
  const [all, setAll] = useState(false);
  // Per block, as for the reminders: deleting one doesn't free another that's still being deleted.
  const removing = useRef(new Set<number>());
  const [deleting, setDeleting] = useState<ReadonlySet<number>>(new Set());
  const shown = all ? items : items.slice(0, SHOWN);

  async function remove(r: ScheduledItem) {
    if (removing.current.has(r.id)) return;
    if (!confirm(`Take “${r.event_title || "this block"}” off your Outlook calendar?`)) return;
    focusList("scheduled-h", items.length === 1);
    removing.current.add(r.id);
    setDeleting(new Set(removing.current));
    try {
      await api.post(`/api/schedule/${r.id}/delete`);
      notify("Taken off your calendar.");
    } catch (e) {
      notify((e as Error).message, { kind: "error" });
    } finally {
      removing.current.delete(r.id);
      setDeleting(new Set(removing.current));
      refresh();
    }
  }

  return (
    <section className="card p-4" aria-labelledby="scheduled-h">
      <h3 id="scheduled-h" tabIndex={-1} className="px-1 text-sm font-semibold text-slate-700 outline-none dark:text-slate-200">
        Scheduled <span className="muted font-normal">({items.length}) · soonest first</span>
      </h3>
      <ul className="mt-2 divide-y divide-slate-100 dark:divide-slate-700/40">
        {shown.map((r) => (
          <li key={r.id} className="flex items-start gap-2.5 px-1 py-2 text-sm">
            <span
              aria-hidden
              className={`mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded text-xs ${r.kind === "block" ? "bg-brand-50 dark:bg-brand-950/50" : "bg-slate-100 dark:bg-slate-700"}`}
            >
              {r.kind === "block" ? "📅" : "⏰"}
            </span>
            <div className="min-w-0 flex-1">
              <div className="text-xs font-medium tabular-nums text-slate-500 dark:text-slate-400">
                {r.kind === "block" ? slotRange(r.start, r.end) : dateTime(r.start)}
                <span className="sr-only">{r.kind === "block" ? ", a block on your calendar" : ", a reminder"}</span>
              </div>
              <button type="button" className="block max-w-full truncate text-left hover:text-brand-700 hover:underline dark:hover:text-brand-300" onClick={() => open(r.thread)} title={r.title ?? undefined}>
                {r.person && <span className="font-semibold">{r.person} </span>}
                {what(r)}
              </button>
              <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
                {r.kind === "block" && r.state === "booking" ? (
                  // Outlook didn't confirm it: it may or may not be on the calendar. The next calendar read links it (by the
                  // id WorkStation sent) or clears it, so there's nothing to delete or open here yet.
                  <span className="text-amber-700 dark:text-amber-300">Not confirmed yet · check your calendar</span>
                ) : r.kind === "block" ? (
                  <>
                    {r.event_link && (
                      <a href={r.event_link} target="_blank" rel="noreferrer" className="text-brand-700 hover:underline dark:text-brand-300">
                        Open in Outlook ↗
                      </a>
                    )}
                    <button type="button" className="text-slate-500 hover:text-red-700 hover:underline disabled:opacity-50 dark:text-slate-400 dark:hover:text-red-300" disabled={deleting.has(r.id)} onClick={() => remove(r)}>
                      {deleting.has(r.id) ? "Deleting…" : "Delete block"}
                    </button>
                  </>
                ) : (
                  <button type="button" className="text-slate-500 hover:text-red-700 hover:underline disabled:opacity-50 dark:text-slate-400 dark:hover:text-red-300" disabled={busy.has(r.id)} onClick={() => run(r, "cancel", () => "Reminder cancelled.", undefined, items.length === 1)}>
                    Cancel reminder
                  </button>
                )}
              </div>
            </div>
          </li>
        ))}
      </ul>
      {items.length > SHOWN && (
        <button type="button" className="mt-1 px-1 text-sm font-medium text-brand-700 hover:underline dark:text-brand-300" onClick={() => setAll((v) => !v)} aria-expanded={all}>
          {all ? "Show fewer" : `Show all ${items.length}`}
        </button>
      )}
    </section>
  );
}
