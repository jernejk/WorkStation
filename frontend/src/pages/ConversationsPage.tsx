import { useEffect, useState, type ReactNode } from "react";
import { api, threadPath } from "../api/client";
import type { Status, Thread } from "../api/types";
import StatusPill from "../components/StatusPill";
import TopicPills from "../components/TopicPills";
import { ago, ASIDE_LABEL, CLOSE_HINT, SOURCE_APP } from "../lib/format";
import { DensityToggle } from "../lib/ui";
import BulkBar, { useSelection } from "../components/BulkBar";
import EmptyState from "../components/EmptyState";
import LoadProblem from "../components/LoadProblem";
import SelectAll from "../components/SelectAll";
import { useDrawer } from "../components/ThreadDrawer";
import { TeamsReply } from "../components/TeamsReply";
import ThreadRow from "../components/ThreadRow";
import { TopicOptions, useTopics } from "../lib/topics";
import { useApi } from "../lib/useApi";
import { LOCALE, weekStart } from "../lib/locale";
import NotConnected from "../components/NotConnected";

const DAY = 86400000;
/** Most conversations the list asks for; 90 days is usually well under this. */
const LIMIT = 2000;


/**
 * This week (open), last week and earlier (both folded), each split into days or, for earlier, weeks.
 * The list arrives newest first, so each group fills in order.
 */
function byWeek(threads: Thread[]) {
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const thisWeek = weekStart().getTime();
  const lastWeek = thisWeek - 7 * DAY;
  const weekday = (t: number) => new Date(t).toLocaleDateString(LOCALE, { weekday: "long" });
  const boxes = [
    { label: "This week", open: true, count: 0, groups: [] as { label: string; rows: Thread[] }[] },
    { label: "Last week", open: false, count: 0, groups: [] as { label: string; rows: Thread[] }[] },
    { label: "Earlier", open: false, count: 0, groups: [] as { label: string; rows: Thread[] }[] },
  ];
  for (const th of threads) {
    const t = th.last_ts ? new Date(th.last_ts).getTime() : 0;
    let box, label;
    if (t >= thisWeek) {
      box = boxes[0];
      label = t >= today.getTime() ? "Today" : t >= today.getTime() - DAY ? "Yesterday" : weekday(t);
    } else if (t >= lastWeek) {
      box = boxes[1];
      label = weekday(t);
    } else {
      box = boxes[2];
      label = `Week of ${new Date(weekStart(new Date(t))).toLocaleDateString(LOCALE, { day: "numeric", month: "short" })}`;
    }
    if (box.groups[box.groups.length - 1]?.label !== label) box.groups.push({ label, rows: [] });
    box.groups[box.groups.length - 1].rows.push(th);
    box.count++;
  }
  return boxes.filter((b, i) => i === 0 || b.count);
}

function WeekBox({ label, count, defaultOpen, children }: { label: string; count: number; defaultOpen: boolean; children: ReactNode }) {
  const [open, setOpen] = useState(defaultOpen);
  const id = `conv-${label.toLowerCase().replace(/\s+/g, "-")}`;
  return (
    <section className="card p-2" aria-labelledby={`${id}-h`}>
      <h2 id={`${id}-h`} className="px-3 py-1.5 text-sm font-semibold text-slate-700 dark:text-slate-200">
        <button
          type="button"
          className="inline-flex items-center gap-2 hover:text-brand-700 dark:hover:text-brand-300"
          onClick={() => setOpen(!open)}
          aria-expanded={open}
          aria-controls={`${id}-body`}
        >
          <svg aria-hidden viewBox="0 0 20 20" className={`h-4 w-4 shrink-0 text-slate-400 transition-transform ${open ? "rotate-90" : ""}`} fill="currentColor">
            <path d="M7.2 4.7a1 1 0 0 1 1.4 0l4.6 4.6a1 1 0 0 1 0 1.4l-4.6 4.6a1 1 0 1 1-1.4-1.4L11.1 10 7.2 6.1a1 1 0 0 1 0-1.4z" />
          </svg>
          {label} <span className="font-normal muted">({count})</span>
        </button>
      </h2>
      {open && <div id={`${id}-body`}>{children}</div>}
    </section>
  );
}

export default function ConversationsPage() {
  const { version } = useDrawer();
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [source, setSource] = useState("");
  const [project, setProject] = useState("");
  const [client, setClient] = useState("");
  const [days, setDays] = useState("30");
  const [automated, setAutomated] = useState(false);
  const [showDismissed, setShowDismissed] = useState(false);
  const params = new URLSearchParams({ days, limit: String(LIMIT) });
  if (q) params.set("q", q);
  if (status) params.set("status", status);
  if (source) params.set("source", source);
  if (project) params.set("project_id", project);
  if (client) params.set("client_id", client);
  if (automated) params.set("include_automated", "true");
  if (showDismissed) params.set("include_dismissed", "true");
  const { data, error, loadedAt, reload } = useApi<Thread[]>(`/api/threads?${params}`);
  const { topics, clients } = useTopics();
  const sel = useSelection((data ?? []).map((t) => t.key));
  useEffect(() => {
    if (version) reload();
  }, [version, reload]);

  const [pane, setPane0] = useState(() => localStorage.getItem("saw_conv_pane") !== "0");
  const setPane = (v: boolean) => (localStorage.setItem("saw_conv_pane", v ? "1" : "0"), setPane0(v));
  const [activeKey, setActiveKey] = useState<string | null>(null);
  const active = data?.find((t) => t.key === activeKey) ?? (pane ? data?.[0] : undefined);
  const weeks = byWeek(data ?? []);
  const chip = (on: boolean) =>
    `rounded-full px-2.5 py-1 text-xs font-medium ${on ? "bg-brand-600 text-white dark:bg-brand-500" : "bg-slate-100 text-slate-700 hover:bg-slate-200 dark:bg-slate-700 dark:text-slate-200 dark:hover:bg-slate-600"}`;
  const sel_ = "input h-8 w-auto py-0 text-xs";

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold">Conversations</h1>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
            Email, Teams, Viva Engage and meeting recaps{data ? ` · ${data.length} shown` : ""}
            {data && data.length >= LIMIT ? ` (the latest ${LIMIT}; use Search for older ones)` : ""}
          </p>
          <NotConnected what="Teams chats and channels, meeting recaps and Viva Engage" />
        </div>
        <div className="flex items-center gap-2">
          <span className="inline-flex overflow-hidden rounded-lg border border-slate-200 text-xs dark:border-slate-600" role="group" aria-label="Layout">
            {([["List", false], ["Reading pane", true]] as const).map(([l, v]) => (
              <button key={l} type="button" aria-pressed={pane === v} onClick={() => setPane(v)} className={`px-2.5 py-1 ${pane === v ? "bg-brand-600 text-white dark:bg-brand-500" : "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-700"}`}>
                {l}
              </button>
            ))}
          </span>
          <DensityToggle />
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <input className="input h-8 w-64 py-0 text-sm" value={q} onChange={(e) => setQ(e.target.value)} placeholder="⌕ Title, summary or person" aria-label="Search conversations" />
        {([["", "All"], ["waiting_on_me", "Needs you"], ["waiting_on_others", "Waiting"], ["fyi", "FYI"], ["done", "Done"]] as const).map(([v, l]) => (
          <button key={v} type="button" className={chip(status === v)} aria-pressed={status === v} onClick={() => setStatus(v)}>
            {l}
          </button>
        ))}
        <select className={sel_} value={source} onChange={(e) => setSource(e.target.value)} aria-label="Channel">
          <option value="">Any channel</option>
          <option value="mail">Email</option>
          <option value="chat">Teams</option>
          <option value="engage">Viva Engage</option>
          <option value="recap">Meeting recaps</option>
        </select>
        <select className={sel_} value={client} onChange={(e) => setClient(e.target.value)} aria-label="Client">
          <option value="">Any client</option>
          {clients.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </select>
        <select className={sel_} value={project} onChange={(e) => setProject(e.target.value)} aria-label="Topic">
          <option value="">Any topic</option>
          <option value="0">No topic</option>
          <TopicOptions topics={topics} clients={clients} />
        </select>
        <select className={sel_} value={days} onChange={(e) => setDays(e.target.value)} aria-label="Period">
          <option value="1">Last day</option>
          <option value="7">Last 7 days</option>
          <option value="14">Last 14 days</option>
          <option value="30">Last 30 days</option>
          <option value="90">Last 90 days</option>
        </select>
        <details className="relative text-xs">
          <summary className="cursor-pointer select-none rounded-full bg-slate-100 px-2.5 py-1 text-slate-700 dark:bg-slate-700 dark:text-slate-200">More ▾</summary>
          <div className="absolute z-20 mt-1 w-72 space-y-2 rounded-lg border border-slate-200 bg-white p-3 shadow-lg dark:border-slate-600 dark:bg-slate-800">
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={automated} onChange={(e) => setAutomated(e.target.checked)} />
              Include automated mail
            </label>
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={showDismissed} onChange={(e) => setShowDismissed(e.target.checked)} />
              Show dismissed
            </label>
          </div>
        </details>
      </div>
      <div className={pane ? "grid items-start gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]" : ""}>
        <div className="min-w-0 space-y-3" aria-label="Conversations">
          <LoadProblem error={error} loadedAt={loadedAt} reload={reload} />
          {data?.length ? (
            <>
              <div className="flex justify-end px-2">
                <SelectAll all={sel.all} some={sel.some} onChange={sel.setAll} />
              </div>
              {weeks.map((w) => (
                <WeekBox key={w.label} label={w.label} count={w.count} defaultOpen={w.open}>
                  {w.groups.map((g) => (
                    <div key={g.label}>
                      <div className="px-3 pb-1 pt-3 text-[11px] font-semibold uppercase tracking-wider text-slate-400">{g.label}</div>
                      <div className="divide-y divide-slate-100 dark:divide-slate-700/40">
                        {g.rows.map((t) => (
                          <ThreadRow
                            key={t.key}
                            t={t}
                            selected={sel.has(t.key)}
                            onSelect={(on) => sel.toggle(t.key, on)}
                            compact={pane}
                            active={pane && active?.key === t.key}
                            onActivate={pane ? (x) => setActiveKey(x.key) : undefined}
                          />
                        ))}
                      </div>
                    </div>
                  ))}
                  {!w.count && <EmptyState>Nothing this week yet.</EmptyState>}
                </WeekBox>
              ))}
            </>
          ) : (
            (data || !error) && (
              <div className="card p-3">
                <EmptyState>{data ? "No conversations match." : "Loading…"}</EmptyState>
              </div>
            )
          )}
        </div>
        {pane && active && <ReadingPane t={active} />}
      </div>
      <BulkBar keys={sel.keys} onClear={sel.clear} />
    </div>
  );
}

function ReadingPane({ t }: { t: Thread }) {
  const { open, refresh } = useDrawer();
  const [busy, setBusy] = useState(false);
  const [replying, setReplying] = useState(false);
  const set = async (status: Status) => {
    setBusy(true);
    try {
      await api.patch(threadPath(t.key), { status });
      refresh();
    } finally {
      setBusy(false);
    }
  };
  const list = (title: string, items: { text: string; from?: string | null; who?: string | null; due?: string | null; state?: string }[]) =>
    items.length > 0 && (
      <div>
        <div className="eyebrow">{title}</div>
        <ul className="mt-1 space-y-1">
          {items.map((a, i) => (
            <li key={i} className={`flex gap-2 ${a.state ? "text-slate-400 dark:text-slate-500" : ""}`}>
              <span aria-hidden className="text-slate-400">{a.state ? "☑" : "☐"}</span>
              <span>
                {a.text}
                {(a.from || a.who) && <span className="muted"> · {a.from || a.who}</span>}
                {a.due && !a.state && <span className="muted"> · due {a.due}</span>}
                {a.state && <span className="muted"> · {ASIDE_LABEL[a.state] ?? a.state}</span>}
              </span>
            </li>
          ))}
        </ul>
      </div>
    );
  return (
    <aside className="card sticky top-0 max-h-[calc(100vh-3rem)] space-y-3 overflow-y-auto p-4 text-sm" aria-label="Reading pane">
      <div className="flex items-start justify-between gap-3">
        <h2 className="text-base font-semibold text-slate-900 dark:text-white">{t.title || "(no subject)"}</h2>
        {t.web_url && (
          <a href={t.web_url} target="_blank" rel="noreferrer" className="btn-secondary shrink-0 px-2.5 py-0.5 text-xs">
            Open in {SOURCE_APP[t.source] ?? "Outlook"} ↗
          </a>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-1.5 text-xs">
        <StatusPill status={t.status} />
        <TopicPills t={t} />
        <span className="muted">
          {t.last_from_me ? "You" : t.last_sender || "Someone"} · {ago(t.last_ts)} · {t.item_count} message{t.item_count === 1 ? "" : "s"}
        </span>
      </div>
      {t.summary && <p className="reading text-slate-700 dark:text-slate-300">{t.summary}</p>}
      {list("Asked of me", t.asks ?? [])}
      {list("I said I'd", t.my_commitments ?? [])}
      {list("They said they'd", t.their_commitments ?? [])}
      {t.decisions?.length > 0 && (
        <div>
          <div className="eyebrow">Decided</div>
          <ul className="mt-1 list-disc space-y-1 pl-5">
            {t.decisions.map((d, i) => (
              <li key={i}>{d}</li>
            ))}
          </ul>
        </div>
      )}
      <div className="flex flex-wrap gap-1.5 border-t border-slate-100 pt-3 dark:border-slate-700">
        {(["done", "acknowledged", "dismissed"] as Status[]).filter((s) => s !== t.status).map((s) => (
          <button key={s} type="button" disabled={busy} title={CLOSE_HINT[s as keyof typeof CLOSE_HINT]} className={s === "done" ? "btn-primary px-3 py-1 text-xs" : "btn-secondary px-3 py-1 text-xs"} onClick={() => set(s)}>
            {s === "done" ? "✓ Done" : s === "acknowledged" ? "◎ Acknowledge" : "✕ Dismiss"}
          </button>
        ))}
        <button type="button" className="btn-secondary px-3 py-1 text-xs" onClick={() => open(t.key)}>
          Show thread
        </button>
        {t.source === "chat" ? (
          <button type="button" className="btn-secondary px-3 py-1 text-xs" onClick={() => setReplying(true)} title="Have WorkStation's AI write your next message in this chat, for you to check">
            ↩ Reply in Teams
          </button>
        ) : (
          <button type="button" className="btn-secondary px-3 py-1 text-xs" onClick={() => open(t.key, { draft: true })} title="Have WorkStation's AI write an email for you to check">
            ✉ {t.source === "mail" ? "Draft a reply" : "Write an email"}
          </button>
        )}
      </div>
      {replying && <TeamsReply thread={t.key} title={t.title || "Chat"} webUrl={t.web_url} onClose={() => setReplying(false)} />}
    </aside>
  );
}
