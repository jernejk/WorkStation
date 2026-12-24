import NotConnected from "../components/NotConnected";
import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import type { SearchConversation, SearchResults } from "../api/types";
import { SessionRows } from "./CopilotPage";
import BulkBar, { useSelection } from "../components/BulkBar";
import EmptyState from "../components/EmptyState";
import Highlight from "../components/Highlight";
import LoadProblem from "../components/LoadProblem";
import SelectAll from "../components/SelectAll";
import SourceIcon from "../components/SourceIcon";
import StatusPill from "../components/StatusPill";
import TopicPills from "../components/TopicPills";
import { useDrawer } from "../components/ThreadDrawer";
import { ago, bookingDates, dateTime, time } from "../lib/format";
import { TopicOptions, useTopics } from "../lib/topics";
import { useApi } from "../lib/useApi";

const CHANNELS = [
  { value: "", label: "Everything" },
  { value: "mail", label: "Email" },
  { value: "chat", label: "Teams" },
  { value: "engage", label: "Viva Engage" },
  { value: "recap", label: "Meeting recaps" },
  { value: "event", label: "Meetings" },
  { value: "file", label: "Files" },
  { value: "note", label: "OneNote" },
  { value: "copilot", label: "Copilot sessions" },
];
const PERIODS = [
  { value: "", label: "Any time" },
  { value: "7", label: "Last 7 days" },
  { value: "30", label: "Last 30 days" },
  { value: "90", label: "Last 90 days" },
  { value: "365", label: "Last year" },
];

function Row({ c, selected, onSelect }: { c: SearchConversation; selected: boolean; onSelect: (on: boolean) => void }) {
  const { open } = useDrawer();
  const t = c.thread;
  const title = t.title || "(no subject)";
  return (
    <div className="group flex items-start gap-1 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700/50">
      <input
        type="checkbox"
        className="ml-3 mt-3.5 shrink-0"
        checked={selected}
        onChange={(e) => onSelect(e.target.checked)}
        aria-label={`Select ${title}`}
      />
      <button onClick={() => open(t.key)} className="block min-w-0 flex-1 px-3 py-3 text-left">
        <div className="flex items-start gap-3">
          <span className="mt-0.5">
            <SourceIcon source={t.source} />
          </span>
          <div className="min-w-0 flex-1">
            <div className="truncate text-sm font-semibold text-slate-900 group-hover:text-brand-700 dark:text-slate-100 dark:group-hover:text-brand-300">
              {title}
            </div>
            {c.snippet && (
              <p className="reading mt-1 line-clamp-3 text-sm text-slate-700 [overflow-wrap:anywhere] dark:text-slate-300">
                <Highlight text={c.snippet} />
              </p>
            )}
            <div className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-slate-500 dark:text-slate-400">
              <StatusPill status={t.status} />
              <TopicPills t={t} />
              <span>
                {c.match === "summary" ? "Matched the summary" : c.hits > 1 ? `${c.hits} matching messages` : "1 matching message"}
              </span>
              <span aria-hidden>·</span>
              <span title={dateTime(c.item_ts ?? t.last_ts)}>
                {c.item_sender ? `${c.item_sender}, ` : ""}
                {ago(c.item_ts ?? t.last_ts)}
              </span>
            </div>
          </div>
        </div>
      </button>
    </div>
  );
}

export default function SearchPage() {
  const [params, setParams] = useSearchParams();
  const q = params.get("q") ?? "";
  const [draft, setDraft] = useState(q);
  const { topics, clients } = useTopics();
  const { version } = useDrawer();

  // Typing updates the URL (and so the results) after a short pause; the URL is the source of truth.
  useEffect(() => setDraft(q), [q]);
  useEffect(() => {
    if (draft === q) return;
    const t = setTimeout(() => set("q", draft), 250);
    return () => clearTimeout(t);
  }, [draft]); // eslint-disable-line react-hooks/exhaustive-deps

  function set(key: string, value: string) {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: key === "q" });
  }

  const person = params.get("person") ?? "";
  const api = new URLSearchParams();
  for (const k of ["q", "source", "days", "project_id", "client_id", "person", "sort", "include_automated"]) {
    const v = params.get(k);
    if (v) api.set(k, v);
  }
  const active = !!(q.trim() || person);
  const { data, error, loading, loadedAt, reload } = useApi<SearchResults>(active ? `/api/search?${api}` : null);
  const sel = useSelection((data?.conversations ?? []).map((c) => c.key));
  useEffect(() => {
    if (version && active) reload();
  }, [version]); // eslint-disable-line react-hooks/exhaustive-deps

  const source = params.get("source") ?? "";
  const side = data && (data.people.length || data.meetings.length || data.files.length || data.notes.length || data.copilot?.length);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Search</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Find anything in my email, chats, Viva Engage, meeting recaps, meetings, files (including documents I've opened),
          OneNote pages and my Copilot sessions. Not sure what to search for? Use Ask instead.
        </p>
          <NotConnected what="Teams chats, meeting recaps, Viva Engage, SharePoint and OneDrive files, and OneNote" />
      </div>

      <div className="card space-y-3 p-4">
        <div className="relative">
          <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" aria-hidden>
            ⌕
          </span>
          <input
            id="search-q"
            type="search"
            autoFocus
            className="input py-2.5 pl-9 text-base"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && set("q", draft)}
            placeholder='Search… e.g. cowork licence, "change request" saltbush, meridian OR fernwood -agent'
            aria-label="Search"
          />
        </div>
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <select className="input w-auto py-1.5" value={source} onChange={(e) => set("source", e.target.value)} aria-label="Channel">
            {CHANNELS.map((c) => (
              <option key={c.value} value={c.value}>
                {c.label}
              </option>
            ))}
          </select>
          <select className="input w-auto py-1.5" value={params.get("days") ?? ""} onChange={(e) => set("days", e.target.value)} aria-label="Period">
            {PERIODS.map((p) => (
              <option key={p.value} value={p.value}>
                {p.label}
              </option>
            ))}
          </select>
          <select
            className="input w-auto py-1.5"
            value={params.get("project_id") ?? ""}
            onChange={(e) => set("project_id", e.target.value)}
            aria-label="Topic"
          >
            <option value="">Any topic</option>
            <option value="0">No topic</option>
            <TopicOptions topics={topics} clients={clients} />
          </select>
          <select
            className="input w-auto py-1.5"
            value={params.get("client_id") ?? ""}
            onChange={(e) => set("client_id", e.target.value)}
            aria-label="Client"
          >
            <option value="">Any client</option>
            {clients.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
          <select className="input w-auto py-1.5" value={params.get("sort") ?? ""} onChange={(e) => set("sort", e.target.value)} aria-label="Sort">
            <option value="">Best match</option>
            <option value="recent">Newest first</option>
          </select>
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={params.get("include_automated") === "true"}
              onChange={(e) => set("include_automated", e.target.checked ? "true" : "")}
            />
            Include automated mail
          </label>
          {person && (
            <span className="inline-flex items-center gap-1 rounded-full bg-brand-50 px-2.5 py-1 text-brand-800 dark:bg-brand-950 dark:text-brand-200">
              From {person}
              <button type="button" onClick={() => set("person", "")} aria-label="Remove person filter" className="ml-1 font-bold">
                ×
              </button>
            </span>
          )}
        </div>
      </div>

      <LoadProblem error={error} loadedAt={loadedAt} reload={reload} />
      {!active ? (
        <div className="card reading space-y-2 p-6 text-sm text-slate-700 dark:text-slate-300">
          <p className="font-semibold text-slate-900 dark:text-white">Tips</p>
          <ul className="list-disc space-y-1 pl-5">
            <li>All words must match, in any form: <em>licence</em> finds licences and licensing.</li>
            <li>
              Quote a phrase: <code>"change request"</code>. Use <code>OR</code> for either word, and <code>-word</code> to leave
              something out.
            </li>
            <li>
              Press <kbd className="rounded border px-1">/</kbd> or <kbd className="rounded border px-1">Ctrl</kbd>+
              <kbd className="rounded border px-1">K</kbd> anywhere to search.
            </li>
          </ul>
        </div>
      ) : !data ? (
        loading && <EmptyState>Searching…</EmptyState>
      ) : (
        <div className={`grid items-start gap-6 ${side ? "xl:grid-cols-[minmax(0,3fr)_minmax(16rem,1fr)]" : ""}`}>
          <section className="card min-w-0 p-4" aria-labelledby="results-convos">
            <div className="mb-2 flex flex-wrap items-center justify-between gap-2 px-3">
              <h2 id="results-convos" className="text-sm font-semibold text-slate-700 dark:text-slate-200">
                Conversations{" "}
                <span className="muted font-normal">
                  ({data.total_conversations > data.conversations.length
                    ? `top ${data.conversations.length} of ${data.total_conversations}`
                    : data.total_conversations}
                  , {data.took_ms} ms)
                </span>
              </h2>
              {data.conversations.length > 1 && <SelectAll all={sel.all} some={sel.some} onChange={sel.setAll} />}
            </div>
            {data.conversations.length ? (
              <div className="divide-y divide-slate-100 dark:divide-slate-700/60">
                {data.conversations.map((c) => (
                  <Row key={c.key} c={c} selected={sel.has(c.key)} onSelect={(on) => sel.toggle(c.key, on)} />
                ))}
              </div>
            ) : (
              <EmptyState>No conversations match{source && !["event", "file", "note", "copilot"].includes(source) ? " in this channel" : ""}.</EmptyState>
            )}
          </section>

          {side ? (
            <aside className="space-y-6">
              {data.people.length > 0 && (
                <section className="card p-4" aria-labelledby="results-people">
                  <h2 id="results-people" className="mb-2 text-sm font-semibold text-slate-700 dark:text-slate-200">
                    People
                  </h2>
                  <ul className="space-y-1">
                    {data.people.map((p) => (
                      <li key={p.email}>
                        <button
                          type="button"
                          onClick={() => set("person", p.email)}
                          className="w-full rounded-lg px-2 py-1.5 text-left text-sm hover:bg-slate-50 dark:hover:bg-slate-700/50"
                          title={`Show conversations from ${p.name || p.email}`}
                        >
                          <span className="block font-medium">{p.name || p.email}</span>
                          <span className="block text-xs muted">
                            {p.email} · {p.count} message{p.count === 1 ? "" : "s"} · {ago(p.last_ts)}
                          </span>
                        </button>
                      </li>
                    ))}
                  </ul>
                </section>
              )}
              {data.meetings.length > 0 && (
                <section className="card p-4" aria-labelledby="results-meetings">
                  <h2 id="results-meetings" className="mb-2 text-sm font-semibold text-slate-700 dark:text-slate-200">
                    Meetings
                  </h2>
                  <ul className="space-y-3 text-sm">
                    {data.meetings.map(({ event: e, snippet }) => (
                      <li key={e.id}>
                        {e.web_link ? (
                          <a href={e.web_link} target="_blank" rel="noreferrer" className="font-medium hover:text-brand-700 hover:underline dark:hover:text-brand-300">
                            {e.subject}
                          </a>
                        ) : (
                          <span className="font-medium">{e.subject}</span>
                        )}
                        <span className="block text-xs muted">
                          {e.background ? (
                            <span title="Longer than 10 hours: shown like an all-day event, not counted as a meeting">
                              {bookingDates(e)} · background booking
                            </span>
                          ) : (
                            <>
                              {dateTime(e.start)}
                              {!e.all_day && ` – ${time(e.end)}`}
                            </>
                          )}
                          {e.project && ` · ${e.project}`}
                        </span>
                        {snippet && snippet !== e.subject && (
                          <p className="mt-0.5 line-clamp-2 text-xs text-slate-600 dark:text-slate-300">
                            <Highlight text={snippet} />
                          </p>
                        )}
                      </li>
                    ))}
                  </ul>
                </section>
              )}
              {data.files.length > 0 && (
                <section className="card p-4" aria-labelledby="results-files">
                  <h2 id="results-files" className="mb-2 text-sm font-semibold text-slate-700 dark:text-slate-200">
                    Files
                  </h2>
                  <ul className="space-y-2 text-sm">
                    {data.files.map((f) => (
                      <li key={f.id}>
                        {f.web_url ? (
                          <a href={f.web_url} target="_blank" rel="noreferrer" className="break-words font-medium hover:text-brand-700 hover:underline dark:hover:text-brand-300">
                            {f.name}
                          </a>
                        ) : (
                          <span className="break-words font-medium">{f.name}</span>
                        )}
                        <span className="block text-xs muted">
                          {[
                            f.opened_at && `opened ${ago(f.opened_at)}${f.opened_visits > 1 ? ` (${f.opened_visits}×)` : ""}`,
                            f.modified_at && `edited ${f.modified_by ? `by ${f.modified_by} ` : ""}${ago(f.modified_at)}`,
                            f.project,
                          ]
                            .filter(Boolean)
                            .join(" · ")}
                        </span>
                      </li>
                    ))}
                  </ul>
                </section>
              )}
              {data.notes.length > 0 && (
                <section className="card p-4" aria-labelledby="results-notes">
                  <h2 id="results-notes" className="mb-2 text-sm font-semibold text-slate-700 dark:text-slate-200">
                    OneNote
                  </h2>
                  <ul className="space-y-3 text-sm">
                    {data.notes.map((n) => (
                      <li key={n.id}>
                        {n.web_url ? (
                          <a href={n.web_url} target="_blank" rel="noreferrer" className="break-words font-medium hover:text-brand-700 hover:underline dark:hover:text-brand-300">
                            {n.title || "(untitled page)"}
                          </a>
                        ) : (
                          <span className="break-words font-medium">{n.title || "(untitled page)"}</span>
                        )}
                        <span className="block text-xs muted">{[n.where, n.modified_at && `edited ${ago(n.modified_at)}`, n.project].filter(Boolean).join(" · ")}</span>
                        {n.snippet && n.snippet !== n.title && (
                          <p className="mt-0.5 line-clamp-2 text-xs text-slate-600 dark:text-slate-300">
                            <Highlight text={n.snippet} />
                          </p>
                        )}
                      </li>
                    ))}
                  </ul>
                </section>
              )}
              {(data.copilot?.length ?? 0) > 0 && (
                <section className="card p-2" aria-labelledby="results-copilot">
                  <h2 id="results-copilot" className="mb-1 px-2 pt-2 text-sm font-semibold text-slate-700 dark:text-slate-200">
                    <Link to="/copilot" className="hover:underline">
                      Copilot sessions
                    </Link>
                  </h2>
                  <SessionRows sessions={data.copilot!} onChanged={reload} />
                </section>
              )}
            </aside>
          ) : null}
        </div>
      )}
      <BulkBar keys={sel.keys} onClear={sel.clear} />
    </div>
  );
}
