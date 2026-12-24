import NotConnected from "../components/NotConnected";
import { Fragment, useEffect, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import type { CalEvent, ProjectSummary, StatusInfo, Thread, Today } from "../api/types";
import { DensityToggle } from "../lib/ui";
import BulkBar, { useSelection } from "../components/BulkBar";
import EmptyState from "../components/EmptyState";
import EventCard from "../components/EventCard";
import DaySummary, { DayButtons } from "../components/DaySummary";
import { OrganisationCheck } from "../components/Organisation";
import KpiCard from "../components/KpiCard";
import LoadProblem from "../components/LoadProblem";
import SelectAll from "../components/SelectAll";
import { useDrawer } from "../components/ThreadDrawer";
import ThreadRow from "../components/ThreadRow";
import { ago, bookingRange, day, time, until } from "../lib/format";
import { useApi } from "../lib/useApi";
import { usePinned } from "../components/Pins";
import HoverCard from "../components/HoverCard";
import { TopicDetail } from "./TopicsPage";
import { LOCALE } from "../lib/locale";
import { DueNow, ScheduledList, useScheduleLists } from "../components/ScheduledLists";

type Selection = ReturnType<typeof useSelection>;

const PINNED_SHOWN = 3;

/** A pinned topic in one line: the name, where it stands, and the full card on hover. Click to open it. */
function PinnedTopic({ p }: { p: ProjectSummary }) {
  return (
    <HoverCard content={() => <TopicDetail p={p} showClient />} className="min-w-0">
      <Link
        to={`/topics/${p.id}`}
        className={`card flex items-center gap-3 px-4 py-2.5 transition-shadow hover:shadow-md ${p.active_threads ? "" : "opacity-60"}`}
      >
        <span aria-hidden>📌</span>
        <span className="min-w-0 flex-1">
          <span className="block truncate text-sm font-semibold text-slate-900 dark:text-white">{p.name}</span>
          <span className="block truncate text-xs muted">
            {p.client ? `${p.client} · ` : ""}
            {p.active_threads} active · {ago(p.last_activity)}
          </span>
        </span>
        {p.waiting_on_me > 0 && (
          <span
            className="shrink-0 rounded-full bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-800 dark:bg-amber-900/40 dark:text-amber-300"
            title={`${p.waiting_on_me} need${p.waiting_on_me === 1 ? "s" : ""} you`}
          >
            {p.waiting_on_me}
          </span>
        )}
      </Link>
    </HoverCard>
  );
}

/** Open/closed state that survives reloads, unless `start` says how it should always start. */
function useStoredToggle(key: string, initial: boolean, start?: "open" | "closed"): [boolean, (v: boolean) => void] {
  const [open, setOpen] = useState(() => {
    if (start) return start === "open";
    const saved = localStorage.getItem(key);
    return saved === null ? initial : saved === "1";
  });
  return [
    open,
    (v: boolean) => {
      localStorage.setItem(key, v ? "1" : "0");
      setOpen(v);
    },
  ];
}

function Panel({
  id,
  title,
  sub,
  threads,
  empty,
  sel,
  open,
  onToggle,
  limit,
  compact,
}: {
  id: "needs-you" | "waiting" | "recent";
  title: string;
  sub?: string;
  threads: Thread[];
  empty: string;
  sel: Selection;
  open: boolean;
  onToggle: (open: boolean) => void;
  /** Show this many until "Show all" is pressed, so one long list doesn't dwarf the page. */
  limit?: number;
  /** Narrow rows, for the right-hand column. */
  compact?: boolean;
}) {
  const [expanded, setExpanded] = useState(false);
  const shown = limit && !expanded ? threads.slice(0, limit) : threads;
  const keys = threads.map((t) => t.key);
  const picked = keys.filter((k) => sel.has(k)).length;
  return (
    <section id={id} className="card scroll-mt-4 p-4" aria-labelledby={`${id}-h`}>
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 px-3">
        <h3 id={`${id}-h`} className="text-sm font-semibold text-slate-700 dark:text-slate-200">
          <button
            type="button"
            className="inline-flex items-center gap-2 hover:text-brand-700 dark:hover:text-brand-300"
            onClick={() => onToggle(!open)}
            aria-expanded={open}
            aria-controls={`${id}-body`}
          >
            <Chevron open={open} />
            {title} <span className="muted font-normal">({threads.length})</span>
          </button>
        </h3>
        {open && (
          <div className="flex items-center gap-4">
            {sub && <span className="text-xs muted">{sub}</span>}
            {threads.length > 1 && (
              <SelectAll
                all={picked === keys.length}
                some={picked > 0 && picked < keys.length}
                onChange={(on) => sel.setMany(keys, on)}
                label={`Select all in ${title}`}
              />
            )}
          </div>
        )}
      </div>
      {open && (
        <div id={`${id}-body`} className="mt-2">
          {threads.length ? (
            <>
              <div className="divide-y divide-slate-100 dark:divide-slate-700/40">
                {shown.map((t) => (
                  <ThreadRow key={t.key} t={t} selected={sel.has(t.key)} onSelect={(on) => sel.toggle(t.key, on)} compact={compact} todayPanel={id} />
                ))}
              </div>
              {limit && threads.length > limit && (
                <button
                  type="button"
                  className="mt-2 px-3 text-sm font-medium text-brand-700 hover:underline dark:text-brand-300"
                  onClick={() => setExpanded((v) => !v)}
                  aria-expanded={expanded}
                >
                  {expanded ? "Show fewer" : `Show all ${threads.length}`}
                </button>
              )}
            </>
          ) : (
            <EmptyState>{empty}</EmptyState>
          )}
        </div>
      )}
    </section>
  );
}

function Chevron({ open }: { open: boolean }) {
  return (
    <svg
      aria-hidden
      viewBox="0 0 20 20"
      className={`h-4 w-4 shrink-0 text-slate-400 transition-transform ${open ? "rotate-90" : ""}`}
      fill="currentColor"
    >
      <path d="M7.2 4.7a1 1 0 0 1 1.4 0l4.6 4.6a1 1 0 0 1 0 1.4l-4.6 4.6a1 1 0 1 1-1.4-1.4L11.1 10 7.2 6.1a1 1 0 0 1 0-1.4z" />
    </svg>
  );
}

/** One block per meeting in time order: grey ticks for done, a pulsing block for now, outlines for still to come. */
function MeetingStrip({ meetings, now }: { meetings: CalEvent[]; now: number }) {
  if (!meetings.length) return null;
  const done = meetings.filter((m) => new Date(m.end).getTime() <= now).length;
  return (
    <div className="flex h-5 gap-1" role="img" aria-label={`${done} of ${meetings.length} meetings done, ${meetings.length - done} to go`}>
      {meetings.map((m) => {
        const start = new Date(m.start).getTime();
        const end = new Date(m.end).getTime();
        const state = end <= now ? "done" : start <= now ? "now" : "next";
        const when = new Date(m.start).toLocaleTimeString(LOCALE, { hour: "numeric", minute: "2-digit" });
        return (
          <span
            key={m.id}
            title={`${when} ${m.subject ?? ""}${state === "done" ? " (done)" : state === "now" ? " (now)" : ""}`}
            className={`flex h-5 min-w-2 flex-1 items-center justify-center rounded text-[10px] font-bold ${
              state === "done"
                ? "bg-slate-200 text-slate-400 dark:bg-slate-700 dark:text-slate-500"
                : state === "now"
                  ? "animate-pulse bg-brand-600 text-white dark:bg-brand-500"
                  : "border-2 border-brand-500 text-brand-700 dark:border-brand-400 dark:text-brand-300"
            }`}
          >
            {state === "done" ? "✓" : ""}
          </span>
        );
      })}
    </div>
  );
}

function hoursMinutes(mins: number): string {
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  return h ? `${h}h${m ? ` ${m}m` : ""}` : `${m}m`;
}

function greeting() {
  const h = new Date().getHours();
  return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
}

/** Today's sections in their default order. "Wide" ones span the page; the rest form the column beside the timeline. */
/** Today's sections. Each sits across the top, or in the left or right column; `start` sections are lists that fold. */
const SECTIONS = [
  { id: "pinned", label: "Pinned topics", zone: "top" },
  { id: "numbers", label: "Number cards", zone: "top" },
  { id: "meeting", label: "Next meeting", zone: "left" },
  { id: "needs", label: "Needs you", zone: "left", start: true },
  { id: "waiting", label: "Waiting on others", zone: "left", start: true },
  { id: "recent", label: "Last 24 hours", zone: "left", start: true },
  { id: "timeline", label: "Day's timeline", zone: "right" },
  { id: "scheduled", label: "Scheduled", zone: "right" },
] as const;
type SectionId = (typeof SECTIONS)[number]["id"];
type Zone = "top" | "left" | "right";
type Start = "open" | "closed";
const ZONES: { id: Zone; label: string }[] = [
  { id: "top", label: "Across the top" },
  { id: "left", label: "Left column" },
  { id: "right", label: "Right column" },
];
const DEFAULT_ORDER = SECTIONS.map((s) => s.id) as SectionId[];
const DEFAULT_ZONE = Object.fromEntries(SECTIONS.map((s) => [s.id, s.zone])) as Record<SectionId, Zone>;
const FOLDS = new Set<SectionId>(SECTIONS.filter((s) => "start" in s).map((s) => s.id));
const LAYOUT_KEY = "saw_today_layout";
type Saved = { order: SectionId[]; hidden: SectionId[]; zone?: Partial<Record<SectionId, Zone>>; start?: Partial<Record<SectionId, Start>> };

/** Where each section goes, which are hidden and how lists start; remembered on this computer. Sections added later join at the end. */
function useLayout() {
  const [saved, setSaved] = useState<Saved>(() => {
    try {
      const v = JSON.parse(localStorage.getItem(LAYOUT_KEY) || "null");
      if (Array.isArray(v?.order) && Array.isArray(v?.hidden)) return v;
    } catch {
      /* fall back to the default */
    }
    return { order: DEFAULT_ORDER, hidden: [] };
  });
  const order = [...saved.order.filter((id) => DEFAULT_ORDER.includes(id)), ...DEFAULT_ORDER.filter((id) => !saved.order.includes(id))];
  const zone = (id: SectionId): Zone => saved.zone?.[id] ?? DEFAULT_ZONE[id];
  const hidden = new Set(saved.hidden);
  const save = (next: Partial<Saved>) => {
    const v = { ...saved, order, ...next };
    localStorage.setItem(LAYOUT_KEY, JSON.stringify(v));
    setSaved(v);
  };
  return {
    order,
    hidden,
    zone,
    inZone: (z: Zone) => order.filter((id) => zone(id) === z),
    start: (id: SectionId): Start | undefined => saved.start?.[id],
    isDefault: !saved.hidden.length && !Object.keys(saved.zone ?? {}).length && !Object.keys(saved.start ?? {}).length && order.every((id, i) => id === DEFAULT_ORDER[i]),
    /** Put `id` in zone `z`, before `before` (or at the end of the zone). */
    place(id: SectionId, z: Zone, before?: SectionId) {
      const rest = order.filter((x) => x !== id);
      const at = before ? rest.indexOf(before) : -1;
      if (at >= 0) rest.splice(at, 0, id);
      else {
        const last = rest.map((x, i) => (zone(x) === z ? i : -1)).filter((i) => i >= 0).pop();
        rest.splice(last == null ? rest.length : last + 1, 0, id);
      }
      save({ order: rest, zone: { ...saved.zone, [id]: z } });
    },
    move(id: SectionId, by: -1 | 1) {
      const mine = order.filter((x) => zone(x) === zone(id));
      const i = mine.indexOf(id);
      const other = mine[i + by];
      if (!other) return;
      const next = [...order];
      const [a, b] = [next.indexOf(id), next.indexOf(other)];
      [next[a], next[b]] = [next[b], next[a]];
      save({ order: next });
    },
    toggle(id: SectionId) {
      save({ hidden: hidden.has(id) ? [...hidden].filter((x) => x !== id) : [...hidden, id] });
    },
    setStart(id: SectionId, v: Start | "") {
      const start = { ...saved.start };
      if (v) start[id] = v;
      else delete start[id];
      save({ start });
    },
    reset() {
      localStorage.removeItem(LAYOUT_KEY);
      setSaved({ order: DEFAULT_ORDER, hidden: [] });
    },
  };
}
type Layout = ReturnType<typeof useLayout>;

function Customise({ layout, onClose }: { layout: Layout; onClose: () => void }) {
  const [dragging, setDragging] = useState<SectionId | null>(null);
  const label = (id: SectionId) => SECTIONS.find((s) => s.id === id)?.label ?? id;
  const arrow = "rounded px-1.5 text-slate-500 hover:bg-slate-100 hover:text-brand-700 disabled:opacity-30 disabled:hover:bg-transparent dark:hover:bg-slate-700";
  const drop = (z: Zone, before?: SectionId) => (e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    if (dragging && dragging !== before) layout.place(dragging, z, before);
    setDragging(null);
  };
  return (
    <section className="card p-4" aria-labelledby="customise-h">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 id="customise-h" className="text-sm font-semibold text-slate-700 dark:text-slate-200">
          Customise Today
        </h2>
        <div className="flex gap-2">
          <button type="button" className="btn-secondary px-2.5 py-1 text-xs" onClick={layout.reset} disabled={layout.isDefault} title="Put every panel back where it started">
            Reset
          </button>
          <button type="button" className="btn-primary px-2.5 py-1 text-xs" onClick={onClose}>
            Done
          </button>
        </div>
      </div>
      <p className="mt-1 text-xs muted">
        Drag sections between the top and the two columns, or use the arrows and the column menu. Untick a section to hide it. For lists, choose whether they start
        open, closed, or as you last left them. Saved on this computer.
      </p>
      <div className="mt-3 grid gap-4 md:grid-cols-3">
        {ZONES.map((z) => {
          const ids = layout.inZone(z.id);
          return (
            <div key={z.id} onDragOver={(e) => e.preventDefault()} onDrop={drop(z.id)} className={`rounded-lg border border-dashed p-2 ${dragging ? "border-brand-400 bg-brand-50/40 dark:bg-brand-900/20" : "border-slate-200 dark:border-slate-700"}`}>
              <div className="eyebrow mb-1 px-1">{z.label}</div>
              {!ids.length && <p className="px-1 py-2 text-xs muted">Drop a section here</p>}
              <ul className="divide-y divide-slate-100 dark:divide-slate-700/40">
                {ids.map((id, i) => (
                  <li
                    key={id}
                    draggable
                    onDragStart={() => setDragging(id)}
                    onDragEnd={() => setDragging(null)}
                    onDragOver={(e) => e.preventDefault()}
                    onDrop={drop(z.id, id)}
                    className={`space-y-1 py-1.5 ${dragging === id ? "opacity-40" : ""}`}
                  >
                    <div className="flex items-center gap-1.5">
                      <span aria-hidden className="cursor-grab select-none px-0.5 text-slate-400" title="Drag to move">
                        ⋮⋮
                      </span>
                      <label className="flex min-w-0 flex-1 items-center gap-2 text-sm">
                        <input type="checkbox" checked={!layout.hidden.has(id)} onChange={() => layout.toggle(id)} />
                        <span className={`truncate ${layout.hidden.has(id) ? "muted line-through" : ""}`}>{label(id)}</span>
                      </label>
                      <button type="button" className={arrow} disabled={i === 0} onClick={() => layout.move(id, -1)} aria-label={`Move ${label(id)} up`}>
                        ↑
                      </button>
                      <button type="button" className={arrow} disabled={i === ids.length - 1} onClick={() => layout.move(id, 1)} aria-label={`Move ${label(id)} down`}>
                        ↓
                      </button>
                    </div>
                    <div className="flex flex-wrap gap-1.5 pl-6 text-xs">
                      <select className="input h-7 w-auto py-0 text-xs" value={z.id} onChange={(e) => layout.place(id, e.target.value as Zone)} aria-label={`Where ${label(id)} goes`}>
                        {ZONES.map((o) => (
                          <option key={o.id} value={o.id}>
                            {o.label}
                          </option>
                        ))}
                      </select>
                      {FOLDS.has(id) && (
                        <select className="input h-7 w-auto py-0 text-xs" value={layout.start(id) ?? ""} onChange={(e) => layout.setStart(id, e.target.value as Start | "")} aria-label={`How ${label(id)} starts`}>
                          <option value="">Starts as I left it</option>
                          <option value="open">Starts open</option>
                          <option value="closed">Starts closed</option>
                        </select>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            </div>
          );
        })}
      </div>
    </section>
  );
}

export default function TodayPage() {
  const { data: status } = useApi<StatusInfo>("/api/status");
  const { data: pinned } = usePinned(60000);
  const { version } = useDrawer();
  const { data, error, loadedAt, reload } = useApi<Today>("/api/today", 60000);
  const { data: lists } = useScheduleLists();
  const all = data ? [...data.needs_me, ...data.waiting_on_others, ...data.recent] : [];
  const sel = useSelection([...new Set(all.map((t) => t.key))]);
  const layout = useLayout();
  const [needsOpen, setNeedsOpen] = useStoredToggle("saw_today_needs_open", true, layout.start("needs"));
  const [waitingOpen, setWaitingOpen] = useStoredToggle("saw_today_waiting_open", false, layout.start("waiting"));
  const [recentOpen, setRecentOpen] = useStoredToggle("saw_today_recent_open", true, layout.start("recent"));
  const [customising, setCustomising] = useState(false);
  const [summary, setSummary] = useState<"start" | "wrap" | null>(null);
  const pendingScroll = useRef<string | null>(null);
  useEffect(() => {
    if (version) reload();
  }, [version, reload]);
  // Scroll after the panel has opened and rendered.
  useEffect(() => {
    if (pendingScroll.current) {
      document.getElementById(pendingScroll.current)?.scrollIntoView({ behavior: "smooth", block: "start" });
      pendingScroll.current = null;
    }
  });

  if (!data) return error ? <LoadProblem error={error} reload={reload} /> : <div className="muted">Loading…</div>;

  const c = data.counts;
  const now = Date.now();
  const next = data.agenda.find((e) => !e.personal && !e.solo && !e.background && new Date(e.start).getTime() > now);
  const meetings = data.agenda.filter((e) => !e.personal && !e.solo && !e.all_day && !e.background);
  // The meeting to focus on: the one happening now, else the next one.
  const focus =
    meetings.find((e) => new Date(e.start).getTime() <= now && new Date(e.end).getTime() > now) ?? next;
  // All-day events and bookings that run for days: context in a strip, not meetings in the timeline.
  const strip = data.agenda.filter((e) => e.all_day || e.background);
  const timed = data.agenda.filter((e) => !e.all_day && !e.background);
  // Bookings that run for days are listed under tomorrow but not counted.
  const tomorrowCount = data.counts.tomorrow ?? data.tomorrow.filter((e) => !e.background).length;
  const goTo = (id: string, open?: (v: boolean) => void) => {
    open?.(true);
    pendingScroll.current = id;
    document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  const hidden = layout.hidden;
  const blocks: Record<string, ReactNode> = {
    pinned: pinned?.home.length ? (
      <section aria-labelledby="pinned-h">
        <div className="mb-1.5 flex items-baseline justify-between gap-3">
          <h2 id="pinned-h" className="eyebrow">
            Pinned
          </h2>
          {pinned.home.length > PINNED_SHOWN && (
            <Link to="/topics" className="text-xs text-brand-700 hover:underline dark:text-brand-300">
              {pinned.home.length - PINNED_SHOWN} more pinned
            </Link>
          )}
        </div>
        <div className="grid gap-3 md:grid-cols-3">
          {pinned.home.slice(0, PINNED_SHOWN).map((p) => (
            <PinnedTopic key={p.id} p={p} />
          ))}
        </div>
      </section>
    ) : null,
    numbers: (
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <KpiCard
          label="Needs you"
          value={c.needs_me}
          hint="Replies or actions you owe, last 14 days"
          attention={c.needs_me > 0}
          onClick={hidden.has("needs") ? undefined : () => goTo("needs-you", setNeedsOpen)}
          to={hidden.has("needs") ? "/conversations" : undefined}
        />
        <KpiCard
          label="Asked of me"
          value={c.asks_of_me + c.tasks}
          hint={
            <span
              className="block truncate"
              title={`${c.asks_of_me} asked of me in conversations, ${c.tasks} To Do task${c.tasks === 1 ? "" : "s"}${
                c.tasks_overdue ? ` (${c.tasks_overdue} overdue)` : c.tasks_due ? ` (${c.tasks_due} due this week)` : ""
              }, and ${c.my_commitments} thing${c.my_commitments === 1 ? "" : "s"} I said I'd do`}
            >
              {c.asks_of_me} asks · {c.tasks} task{c.tasks === 1 ? "" : "s"}
              {c.tasks_overdue > 0 ? (
                <span className="font-semibold text-red-600 dark:text-red-400"> ({c.tasks_overdue} overdue)</span>
              ) : c.tasks_due > 0 ? (
                ` (${c.tasks_due} due)`
              ) : (
                ""
              )}{" "}
              · {c.my_commitments} I promised
            </span>
          }
          attention={c.tasks_overdue > 0}
          to="/asks"
        />
        <KpiCard
          label="Waiting on others"
          value={c.waiting_on_others}
          hint="The ball's in their court"
          onClick={hidden.has("waiting") ? undefined : () => goTo("waiting", setWaitingOpen)}
          to={hidden.has("waiting") ? "/conversations" : undefined}
        />
        <KpiCard
          label="Meetings today"
          value={!c.meetings ? "None" : c.meetings_left ? `${c.meetings_left} to go` : "All done"}
          extra={<MeetingStrip meetings={meetings} now={now} />}
          hint={
            next ? (
              <span className="block truncate" title={`Next: ${next.subject ?? ""} ${until(next.start)}`}>
                Next: <span className="font-medium text-slate-700 dark:text-slate-200">{next.subject}</span> {until(next.start)}
                {c.meeting_minutes_left > 0 && ` · ${hoursMinutes(c.meeting_minutes_left)} in meetings`}
              </span>
            ) : c.meetings ? (
              "That's it for meetings today"
            ) : (
              "No meetings today"
            )
          }
          onClick={() => goTo(hidden.has("meeting") ? "timeline" : "your-day")}
        />
      </div>
    ),
    meeting: (
      <div id="your-day" className="scroll-mt-4">
        <div className="eyebrow mb-1.5">{!focus ? "Meetings" : new Date(focus.start).getTime() <= now ? "Happening now" : `Next · ${until(focus.start)}`}</div>
        {focus ? <EventCard e={focus} /> : <EmptyState>{data.agenda.length ? "No more meetings today." : "Nothing in the calendar today."}</EmptyState>}
      </div>
    ),
    needs: (
      <Panel
        id="needs-you"
        title="Needs you"
        sub="last 14 days"
        threads={data.needs_me}
        empty="Nothing is waiting on you. Nice."
        sel={sel}
        open={needsOpen}
        onToggle={setNeedsOpen}
        limit={6}
        compact={layout.zone("needs") === "right"}
      />
    ),
    waiting: (
      <Panel
        id="waiting"
        title="Waiting on others"
        threads={data.waiting_on_others}
        empty="You're not waiting on anyone."
        sel={sel}
        open={waitingOpen}
        onToggle={setWaitingOpen}
        limit={6}
        compact={layout.zone("waiting") === "right"}
      />
    ),
    recent: (
      <Panel
        id="recent"
        title="Last 24 hours"
        sub="not yet handled"
        threads={data.recent}
        empty="Nothing new in the last day that still needs a look."
        sel={sel}
        open={recentOpen}
        onToggle={setRecentOpen}
        limit={6}
        compact={layout.zone("recent") === "right"}
      />
    ),
    scheduled: lists?.upcoming.length ? <ScheduledList items={lists.upcoming} /> : null,
  };

  const timeline = (
    <section id="timeline" className="min-w-0 scroll-mt-4" aria-labelledby="timeline-h">
      <h3 id="timeline-h" className="eyebrow mb-1.5">
        Today
      </h3>
      <div className="card p-4">
        {strip.length > 0 && (
          <ul className="mb-2 space-y-0.5 border-b border-slate-100 pb-2 text-xs text-slate-500 dark:border-slate-700 dark:text-slate-400">
            {strip.map((e) => {
              const when = e.all_day ? "All day" : bookingRange(e, now);
              return (
                <li key={e.id} className="truncate" title={`${when}: ${e.subject ?? ""}`}>
                  <span className="font-medium">{when}:</span> {e.subject}
                </li>
              );
            })}
          </ul>
        )}
        {timed.length ? (
          <ul className="space-y-1 text-sm">
            {timed.map((e) => {
              const done = new Date(e.end).getTime() <= now;
              const live = !done && new Date(e.start).getTime() <= now;
              return (
                <li key={e.id} className={`flex items-baseline gap-3 ${done ? "text-slate-400 dark:text-slate-500" : ""}`}>
                  <span className={`w-[4.5rem] shrink-0 whitespace-nowrap tabular-nums ${live ? "font-semibold text-brand-700 dark:text-brand-300" : done ? "" : "font-semibold"}`}>
                    {done ? "✓ " : ""}
                    {time(e.start)}
                  </span>
                  <span className={`min-w-0 flex-1 truncate ${live ? "font-semibold" : ""}`} title={e.subject ?? ""}>
                    {e.subject}
                  </span>
                  {e.project && !done && <span className="max-w-[40%] truncate text-xs text-brand-600 dark:text-brand-400" title={e.project}>{e.project}</span>}
                </li>
              );
            })}
          </ul>
        ) : (
          <p className="text-sm muted">{strip.length ? "Nothing else in the calendar." : "Nothing in the calendar."}</p>
        )}
        {meetings.length > 0 && (
          <div className="mt-3 h-1.5 overflow-hidden rounded bg-slate-100 dark:bg-slate-700" aria-hidden>
            <div className="h-full bg-brand-500" style={{ width: `${Math.round((100 * meetings.filter((m) => new Date(m.end).getTime() <= now).length) / meetings.length)}%` }} />
          </div>
        )}
        {data.tomorrow.length > 0 && (
          <details className="mt-3 text-sm">
            <summary className="cursor-pointer select-none text-slate-500 hover:text-brand-700 dark:text-slate-400 dark:hover:text-brand-300">
              Tomorrow{tomorrowCount ? ` (${tomorrowCount})` : ""}
            </summary>
            <ul className="mt-1.5 space-y-1">
              {data.tomorrow.map((e) => (
                <li key={e.id} className="flex gap-3">
                  <span className="min-w-14 shrink-0 whitespace-nowrap tabular-nums muted">
                    {e.all_day ? "All day" : e.background ? bookingRange(e, now) : time(e.start)}
                  </span>
                  <span className="min-w-0 flex-1 truncate">{e.subject}</span>
                  {e.project && <span className="shrink-0 truncate text-xs text-brand-600 dark:text-brand-400">{e.project}</span>}
                </li>
              ))}
            </ul>
          </details>
        )}
      </div>
    </section>
  );

  const blocksAll: Record<SectionId, ReactNode> = { ...(blocks as Record<SectionId, ReactNode>), timeline };
  const shown = (z: Zone) => layout.inZone(z).filter((id) => !hidden.has(id) && blocksAll[id]);
  const [top, left, right] = [shown("top"), shown("left"), shown("right")];
  const col = (ids: SectionId[]) => ids.map((id) => <Fragment key={id}>{blocksAll[id]}</Fragment>);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 id="today-h" tabIndex={-1} className="text-2xl font-bold outline-none">
            {greeting()}
            {status?.me?.given ? `, ${status.me.given}` : ""}
          </h1>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
            {day(new Date().toISOString())} · {c.meetings_left ? `${c.meetings_left} meeting${c.meetings_left === 1 ? "" : "s"} left` : "no more meetings"} · {c.needs_me} need
            {c.needs_me === 1 ? "s" : ""} you
          </p>
            <NotConnected what="Teams chats, meeting recaps, files and tasks" />
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <DayButtons onOpen={setSummary} />
          <button type="button" className="btn-secondary px-2.5 py-1 text-xs" aria-expanded={customising} onClick={() => setCustomising((v) => !v)} title="Choose which panels Today shows, and where">
            Customise
          </button>
          <DensityToggle />
        </div>
      </div>

      <LoadProblem error={error} loadedAt={loadedAt} reload={reload} />
      {customising && <Customise layout={layout} onClose={() => setCustomising(false)} />}
      <OrganisationCheck />
      {status?.backup_overdue && (
        <p role="status" className="card border-l-4 border-l-amber-500 px-4 py-3 text-sm">
          There's been no good backup for a few days.{" "}
          <Link to="/settings#backup" className="font-semibold text-brand-700 underline dark:text-brand-300">
            Check Backup in Settings
          </Link>
        </p>
      )}
      {summary && <DaySummary key={summary} kind={summary} agenda={data.agenda} onClose={() => setSummary(null)} />}
      {/* Reminders whose time has come go above everything else, until they're dealt with. */}
      {lists && lists.due.length > 0 && <DueNow lists={lists} />}

      {col(top)}
      {/* Two columns when both have something; a short right column stays in view while scrolling. */}
      {left.length > 0 && right.length > 0 ? (
        <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
          <div className="min-w-0 space-y-4">{col(left)}</div>
          <div className={`min-w-0 space-y-4 ${right.length === 1 ? "lg:sticky lg:top-4" : ""}`}>{col(right)}</div>
        </div>
      ) : (
        (left.length > 0 || right.length > 0) && <div className="space-y-4">{col(left.length ? left : right)}</div>
      )}
      {!top.length && !left.length && !right.length && <EmptyState>Every section is hidden. Use Customise to bring some back.</EmptyState>}
      <BulkBar keys={sel.keys} onClear={sel.clear} />
    </div>
  );
}
