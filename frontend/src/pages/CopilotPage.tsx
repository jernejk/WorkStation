import { useMemo, useState } from "react";
import { api } from "../api/client";
import type { CopilotSession, CopilotSessionList } from "../api/types";
import { CoworkMark } from "../components/Credits";
import EmptyState from "../components/EmptyState";
import LoadProblem from "../components/LoadProblem";
import TopicChip from "../components/TopicChip";
import { topicPatch } from "../api/client";
import { ago } from "../lib/format";
import { useApi } from "../lib/useApi";
import { LOCALE, weekStart } from "../lib/locale";

/** The Microsoft Copilot logo, for Chat sessions. */
export function ChatMark({ className = "h-4 w-4" }: { className?: string }) {
  return <img src="/copilot-chat.png" alt="" aria-hidden className={`shrink-0 object-contain ${className}`} />;
}

/** One session per line: what it was, its client/topic (click to correct), when, and a link back to it. */
export function SessionRows({ sessions, onChanged }: { sessions: CopilotSession[]; onChanged?: () => void }) {
  return (
    <ul className="divide-y divide-slate-100 dark:divide-slate-700/40">
      {sessions.map((x) => (
        <li key={x.id} className="flex items-start gap-3 px-3 py-2.5 text-sm">
          <span className="mt-0.5" title={x.kind === "cowork" ? "Cowork task" : "Copilot Chat"}>
            {x.kind === "cowork" ? <CoworkMark className="h-4 w-4" /> : <ChatMark />}
          </span>
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-baseline gap-x-2">
              {x.url ? (
                <a href={x.url} target="_blank" rel="noreferrer" className="font-medium text-slate-900 hover:text-brand-700 hover:underline dark:text-white dark:hover:text-brand-300">
                  {x.title || "(untitled)"}
                </a>
              ) : (
                <span className="font-medium">{x.title || "(untitled)"}</span>
              )}
              {x.agent && <span className="text-xs muted">{x.kind === "cowork" ? `Project: ${x.agent}` : x.agent}</span>}
              {x.state && x.kind === "cowork" && <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] text-slate-600 dark:bg-slate-700 dark:text-slate-300">{x.state}</span>}
            </div>
            {x.summary && <p className="mt-0.5 line-clamp-2 text-xs text-slate-600 dark:text-slate-300">{x.summary}</p>}
          </div>
          <TopicChip
            project={x.project}
            client={x.client}
            projectId={x.project_id}
            clientId={x.client_id}
            themes={x.themes ?? []}
            label={x.title ?? "this session"}
            onPick={async (p) => {
              await api.patch(`/api/copilot-sessions/${encodeURIComponent(x.id)}`, topicPatch(p));
              onChanged?.();
            }}
          />
          <span className="w-12 shrink-0 text-right text-xs tabular-nums text-slate-400" title={x.updated_at ?? ""}>
            {ago(x.updated_at)}
          </span>
        </li>
      ))}
    </ul>
  );
}

const DAY = 86400000;

export default function CopilotPage() {
  const [kind, setKind] = useState<"" | "chat" | "cowork">("");
  const [q, setQ] = useState("");
  const [days, setDays] = useState("90");
  const params = new URLSearchParams({ days });
  if (kind) params.set("kind", kind);
  if (q.trim()) params.set("q", q.trim());
  const { data, error, loadedAt, reload } = useApi<CopilotSessionList>(`/api/copilot-sessions?${params}`);
  const sessions = data?.sessions ?? [];

  const stats = useMemo(() => {
    const thisWeek = weekStart(new Date()).getTime();
    const recent = sessions.filter((x) => x.updated_at && new Date(x.updated_at).getTime() >= thisWeek);
    const topics = new Map<string, number>();
    for (const x of sessions) {
      const k = x.project || x.client;
      if (k) topics.set(k, (topics.get(k) ?? 0) + 1);
    }
    return {
      week: recent.length,
      chat: sessions.filter((x) => x.kind === "chat").length,
      cowork: sessions.filter((x) => x.kind === "cowork").length,
      filed: sessions.filter((x) => x.project || x.client).length,
      top: [...topics.entries()].sort((a, b) => b[1] - a[1]).slice(0, 5),
    };
  }, [sessions]);

  const groups = useMemo(() => {
    const out: { label: string; rows: CopilotSession[] }[] = [];
    const thisWeek = weekStart(new Date()).getTime();
    for (const x of sessions) {
      const t = x.updated_at ? new Date(x.updated_at).getTime() : 0;
      const label =
        t >= thisWeek ? "This week" : t >= thisWeek - 7 * DAY ? "Last week" : `Week of ${weekStart(new Date(t)).toLocaleDateString(LOCALE, { day: "numeric", month: "short" })}`;
      if (out[out.length - 1]?.label !== label) out.push({ label, rows: [] });
      out[out.length - 1].rows.push(x);
    }
    return out;
  }, [sessions]);

  const chip = (on: boolean) =>
    `rounded-full px-2.5 py-1 text-xs font-medium ${on ? "bg-brand-600 text-white dark:bg-brand-500" : "bg-slate-100 text-slate-700 hover:bg-slate-200 dark:bg-slate-700 dark:text-slate-200 dark:hover:bg-slate-600"}`;

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-bold">Copilot</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Your Microsoft 365 Copilot Chat conversations and Cowork tasks, matched to clients and topics. Titles and summaries only; never your prompts or the
          answers.
        </p>
      </div>

      {data && data.total === 0 ? (
        <div className="card space-y-2 p-5 text-sm">
          <p className="font-semibold">Nothing yet.</p>
          <p>
            WorkStation picks up your Copilot sessions through its Edge extension (version 1.5.0 or later), while a Copilot or Cowork page is open in your work Edge
            profile. Update the extension from <strong>Token burn → Copilot Cowork credits</strong>, then open{" "}
            <a href="https://copilot.cloud.microsoft/chat" target="_blank" rel="noreferrer" className="text-brand-700 hover:underline dark:text-brand-300">
              Copilot Chat ↗
            </a>{" "}
            and{" "}
            <a href="https://copilot.cloud.microsoft/cowork" target="_blank" rel="noreferrer" className="text-brand-700 hover:underline dark:text-brand-300">
              Cowork ↗
            </a>
            .
          </p>
        </div>
      ) : (
        <>
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <div className="card p-4">
              <div className="eyebrow">This week</div>
              <div className="mt-1 text-2xl font-bold">{data ? stats.week : "—"}</div>
              <div className="text-xs muted">sessions with activity</div>
            </div>
            <div className="card p-4">
              <div className="eyebrow">Chat · Cowork</div>
              <div className="mt-1 text-2xl font-bold">{data ? `${stats.chat} · ${stats.cowork}` : "—"}</div>
              <div className="text-xs muted">in the last {days} days</div>
            </div>
            <div className="card p-4">
              <div className="eyebrow">Matched to work</div>
              <div className="mt-1 text-2xl font-bold">{data ? `${sessions.length ? Math.round((100 * stats.filed) / sessions.length) : 0}%` : "—"}</div>
              <div className="text-xs muted">have a client or topic</div>
            </div>
            <div className="card p-4">
              <div className="eyebrow">Most used for</div>
              <div className="mt-1 space-y-0.5 text-xs">
                {!data ? "—" : stats.top.length ? stats.top.map(([n, c]) => <div key={n} className="truncate">{n} <span className="muted">({c})</span></div>) : <span className="muted">No topics yet</span>}
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <input className="input h-8 w-64 py-0 text-sm" value={q} onChange={(e) => setQ(e.target.value)} placeholder="⌕ Title, summary or project" aria-label="Search Copilot sessions" />
            {(
              [
                ["", "All"],
                ["chat", "Copilot Chat"],
                ["cowork", "Cowork"],
              ] as const
            ).map(([v, l]) => (
              <button key={v} type="button" className={chip(kind === v)} aria-pressed={kind === v} onClick={() => setKind(v)}>
                {l}
              </button>
            ))}
            <select className="input h-8 w-auto py-0 text-xs" value={days} onChange={(e) => setDays(e.target.value)} aria-label="Period">
              <option value="7">Last 7 days</option>
              <option value="30">Last 30 days</option>
              <option value="90">Last 90 days</option>
              <option value="3650">Everything</option>
            </select>
            {data?.last_seen && <span className="ml-auto text-xs muted">Last picked up {ago(data.last_seen)}</span>}
          </div>

          <section className="card p-2" aria-label="Copilot sessions">
            <LoadProblem error={error} loadedAt={loadedAt} reload={reload} />
            {!data ? (
              !error && <EmptyState>Loading…</EmptyState>
            ) : !sessions.length ? (
              <EmptyState>No sessions match.</EmptyState>
            ) : (
              groups.map((g) => (
                <div key={g.label}>
                  <div className="px-3 pb-1 pt-3 text-[11px] font-semibold uppercase tracking-wider text-slate-400">{g.label}</div>
                  <SessionRows sessions={g.rows} onChanged={reload} />
                </div>
              ))
            )}
          </section>
          <p className="text-xs muted">
            Picked up by the Edge extension while Copilot Chat or Cowork is open in your work Edge profile, so open them now and then to keep this up to date. Copilot
            lists your recent chats; WorkStation keeps them after they drop off.
          </p>
        </>
      )}
    </div>
  );
}
