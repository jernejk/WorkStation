import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { ProjectSummary, Source, TopicFind, TopicFindOutcome, TopicKind, TopicSuggestion, TopicsOverview } from "../api/types";
import EmptyState from "../components/EmptyState";
import LoadProblem from "../components/LoadProblem";
import { useAfterTopicChange } from "../components/Toast";
import SourceIcon, { SourceCounts } from "../components/SourceIcon";
import { useDrawer } from "../components/ThreadDrawer";
import { ago, dateTime } from "../lib/format";
import { CLIENT_STYLE, KIND_HINT, KIND_ICON, KIND_LABEL, KIND_STYLE, KINDS } from "../lib/topics";
import { useApi } from "../lib/useApi";

function KindBadge({ kind }: { kind: TopicKind | "client" | null }) {
  if (!kind) return null;
  if (kind === "client") return <span className={`rounded px-1.5 py-0.5 text-xs ${CLIENT_STYLE}`}>Client</span>;
  return (
    <span className={`rounded px-1.5 py-0.5 text-xs ${KIND_STYLE[kind]}`} title={KIND_HINT[kind]}>
      <span aria-hidden>{KIND_ICON[kind]} </span>
      {KIND_LABEL[kind]}
    </span>
  );
}

function Stats({ p }: { p: ProjectSummary }) {
  return (
    <div className="mt-3 flex flex-wrap gap-2 text-xs">
      {p.waiting_on_me > 0 && (
        <span className="rounded-full bg-amber-100 px-2 py-0.5 font-medium text-amber-800 dark:bg-amber-900/40 dark:text-amber-300">
          {p.waiting_on_me} need{p.waiting_on_me === 1 ? "s" : ""} you
        </span>
      )}
      {p.waiting_on_others > 0 && (
        <span className="rounded-full bg-brand-100 px-2 py-0.5 font-medium text-brand-800 dark:bg-brand-900/50 dark:text-brand-200">
          waiting on {p.waiting_on_others}
        </span>
      )}
      <span className="rounded-full bg-slate-100 px-2 py-0.5 text-slate-600 dark:bg-slate-700 dark:text-slate-300">
        {p.active_threads} active (14d)
      </span>
      {(p.tasks ?? 0) > 0 && (
        <span className="rounded-full bg-violet-100 px-2 py-0.5 font-medium text-violet-800 dark:bg-violet-900/40 dark:text-violet-200">
          {p.tasks} task{p.tasks === 1 ? "" : "s"}
        </span>
      )}
      {p.docs > 0 && (
        <span className="rounded-full bg-slate-100 px-2 py-0.5 text-slate-600 dark:bg-slate-700 dark:text-slate-300">
          {p.docs} {p.docs === 1 ? "doc" : "docs"}
        </span>
      )}
      <span className="muted">
        <SourceCounts counts={p.sources} />
      </span>
    </div>
  );
}

export function TopicCard({ p, to, showClient = false }: { p: ProjectSummary; to: string; showClient?: boolean }) {
  const quiet = !p.active_threads;
  return (
    <Link to={to} className={`card block p-5 transition-shadow hover:shadow-md ${quiet ? "opacity-60" : ""}`}>
      <TopicDetail p={p} showClient={showClient} />
    </Link>
  );
}

/** What a topic card shows; also the hover detail for pinned topics on Today. */
export function TopicDetail({ p, showClient = false }: { p: ProjectSummary; showClient?: boolean }) {
  return (
    <>
      <div className="flex items-start justify-between gap-3">
        <h3 className="font-semibold text-slate-900 dark:text-white">{p.name}</h3>
        <span className="shrink-0 text-xs muted">{ago(p.last_activity)}</span>
      </div>
      <div className="mt-1.5 flex flex-wrap gap-1.5">
        <KindBadge kind={p.kind} />
        {showClient && p.client && <span className={`rounded px-1.5 py-0.5 text-xs ${CLIENT_STYLE}`}>{p.client}</span>}
      </div>
      {p.description && <p className="mt-2 line-clamp-2 text-sm text-slate-600 dark:text-slate-300">{p.description}</p>}
      <Stats p={p} />
      {p.last_title && <p className="mt-3 truncate text-sm text-slate-600 dark:text-slate-300">Latest: {p.last_title}</p>}
      {p.next_meeting && (
        <p className="mt-1 truncate text-sm text-slate-600 dark:text-slate-300">
          Next: {p.next_meeting.subject} <span className="muted">· {dateTime(p.next_meeting.start)}</span>
        </p>
      )}
      {p.top_people.length > 0 && <p className="mt-2 truncate text-xs muted">With {p.top_people.join(", ")}</p>}
    </>
  );
}

const PLURAL: Record<TopicKind, string> = {
  engagement: "Engagements",
  opportunity: "Opportunities",
  theme: "Themes",
  event: "Events",
  internal: "Internal",
};

/** A client and its topics in one compact card. */
function ClientCard({ c, topics }: { c: ProjectSummary; topics: ProjectSummary[] }) {
  return (
    <section className="card flex flex-col p-5" aria-labelledby={`client-${c.id}`}>
      <div className="flex items-start justify-between gap-3">
        <h2 id={`client-${c.id}`} className="text-lg font-semibold text-slate-900 dark:text-white">
          <Link to={`/clients/${c.id}`} className="hover:text-brand-700 hover:underline dark:hover:text-brand-300">
            {c.name}
          </Link>
        </h2>
        <span className="shrink-0 text-xs muted">{ago(c.last_activity)}</span>
      </div>
      <Stats p={c} />
      {topics.length > 0 && (
        <ul className="mt-4 divide-y divide-slate-100 border-t border-slate-100 dark:divide-slate-700/60 dark:border-slate-700/60">
          {topics.map((p) => {
            const k = (p.kind ?? "engagement") as TopicKind;
            return (
              <li key={p.id}>
                <Link to={`/topics/${p.id}`} className="group flex items-center gap-2 py-2 text-sm">
                  <span className={`shrink-0 rounded px-1.5 py-0.5 text-xs ${KIND_STYLE[k]}`} title={KIND_HINT[k]}>
                    <span aria-hidden>{KIND_ICON[k]} </span>
                    {KIND_LABEL[k]}
                  </span>
                  <span className="min-w-0 flex-1 truncate font-medium group-hover:text-brand-700 group-hover:underline dark:group-hover:text-brand-300">
                    {p.name}
                  </span>
                  {p.waiting_on_me > 0 && (
                    <span className="shrink-0 rounded-full bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-800 dark:bg-amber-900/40 dark:text-amber-300">
                      {p.waiting_on_me}
                    </span>
                  )}
                  <span className="shrink-0 text-xs muted">{p.active_threads} active</span>
                </Link>
              </li>
            );
          })}
        </ul>
      )}
      {c.last_title && <p className="mt-3 truncate text-sm text-slate-600 dark:text-slate-300">Latest: {c.last_title}</p>}
      {c.next_meeting && (
        <p className="mt-1 truncate text-sm text-slate-600 dark:text-slate-300">
          Next: {c.next_meeting.subject} <span className="muted">· {dateTime(c.next_meeting.start)}</span>
        </p>
      )}
    </section>
  );
}

function Suggestion({ s, onDone }: { s: TopicSuggestion; onDone: () => void }) {
  const { open } = useDrawer();
  const [name, setName] = useState(s.name);
  const [kind, setKind] = useState<TopicKind>(s.kind);
  const [busy, setBusy] = useState<"" | "adding" | "removing">("");
  const [gone, setGone] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const client = s.client ?? s.suggestion.new_client?.name;

  const afterChange = useAfterTopicChange();

  async function act(what: "adding" | "removing", fn: () => Promise<unknown>) {
    setBusy(what);
    setErr(null);
    if (what === "removing") setGone(true); // nothing to wait for: hide it straight away
    try {
      await fn();
      onDone();
      if (what === "adding") afterChange(`Added ${name.trim() || s.name}.`, onDone);
    } catch (e) {
      setGone(false);
      setErr((e as Error).message);
    } finally {
      setBusy("");
    }
  }

  if (gone) return null;
  return (
    <li className="card space-y-2 p-4">
      <div className="flex flex-wrap items-center gap-2">
        <input className="input w-auto min-w-[16rem] flex-1 py-1 font-semibold" value={name} onChange={(e) => setName(e.target.value)} aria-label="Topic name" />
        <select className="input w-auto py-1" value={kind} onChange={(e) => setKind(e.target.value as TopicKind)} aria-label="Kind">
          {KINDS.map((k) => (
            <option key={k} value={k}>
              {KIND_LABEL[k]}
            </option>
          ))}
        </select>
        {client && (
          <span className={`rounded px-1.5 py-0.5 text-xs ${CLIENT_STYLE}`}>
            {client}
            {!s.client && " (new client)"}
          </span>
        )}
      </div>
      {s.description && <p className="reading text-sm text-slate-700 dark:text-slate-300">{s.description}</p>}
      {s.suggestion.reason && <p className="reading text-xs muted">Why: {s.suggestion.reason}</p>}
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
        {s.keywords.length > 0 && <span className="muted">Matches: {s.keywords.join(", ")}</span>}
      </div>
      {(s.suggestion.examples ?? []).length > 0 && (
        <div className="space-y-0.5 text-xs">
          <div className="muted">Conversations that suggested it:</div>
          <ul className="space-y-0.5">
            {(s.suggestion.example_threads ?? (s.suggestion.examples ?? []).map((key) => ({ key, title: null, source: null }))).map((t, i) => (
              <li key={t.key} className="flex min-w-0 items-center gap-1.5">
                {t.source && <SourceIcon source={t.source as Source} className="h-3.5 w-3.5" />}
                <button type="button" className="truncate text-left text-brand-700 hover:underline dark:text-brand-300" title={t.title ?? undefined} onClick={() => open(t.key)}>
                  {t.title || `Conversation ${i + 1}`}
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
      <div className="flex gap-2 pt-1">
        <button
          className="btn-primary px-3 py-1.5"
          disabled={!!busy || !name.trim()}
          onClick={() => act("adding", () => api.post(`/api/config/projects/${s.id}/accept`, { name, kind }))}
        >
          {busy === "adding" ? "Adding… (matching conversations)" : "Add topic"}
        </button>
        <button
          className="btn-secondary px-3 py-1.5"
          disabled={!!busy}
          onClick={() => act("removing", () => api.del(`/api/config/projects/${s.id}`))}
          title="WorkStation won't suggest this name again"
        >
          Not a topic
        </button>
      </div>
      {err && <p className="text-sm text-red-600">{err}</p>}
    </li>
  );
}

/** WorkStation's suggestions as one slim bar, folded by default so the topics stay at the top; open it to go through them one at a time.
 * Open from the start when there are no topics yet (they're all there is), and when Find topics now asks for it (`openSignal`). */
function Suggestions({ items, max, onDone, startOpen, openSignal }: { items: TopicSuggestion[]; max: number; onDone: () => void; startOpen: boolean; openSignal: number }) {
  const [open, setOpen0] = useState(() => startOpen || localStorage.getItem("saw_topics_suggestions_open") === "1");
  const setOpen = (v: boolean) => (localStorage.setItem("saw_topics_suggestions_open", v ? "1" : "0"), setOpen0(v));
  useEffect(() => {
    if (openSignal) setOpen0(true);
  }, [openSignal]);
  const full = items.length >= max;
  const [all, setAll] = useState(false);
  const [i, setI] = useState(0);
  const at = Math.min(i, items.length - 1);
  const names = items.map((s) => s.name);
  return (
    <section aria-labelledby="sug-h" className="card border-l-4 border-l-brand-500 p-4">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <h2 id="sug-h" className="text-sm font-semibold text-slate-700 dark:text-slate-200">
          <button type="button" className="inline-flex items-center gap-2 hover:text-brand-700 dark:hover:text-brand-300" onClick={() => setOpen(!open)} aria-expanded={open} aria-controls="sug-body">
            <svg aria-hidden viewBox="0 0 20 20" className={`h-4 w-4 shrink-0 text-slate-400 transition-transform ${open ? "rotate-90" : ""}`} fill="currentColor">
              <path d="M7.2 4.7a1 1 0 0 1 1.4 0l4.6 4.6a1 1 0 0 1 0 1.4l-4.6 4.6a1 1 0 1 1-1.4-1.4L11.1 10 7.2 6.1a1 1 0 0 1 0-1.4z" />
            </svg>
            ✨ WorkStation suggests {items.length} new topic{items.length === 1 ? "" : "s"}
          </button>
        </h2>
        {!open && (
          <span className="min-w-0 flex-1 truncate text-sm muted" title={names.join(", ")}>
            {full
              ? "No more until you've been through these"
              : `${names.slice(0, 4).join(", ")}${names.length > 4 ? ` and ${names.length - 4} more` : ""}`}
          </span>
        )}
        {open && items.length > 1 && (
          <div className="ml-auto flex items-center gap-2 text-xs">
            {!all && (
              <>
                <button type="button" className="btn-secondary px-2 py-0.5" disabled={at === 0} onClick={() => setI(at - 1)} aria-label="Previous suggestion">
                  ←
                </button>
                <span className="tabular-nums muted">
                  {at + 1} of {items.length}
                </span>
                <button type="button" className="btn-secondary px-2 py-0.5" disabled={at >= items.length - 1} onClick={() => setI(at + 1)} aria-label="Next suggestion">
                  →
                </button>
              </>
            )}
            <button type="button" className="text-brand-700 hover:underline dark:text-brand-300" onClick={() => setAll(!all)}>
              {all ? "One at a time" : `Show all ${items.length}`}
            </button>
          </div>
        )}
      </div>
      {open && (
        <div id="sug-body" className="mt-3 space-y-2">
          <p className="text-sm muted">
            Things that keep coming up but aren't a topic yet. Fix the name or kind, then add it, or say no.
            {full && " WorkStation won't suggest more until you've been through these."}
          </p>
          <ul className={all ? "grid gap-3 xl:grid-cols-2" : ""}>
            {(all ? items : items.slice(at, at + 1)).map((s) => (
              <Suggestion key={s.id} s={s} onDone={onDone} />
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

/** What a Find topics now run found, in a sentence. */
function foundText(o: TopicFindOutcome): string {
  switch (o.result) {
    case "suggested":
      return `Found ${o.suggested} new topic${o.suggested === 1 ? "" : "s"} to look at.`;
    case "nothing_new":
      return `Nothing new to suggest from the last ${o.days ?? 60} days. What keeps coming up is already a topic, or one you said no to.`;
    case "waiting":
      return `${o.waiting} suggestions are already waiting. Go through them first: WorkStation won't suggest more until you do.`;
    case "too_few":
      return `Not enough to go on yet: your AI model has read ${o.conversations} of the ${o.needed} conversations without a topic it needs. Try again after the next collection.`;
    case "no_model":
      return "Suggesting topics needs an AI model. Set one up in Settings.";
    default:
      return `The AI model didn't answer: ${o.error ?? "no reason given"}. Try again in a few minutes.`;
  }
}

/** Find topics now (#190): run topic suggestions straight away instead of waiting for the daily run. */
function FindTopics({ onFound, onSay }: { onFound: (o: TopicFindOutcome) => void; onSay: (said: Said | null) => void }) {
  const [job, setJob] = useState<TopicFind | null>(null);
  const mine = useRef(false); // started from this page, so say what it found
  const found = useRef(onFound);
  found.current = onFound;
  const say = useRef(onSay);
  say.current = onSay;

  useEffect(() => {
    api.get<TopicFind>("/api/topics/find").then((j) => {
      if (j.status === "running") {
        mine.current = true;
        setJob(j);
      }
    }, () => undefined);
  }, []);

  useEffect(() => {
    if (job?.status !== "running") return;
    const t = window.setInterval(async () => {
      try {
        const j = await api.get<TopicFind>("/api/topics/find");
        if (j.status === "running") return;
        setJob(j);
        if (mine.current && j.outcome) {
          mine.current = false;
          say.current({ text: foundText(j.outcome), bad: j.outcome.result === "failed" });
          found.current(j.outcome);
        }
      } catch {
        /* try again next tick */
      }
    }, 1500);
    return () => window.clearInterval(t);
  }, [job?.status]);

  async function start() {
    onSay(null);
    try {
      const j = await api.post<TopicFind>("/api/topics/find");
      mine.current = true;
      setJob(j);
    } catch (e) {
      onSay({ text: (e as Error).message, bad: false });
    }
  }

  const running = job?.status === "running";
  return (
    <button type="button" className="btn-secondary" onClick={start} disabled={running} title="Look through recent conversations for topics now, instead of waiting for the daily look">
      {running ? "Finding topics…" : "✨ Find topics now"}
    </button>
  );
}

type Said = { text: string; bad: boolean };

export default function TopicsPage() {
  const { data, error, loadedAt, reload } = useApi<TopicsOverview>("/api/projects", 60000);
  const [kind, setKind] = useState<TopicKind | "">("");
  const [openSuggestions, setOpenSuggestions] = useState(0);
  const [said, setSaid] = useState<Said | null>(null);

  function found(o: TopicFindOutcome) {
    reload();
    if (o.result === "suggested" || o.result === "waiting") setOpenSuggestions((n) => n + 1);
  }

  const groups = useMemo(() => {
    if (!data) return null;
    const shown = data.projects.filter((p) => !kind || p.kind === kind);
    const byClient = data.clients
      .map((c) => ({ c, topics: shown.filter((p) => p.client_id === c.id && p.kind !== "theme") }))
      .filter((g) => (kind ? g.topics.length > 0 : g.topics.length > 0 || g.c.active_threads > 0));
    byClient.sort((a, b) => (b.c.last_activity ?? "").localeCompare(a.c.last_activity ?? ""));
    const clientIds = new Set(data.clients.map((c) => c.id));
    return {
      byClient,
      themes: shown.filter((p) => p.kind === "theme"),
      other: shown.filter((p) => p.kind !== "theme" && !(p.client_id && clientIds.has(p.client_id))),
      quietClients: kind ? [] : data.clients.filter((c) => !byClient.some((g) => g.c.id === c.id)),
    };
  }, [data, kind]);

  if (!data || !groups) return error ? <LoadProblem error={error} reload={reload} /> : <div className="muted">Loading…</div>;

  return (
    <div className="space-y-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold">Topics</h1>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
            Clients are who the work is for; topics are what it's about. Manage them in{" "}
            <Link to="/settings#topics" className="text-brand-700 underline dark:text-brand-300">
              Settings
            </Link>
            .
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <div role="group" aria-label="Filter by kind" className="flex flex-wrap gap-1">
            {(["", ...KINDS] as (TopicKind | "")[]).map((k) => (
              <button
                key={k || "all"}
                onClick={() => setKind(k)}
                aria-pressed={kind === k}
                title={k ? KIND_HINT[k] : undefined}
                className={`rounded-full px-3 py-1 text-xs font-medium ${
                  kind === k
                    ? "bg-brand-600 text-white dark:bg-brand-500"
                    : "bg-slate-100 text-slate-600 hover:bg-slate-200 dark:bg-slate-700 dark:text-slate-300 dark:hover:bg-slate-600"
                }`}
              >
                {k ? PLURAL[k] : "All"}
              </button>
            ))}
          </div>
          <FindTopics onFound={found} onSay={setSaid} />
          <Link to="/settings?add=topic#topics" className="btn-primary">
            Add a topic
          </Link>
        </div>
      </div>

      {said && (
        <p role="status" className={`-mt-4 text-sm ${said.bad ? "text-red-600" : "muted"}`}>
          {said.text}
        </p>
      )}
      <LoadProblem error={error} loadedAt={loadedAt} reload={reload} />

      {data.suggestions.length > 0 && (
        <Suggestions
          items={data.suggestions}
          max={data.max_pending}
          onDone={reload}
          startOpen={data.projects.length === 0}
          openSignal={openSuggestions}
        />
      )}

      {groups.byClient.length > 0 && (
        <section aria-labelledby="clients-h" className="space-y-3">
          <h2 id="clients-h" className="text-lg font-semibold">
            Clients
          </h2>
          <div className="grid items-start gap-4 md:grid-cols-2 2xl:grid-cols-3">
            {groups.byClient.map(({ c, topics }) => (
              <ClientCard key={c.id} c={c} topics={topics} />
            ))}
          </div>
        </section>
      )}

      {groups.themes.length > 0 && (
        <section aria-labelledby="themes-h" className="space-y-3">
          <div>
            <h2 id="themes-h" className="text-lg font-semibold">
              Themes
            </h2>
            <p className="text-sm muted">Subjects that cut across clients. Conversations are tagged with them as well as their topic.</p>
          </div>
          <div className="grid gap-4 md:grid-cols-2 2xl:grid-cols-3">
            {groups.themes.map((p) => (
              <TopicCard key={p.id} p={p} to={`/topics/${p.id}`} />
            ))}
          </div>
        </section>
      )}

      {groups.other.length > 0 && (
        <section aria-labelledby="other-h" className="space-y-3">
          <h2 id="other-h" className="text-lg font-semibold">
            {kind ? `${PLURAL[kind]} without a client` : "Other topics"}
          </h2>
          <div className="grid gap-4 md:grid-cols-2 2xl:grid-cols-3">
            {groups.other.map((p) => (
              <TopicCard key={p.id} p={p} to={`/topics/${p.id}`} />
            ))}
          </div>
        </section>
      )}

      {!kind && (
        <section aria-labelledby="un-h" className="space-y-3">
          <h2 id="un-h" className="text-lg font-semibold">
            Not filed
          </h2>
          <div className="grid gap-4 md:grid-cols-2 2xl:grid-cols-3">
            <TopicCard p={{ ...data.unassigned, name: "No client or topic", kind: null }} to="/topics/0" />
          </div>
          {groups.quietClients.length > 0 && (
            <p className="text-sm muted">
              Quiet clients:{" "}
              {groups.quietClients.map((c, i) => (
                <span key={c.id}>
                  {i > 0 && ", "}
                  <Link to={`/clients/${c.id}`} className="underline">
                    {c.name}
                  </Link>
                </span>
              ))}
            </p>
          )}
        </section>
      )}

      {!data.projects.length && !data.clients.length && (
        <EmptyState>
          {data.suggestions.length
            ? "No topics yet. Start with WorkStation's suggestions at the top, or add your own."
            : "No clients or topics yet. Choose Find topics now, or add them in Settings."}
        </EmptyState>
      )}
    </div>
  );
}
