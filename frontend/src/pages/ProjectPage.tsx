import { lazy, Suspense, useEffect, useRef, useState, type ReactNode } from "react";
import { usePrep } from "../components/MeetingPrep";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { ItemActions, ItemEvidence, useItemActions } from "../components/ItemActions";
import type { AskRef, CalEvent, DecisionRef, ItemState, ProjectDetail, Status } from "../api/types";
import BulkBar, { useSelection } from "../components/BulkBar";
import EmptyState from "../components/EmptyState";
import EventCard from "../components/EventCard";
import FileList from "../components/FileList";
import SelectAll from "../components/SelectAll";
import { SourceCounts } from "../components/SourceIcon";
import TaskList from "../components/TaskList";
import TopicNotes from "../components/TopicNotes";
import { TopicRemovalProvider, TopicRemovedItems } from "../components/TopicRemoval";
import { SessionRows } from "./CopilotPage";
import { PinButtons } from "../components/Pins";
import { useDrawer } from "../components/ThreadDrawer";
import ThreadRow from "../components/ThreadRow";
import { ago, bookingRange, time } from "../lib/format";
import { CLIENT_STYLE, KIND_HINT, KIND_ICON, KIND_LABEL, KIND_STYLE } from "../lib/topics";
import { useApi } from "../lib/useApi";
import { LOCALE } from "../lib/locale";

const AskPage = lazy(() => import("./AskPage"));

type Filter = Status | "all" | "attention";

const FILTERS: { label: string; value: Filter }[] = [
  { label: "All", value: "all" },
  { label: "Needs attention", value: "attention" },
  { label: "Needs you", value: "waiting_on_me" },
  { label: "Waiting on others", value: "waiting_on_others" },
  { label: "FYI", value: "fyi" },
  { label: "Done", value: "done" },
  { label: "Acknowledged", value: "acknowledged" },
  { label: "Dismissed", value: "dismissed" },
];

type Tab = "overview" | "conversations" | "meetings" | "documents" | "people" | "decisions" | "copilot" | "notes" | "ask";

function Card({ title, count, action, children, accent }: { title: string; count?: number; action?: ReactNode; children: ReactNode; accent?: string }) {
  const id = `c-${title.replace(/\W+/g, "-").toLowerCase()}`;
  return (
    <section className={`card p-4 ${accent ? `border-l-4 ${accent}` : ""}`} aria-labelledby={id}>
      <div className="mb-2 flex items-baseline justify-between gap-2">
        <h3 id={id} className="text-sm font-semibold text-slate-700 dark:text-slate-200">
          {title} {count !== undefined && <span className="muted font-normal">({count})</span>}
        </h3>
        {action}
      </div>
      {children}
    </section>
  );
}

function More({ onClick, children }: { onClick: () => void; children: ReactNode }) {
  return (
    <button type="button" onClick={onClick} className="text-xs font-medium text-brand-700 hover:underline dark:text-brand-300">
      {children}
    </button>
  );
}

/** Asked of me, I said I'd and Waiting on others, three short lists side by side. */
function OpenLoops({ loops, seeAll }: { loops: ProjectDetail["loops"]; seeAll: string }) {
  const { open, refresh } = useDrawer();
  const { shown, markItem, undoKey } = useItemActions(refresh);
  const [selected, setSelected] = useState<number | null>(null);
  const [showAll, setShowAll] = useState(false);
  const panel = useRef<HTMLDivElement>(null);
  const detail = useRef<HTMLDivElement>(null);
  useEffect(() => { detail.current?.focus(); }, [selected]);
  const cols: { view: string; title: string; items: AskRef[]; who?: "from" | "who"; accent: string }[] = [
    { view: "asks", title: "Requests", items: shown(loops.asks), who: "from", accent: "border-amber-500 dark:border-amber-400" },
    { view: "mine", title: "My promises", items: shown(loops.mine), accent: "border-brand-600 dark:border-brand-400" },
    { view: "theirs", title: "Waiting on others", items: shown(loops.theirs), who: "who", accent: "border-slate-400 dark:border-slate-500" },
  ];
  const item = cols.flatMap(c => c.items).find(a => a.id === selected);
  function changeItem(state: ItemState) {
    if (!item) return;
    if (state !== "open") {
      setSelected(null);
      panel.current?.focus({ preventScroll: true });
    }
    markItem(item, state);
  }
  const total = cols.reduce((n, c) => n + c.items.length, 0);
  return (
    <Card title="Open loops" action={<span className="text-xs muted">Last 30 days</span>}>
      <div ref={panel} tabIndex={-1} onKeyDown={undoKey} className="rounded focus-visible:ring-2 focus-visible:ring-brand-400">
        {total ? (
          <div className="grid gap-4 md:grid-cols-3">
            {cols.map((c) => (
              <div key={c.title} className={`border-l-2 pl-3 ${c.accent}`}>
                <Link to={`${seeAll}&view=${c.view}`} className="mb-1 block text-sm font-semibold text-brand-700 hover:underline dark:text-brand-300">
                  {c.title} · {c.items.length} item{c.items.length === 1 ? "" : "s"}
                </Link>
                {c.items.length ? (
                  <ul className="space-y-1.5 text-sm">
                    {(showAll ? c.items : c.items.slice(0, 3)).map((l) => (
                      <li key={l.id}>
                        <button
                          type="button"
                          aria-expanded={selected === l.id}
                          className="line-clamp-2 text-left hover:text-brand-700 aria-expanded:font-semibold aria-expanded:text-brand-700 dark:hover:text-brand-300 dark:aria-expanded:text-brand-300"
                          onClick={() => setSelected(selected === l.id ? null : l.id)}
                          title={`${l.text}${c.who && l[c.who] ? ` — ${l[c.who]}` : ""} (${l.title})`}
                        >
                          {l.text}
                          {c.who && l[c.who] && <span className="muted"> — {l[c.who]}</span>}
                          {l.due && <span className="text-amber-700 dark:text-amber-300"> (due {l.due})</span>}
                        </button>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-sm muted">Nothing.</p>
                )}
              </div>
            ))}
          </div>
        ) : (
          <p className="text-sm muted">No open asks or promises.</p>
        )}
        {cols.some(c => c.items.length > 3) && (
          <button type="button" className="mt-2 text-xs muted hover:underline" aria-expanded={showAll}
            onClick={() => { setShowAll(!showAll); setSelected(null); }}>
            {showAll ? "Show fewer" : "Show all open loops"}
          </button>
        )}
        {item && (
          <div key={item.id} role="region" aria-label="Open item" tabIndex={-1}
            ref={detail} className="mt-3 space-y-2 rounded-lg bg-slate-50 p-3 text-sm outline-none dark:bg-slate-700/40"
            onKeyDown={(e) => {
              if (e.key === "Escape") { setSelected(null); panel.current?.focus(); }
              if (e.target !== e.currentTarget || e.repeat || e.ctrlKey || e.metaKey || e.altKey) return;
              if (e.key === "c") changeItem("done");
              if (e.key === "h") changeItem("on_hold");
              if (e.key === "n") changeItem("not_needed");
              if (e.key === "s" && item.proposal) changeItem("open");
            }}>
            <p className="font-medium [overflow-wrap:anywhere]">{item.text}</p>
            <button type="button" onClick={() => open(item.thread)} className="text-left text-xs text-brand-700 hover:underline dark:text-brand-300">
              {item.title || "Open conversation"} →
            </button>
            <ItemEvidence item={item} expanded />
            <ItemActions item={item} includeDone onChange={changeItem} />
          </div>
        )}
      </div>
    </Card>
  );
}

/** One line per meeting: when, what, who's coming, join. */
function MeetingRow({ e }: { e: CalEvent }) {
  const { openPrep, preparedAt } = usePrep();
  const now = Date.now();
  const live = new Date(e.start).getTime() <= now && new Date(e.end).getTime() > now;
  const d = new Date(e.start);
  const today = new Date().toDateString() === d.toDateString();
  const when = today ? "Today" : d.toLocaleDateString(LOCALE, { weekday: "short", day: "numeric", month: "short" });
  const ext = e.attendee_orgs.filter((o) => !o.internal).map((o) => `${o.name} ${o.count}`);
  return (
    <li className="flex items-start gap-3 py-2 text-sm">
      <div className="w-24 shrink-0 tabular-nums">
        <div className={`font-medium ${live && !e.background ? "text-brand-700 dark:text-brand-300" : ""}`}>{live && !e.background ? "Now" : when}</div>
        <div className="text-xs muted">{e.all_day ? "All day" : e.background ? bookingRange(e, now) : `${time(e.start)} – ${time(e.end)}`}</div>
      </div>
      <div className="min-w-0 flex-1">
        <div className="truncate font-medium" title={e.subject ?? ""}>
          {e.subject}
        </div>
        <div className="truncate text-xs muted">
          {e.organised_by_me ? "Organised by me" : e.organizer ? `Organiser: ${e.organizer}` : ""}
          {ext.length > 0 && ` · With ${ext.join(", ")}`}
        </div>
      </div>
      {!e.solo && !e.all_day && !e.background && new Date(e.end).getTime() > now && (
        <button type="button" className="btn-secondary shrink-0 px-2.5 py-0.5 text-xs" onClick={() => openPrep(e)}>
          {preparedAt(e.id) ? "✓ Brief" : "Prep me"}
        </button>
      )}
      {e.join_url && (
        <a href={e.join_url} target="_blank" rel="noreferrer" className="btn-primary shrink-0 px-2.5 py-0.5 text-xs">
          Join
        </a>
      )}
    </li>
  );
}

function Stat({ value, label, tone, onClick }: { value: number | string; label: string; tone?: string; onClick?: () => void }) {
  const body = (
    <>
      <span className={`font-semibold tabular-nums ${tone ?? "text-slate-900 dark:text-white"}`}>{value}</span>{" "}
      <span className="text-slate-500 dark:text-slate-400">{label}</span>
    </>
  );
  return onClick ? (
    <button type="button" onClick={onClick} className="rounded hover:underline">
      {body}
    </button>
  ) : (
    <span>{body}</span>
  );
}

/** A topic (/topics/:id, 0 = nothing filed) or a client (/clients/:id). */
const TAB_TIPS: Record<string, string> = {
  overview: "The summary: what's open, what's waiting, what's next",
  conversations: "Every mail thread, Teams chat and Engage thread about it",
  meetings: "Upcoming and recent meetings about it",
  documents: "Files used in its conversations and folders",
  people: "Who's involved, from its conversations and meetings",
  decisions: "Decisions made in its conversations",
  copilot: "Your Copilot Chat conversations and Cowork tasks about it",
  notes: "Your own notes and links; Ask uses them too",
  ask: "Questions answered about this one only",
};

export default function ProjectPage({ client = false }: { client?: boolean }) {
  const { id } = useParams();
  const [params, setParams] = useSearchParams();
  const tab = (params.get("tab") as Tab) || "overview";
  const { version } = useDrawer();
  const { data, error, reload } = useApi<ProjectDetail>(client ? `/api/clients/${id}` : `/api/projects/${id}`);
  const [filter, setFilter] = useState<Filter>("all");
  const tabsRef = useRef<HTMLDivElement>(null);
  const parked = new Set(data?.parked);
  const open = (data?.threads ?? []).filter((t) =>
    (t.status === "waiting_on_me" || t.status === "waiting_on_others") && !parked.has(t.key));
  const threads = !data
    ? []
    : filter === "all"
      ? data.threads.filter((t) => t.status !== "dismissed")
      : filter === "attention"
        ? open
        : (filter === "waiting_on_me" || filter === "waiting_on_others" ? open : data.threads).filter((t) => t.status === filter);
  const sel = useSelection(threads.map((t) => t.key));
  useEffect(() => {
    if (version) reload();
  }, [version, reload]);

  if (error) return <div className="text-red-600 dark:text-red-400">{error}</div>;
  if (!data) return <div className="muted">Loading…</div>;
  const s = data.summary;
  const now = Date.now();
  const upcoming = data.events.filter((e) => new Date(e.end).getTime() > now);
  const asksLink = client ? `/asks?client=${data.id}` : `/asks?project=${data.id}`;
  const kind = data.kind && data.kind !== "client" ? data.kind : null;
  // On a client or theme page, conversations belong to different topics, so show them.
  const showTopic = client || kind === "theme" || data.id === 0;
  const needs = open.filter((t) => t.status === "waiting_on_me").length;
  const active = data.threads.filter((t) => t.status !== "dismissed");

  const go = (t: Tab, status?: Filter) => {
    if (status) setFilter(status);
    setParams(t === "overview" ? {} : { tab: t }, { replace: true });
    tabsRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  };
  const TABS: { id: Tab; label: string; count?: number }[] = [
    { id: "overview", label: "Overview" },
    { id: "conversations", label: "Conversations", count: active.length },
    { id: "meetings", label: "Meetings", count: upcoming.length },
    { id: "documents", label: "Documents", count: data.files.length },
    { id: "people", label: "People", count: data.people.length },
    { id: "decisions", label: "Decisions", count: data.loops.decisions.length },
    ...((data.copilot?.length ?? 0) > 0 ? ([{ id: "copilot", label: "Copilot", count: data.copilot!.length }] as const) : []),
    ...(!Number(id) ? [] : ([{ id: "notes", label: "Notes & links" }, { id: "ask", label: "Ask" }] as const)),
  ];

  return (
    <TopicRemovalProvider key={`${client ? "client" : "topic"}-${id}`} topicId={!client && Number(id) > 0 ? Number(id) : null} onChanged={reload}>
    <div className="space-y-5">
      <div>
        <Link to="/topics" className="text-sm text-brand-600 hover:underline dark:text-brand-400">
          ← Topics
        </Link>
        <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1">
          <h1 className="text-2xl font-bold">{data.id === 0 ? "No client or topic" : data.name}</h1>
          {client && <span className={`rounded px-1.5 py-0.5 text-xs ${CLIENT_STYLE}`}>Client</span>}
          {kind && (
            <span className={`rounded px-1.5 py-0.5 text-xs ${KIND_STYLE[kind]}`} title={KIND_HINT[kind]}>
              <span aria-hidden>{KIND_ICON[kind]} </span>
              {KIND_LABEL[kind]}
            </span>
          )}
          {data.client && !client && (
            <Link to={`/clients/${data.client_id}`} className={`rounded px-1.5 py-0.5 text-xs hover:underline ${CLIENT_STYLE}`}>
              {data.client}
            </Link>
          )}
          {!client && data.id !== 0 && <PinButtons projectId={data.id} />}
        </div>
        {data.description && <p className="reading mt-1.5 text-sm text-slate-700 dark:text-slate-300">{data.description}</p>}
        {data.topics && data.topics.length > 0 && (
          <p className="mt-1.5 flex flex-wrap items-center gap-1.5 text-sm">
            <span className="muted">Topics:</span>
            {data.topics.map((t) => (
              <Link key={t.id} to={`/topics/${t.id}`} className={`rounded px-1.5 py-0.5 text-xs hover:underline ${KIND_STYLE[t.kind]}`}>
                <span aria-hidden>{KIND_ICON[t.kind]} </span>
                {t.name}
              </Link>
            ))}
          </p>
        )}
        <div className="mt-3 flex flex-wrap items-center gap-x-5 gap-y-1 text-sm">
          <Stat
            value={needs}
            label={needs === 1 ? "conversation needs you" : "conversations need you"}
            tone={needs ? "text-amber-700 dark:text-amber-300" : undefined}
            onClick={() => go("conversations", "waiting_on_me")}
          />
          <Stat value={open.length - needs} label={open.length - needs === 1 ? "conversation waiting on others" : "conversations waiting on others"} onClick={() => go("conversations", "waiting_on_others")} />
          {data.tasks.length > 0 && <Link to={`${asksLink}&view=tasks`} className="hover:underline"><Stat value={data.tasks.length} label={data.tasks.length === 1 ? "task" : "tasks"} /></Link>}
          <Stat value={active.length} label="conversations (30 days)" onClick={() => go("conversations", "all")} />
          <Stat value={upcoming.length} label={upcoming.length === 1 ? "meeting coming up" : "meetings coming up"} onClick={() => go("meetings")} />
          <span className="text-slate-500 dark:text-slate-400">Last activity {ago(s.last_activity)}</span>
        </div>
      </div>

      <div ref={tabsRef} className="scroll-mt-2 border-b border-slate-200 dark:border-slate-700">
        <div role="tablist" aria-label="Sections" className="-mb-px flex flex-wrap gap-x-1">
          {TABS.map((t, i) => (
            <button
              key={t.id}
              role="tab"
              title={TAB_TIPS[t.id]}
              id={`tab-${t.id}`}
              aria-selected={tab === t.id}
              aria-controls="tab-panel"
              tabIndex={tab === t.id ? 0 : -1}
              onClick={() => go(t.id)}
              onKeyDown={(e) => {
                const next = e.key === "Home" ? 0 : e.key === "End" ? TABS.length - 1
                  : e.key === "ArrowRight" ? (i + 1) % TABS.length : e.key === "ArrowLeft" ? (i + TABS.length - 1) % TABS.length : -1;
                if (next < 0) return;
                e.preventDefault();
                go(TABS[next].id);
                document.getElementById(`tab-${TABS[next].id}`)?.focus();
              }}
              className={`border-b-2 px-3 py-2 text-sm font-medium ${
                tab === t.id
                  ? "border-brand-600 text-brand-700 dark:border-brand-400 dark:text-brand-300"
                  : "border-transparent text-slate-500 hover:border-slate-300 hover:text-slate-700 dark:text-slate-400 dark:hover:text-slate-200"
              }`}
            >
              {t.label}
              {t.count !== undefined && <span className="ml-1 text-xs muted">{t.count}</span>}
            </button>
          ))}
        </div>
      </div>

      <div id="tab-panel" role="tabpanel" aria-labelledby={`tab-${tab}`}>
        {tab === "overview" && (
          <div className="grid items-start gap-5 xl:grid-cols-3">
            <div className="min-w-0 space-y-5 xl:col-span-2">
              <OpenLoops key={asksLink} loops={data.loops} seeAll={asksLink} />
              <Card
                title="Needs attention"
                action={<More onClick={() => go("conversations", "attention")}>{open.length} conversation{open.length === 1 ? "" : "s"}</More>}
              >
                {open.length ? (
                  <div className="-mx-3 divide-y divide-slate-100 dark:divide-slate-700/60">
                    {open.slice(0, 6).map((t) => (
                      <ThreadRow key={t.key} t={t} showProject={showTopic} />
                    ))}
                  </div>
                ) : (
                  <p className="text-sm muted">Nothing needs you or is waiting on anyone.</p>
                )}
                {open.length > 6 && (
                  <div className="mt-2">
                    <More onClick={() => go("conversations", "attention")}>+{open.length - 6} more</More>
                  </div>
                )}
              </Card>
            </div>
            <div className="min-w-0 space-y-5">
              <Card
                title="Coming up"
                count={upcoming.length}
                action={upcoming.length > 3 ? <More onClick={() => go("meetings")}>All meetings</More> : undefined}
              >
                {upcoming.length ? (
                  <ul className="divide-y divide-slate-100 dark:divide-slate-700/60">
                    {upcoming.slice(0, 3).map((e) => (
                      <MeetingRow key={e.id} e={e} />
                    ))}
                  </ul>
                ) : (
                  <p className="text-sm muted">No meetings in the next 14 days.</p>
                )}
              </Card>
              {data.tasks.length > 0 && (
                <Card title="Tasks" action={<Link className="text-xs hover:underline" to={`${asksLink}&view=tasks`}>All tasks ({data.tasks.length})</Link>} accent="border-l-violet-500 dark:border-l-violet-400">
                  <TaskList tasks={data.tasks.slice(0, 4)} showWhere={client || kind === "theme"} />
                  {data.tasks.length > 4 && (
                    <Link to={`${asksLink}&view=tasks`} className="text-xs font-medium text-brand-700 hover:underline dark:text-brand-300">
                      +{data.tasks.length - 4} more in Asked of me
                    </Link>
                  )}
                </Card>
              )}
              <FileList
                files={data.files.slice(0, 5)}
                title="Latest documents"
                filters={false}
                limit={5}
                empty="No documents yet."
                action={data.files.length > 5 ? <More onClick={() => go("documents")}>All {data.files.length}</More> : undefined}
              />
              {data.loops.decisions.length > 0 && (
                <Card
                  title="Recent decisions"
                  count={data.loops.decisions.length}
                  action={data.loops.decisions.length > 3 ? <More onClick={() => go("decisions")}>All</More> : undefined}
                >
                  <ul className="space-y-1.5 text-sm">
                    {data.loops.decisions.slice(0, 3).map((d, i) => (
                      <li key={i} className="line-clamp-2">
                        {d.text} <span className="text-xs muted">({decisionDate(d)})</span>
                      </li>
                    ))}
                  </ul>
                </Card>
              )}
            </div>
          </div>
        )}

        {tab === "conversations" && (
          <section className="card p-4" aria-label="Conversations">
            <div className="mb-2 flex flex-wrap items-center justify-between gap-2 px-3">
              {threads.length > 1 ? <SelectAll all={sel.all} some={sel.some} onChange={sel.setAll} /> : <span />}
              <div className="flex flex-wrap gap-1" role="group" aria-label="Filter conversations by status">
                {FILTERS.map((f) => (
                  <button
                    key={f.value}
                    onClick={() => setFilter(f.value)}
                    aria-pressed={filter === f.value}
                    className={`rounded-full px-2.5 py-1 text-xs font-medium ${
                      filter === f.value
                        ? "bg-brand-600 text-white dark:bg-brand-500"
                        : "bg-slate-100 text-slate-600 hover:bg-slate-200 dark:bg-slate-700 dark:text-slate-300 dark:hover:bg-slate-600"
                    }`}
                  >
                    {f.label}
                  </button>
                ))}
              </div>
            </div>
            {threads.length ? (
              <div className="divide-y divide-slate-100 dark:divide-slate-700/60">
                {threads.map((t) => (
                  <ThreadRow key={t.key} t={t} showProject={showTopic} selected={sel.has(t.key)} onSelect={(on) => sel.toggle(t.key, on)} />
                ))}
              </div>
            ) : (
              <EmptyState>No conversations match.</EmptyState>
            )}
            <p className="mt-2 px-3 text-xs muted">Last 30 days.</p>
            <BulkBar keys={sel.keys} onClear={sel.clear} />
          </section>
        )}

        {tab === "meetings" &&
          (upcoming.length ? (
            <div className="grid items-start gap-4 xl:grid-cols-2">
              {upcoming.map((e) => (
                <EventCard key={e.id} e={e} showContext={false} />
              ))}
            </div>
          ) : (
            <EmptyState>No meetings in the next 14 days.</EmptyState>
          ))}

        {tab === "documents" && (
          <FileList files={data.files} limit={50} empty="No documents in my folders, shared in conversations or found by search." />
        )}

        {tab === "people" &&
          (data.people.length ? (
            <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
              {data.people.map((p) => (
                <li key={p.email} className="card flex items-center justify-between gap-3 px-4 py-3 text-sm">
                  <span className="min-w-0">
                    <span className="block truncate font-medium">{p.name}</span>
                    <span className="block truncate text-xs muted">{p.email}</span>
                  </span>
                  <span className="shrink-0 text-xs muted" title={`${p.threads} conversations`}>
                    <SourceCounts counts={p.sources} />
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <EmptyState>No one yet.</EmptyState>
          ))}

        {tab === "decisions" &&
          (data.loops.decisions.length ? (
            <DecisionList decisions={data.loops.decisions} />
          ) : (
            <EmptyState>No decisions recorded in the last 30 days.</EmptyState>
          ))}
        {tab === "copilot" && (
          <div className="card p-2">
            <SessionRows sessions={data.copilot ?? []} onChanged={reload} />
          </div>
        )}
        {tab === "notes" && (client ? <TopicNotes clientId={Number(id)} /> : <TopicNotes projectId={Number(id)} />)}
        {tab === "ask" && (
          <Suspense fallback={<p className="text-sm muted">Loading…</p>}>
            {client ? <AskPage clientId={Number(id)} /> : <AskPage projectId={Number(id)} />}
          </Suspense>
        )}
      </div>
      <TopicRemovedItems />
    </div>
    </TopicRemovalProvider>
  );
}

function decisionDate(d: DecisionRef) {
  if (!d.decided_at) return d.ts ? `conversation active ${ago(d.ts)}` : "date unknown";
  return new Date(d.decided_at).toLocaleDateString(LOCALE, { day: "numeric", month: "short", year: "numeric" });
}

function DecisionList({ decisions }: { decisions: DecisionRef[] }) {
  const { open } = useDrawer();
  return (
    <ul className="card divide-y divide-slate-100 px-4 dark:divide-slate-700/60">
      {decisions.map((d, i) => (
        <li key={i} className="py-2.5 text-sm">
          <span className="reading block">{d.text}</span>
          <button type="button" className="mt-0.5 text-xs text-brand-700 hover:underline dark:text-brand-300" onClick={() => open(d.thread)}>
            {d.title} · {decisionDate(d)}
          </button>
        </li>
      ))}
    </ul>
  );
}
