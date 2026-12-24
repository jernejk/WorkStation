import NotConnected from "../components/NotConnected";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { ClientConfig, FileEntry, FileKind, FileOrigin, FilesResult, FileTagReason, ProjectConfig } from "../api/types";
import EmptyState from "../components/EmptyState";
import LoadProblem from "../components/LoadProblem";
import { useDrawer } from "../components/ThreadDrawer";
import { ago, dateTime } from "../lib/format";
import { TopicOptions, useTopics } from "../lib/topics";
import TopicChip from "../components/TopicChip";
import HoverCard from "../components/HoverCard";
import { short } from "../lib/ui";
import { useApi } from "../lib/useApi";

const ORIGIN_LABEL: Record<FileOrigin, string> = {
  opened: "I've opened",
  folder: "My folders",
  shared: "In conversations",
  search: "Found for a topic",
  note: "My notes",
};
const ORIGIN_HINT: Record<FileOrigin, string> = {
  opened: "Documents I've had open in my work browser",
  folder: "Filed in my OneDrive client folders",
  shared: "Attached, linked or shared in my email and Teams",
  search: "Recently edited documents in SharePoint and OneDrive that match a topic",
  note: "My OneNote pages",
};
const KIND: Record<FileKind, { icon: string; label: string; style?: string }> = {
  word: { icon: "W", label: "Word", style: "bg-blue-100 text-blue-800 dark:bg-blue-900/40 dark:text-blue-200" },
  excel: { icon: "X", label: "Excel", style: "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-200" },
  powerpoint: { icon: "P", label: "PowerPoint", style: "bg-orange-100 text-orange-800 dark:bg-orange-900/40 dark:text-orange-200" },
  pdf: { icon: "PDF", label: "PDF", style: "bg-red-100 text-red-800 dark:bg-red-900/40 dark:text-red-200" },
  note: { icon: "N", label: "OneNote", style: "bg-purple-100 text-purple-800 dark:bg-purple-900/40 dark:text-purple-200" },
  loop: { icon: "∞", label: "Loop" },
  image: { icon: "▣", label: "Image" },
  video: { icon: "▶", label: "Video" },
  other: { icon: "▤", label: "Other" },
};

const WHY: Record<FileTagReason, string> = {
  manual: "You set this",
  folder: "From your client folder",
  name: "From the file name",
  location: "From where it's stored",
  conversation: "From the conversations it was shared in",
};

/** "ClientWork/Advisory/02_CLIENTS/Meridian/Q7 Transformation/03. Deliverables", shortened. */
function shortPath(path: string) {
  const parts = path.split("/").filter(Boolean);
  return (parts.length > 5 ? [parts[0], "…", ...parts.slice(-3)] : parts).join(" › ");
}

function TopicEditor({ f, topics, clients, onDone }: { f: FileEntry; topics: ProjectConfig[]; clients: ClientConfig[]; onDone: () => void }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const value = f.project_id ? `t${f.project_id}` : f.client_id ? `c${f.client_id}` : "none";
  const save = async (v: string) => {
    setBusy(true);
    setErr(null);
    try {
      const body =
        v === "auto" ? { auto: true } : v === "none" ? {} : v.startsWith("c") ? { client_id: Number(v.slice(1)) } : { project_id: Number(v.slice(1)) };
      await api.put(`/api/files/${encodeURIComponent(f.id)}/topic`, body);
      onDone();
    } catch (e) {
      setErr((e as Error).message);
      setBusy(false);
    }
  };
  return (
    <span className="inline-flex items-center gap-1">
      <select
        className="input h-7 w-auto py-0 text-xs"
        aria-label={`Client or topic for ${f.name}`}
        autoFocus
        disabled={busy}
        defaultValue={value}
        onChange={(e) => save(e.target.value)}
        onKeyDown={(e) => e.key === "Escape" && onDone()}
      >
        {f.topic_locked && <option value="auto">Let WorkStation decide</option>}
        <option value="none">No client or topic</option>
        <optgroup label="Clients">
          {clients.map((c) => (
            <option key={c.id} value={`c${c.id}`}>
              {c.name} (client only)
            </option>
          ))}
        </optgroup>
        <TopicOptions topics={topics} clients={clients} includeThemes={false} prefix="t" />
      </select>
      <button type="button" className="text-xs muted hover:underline" onClick={onDone}>
        Cancel
      </button>
      {err && <span className="text-xs text-red-600">{err}</span>}
    </span>
  );
}

function Activity({ f }: { f: FileEntry }) {
  const { open } = useDrawer();
  const bits: React.ReactNode[] = [];
  if (f.opened_at) bits.push(<span key="o">opened {ago(f.opened_at)}{f.opened_visits > 1 ? ` (${f.opened_visits}×)` : ""}</span>);
  if (f.shared_at)
    bits.push(
      <span key="s">
        shared by {f.shared_by ?? "someone"} {ago(f.shared_at)}
        {f.shared_thread && (
          <>
            {" in "}
            <button type="button" className="text-brand-700 hover:underline dark:text-brand-300" onClick={() => open(f.shared_thread!)}>
              {f.shared_in ?? "a conversation"}
            </button>
          </>
        )}
      </span>,
    );
  if (f.modified_at) bits.push(<span key="m">edited {f.modified_by ? `by ${f.modified_by} ` : ""}{ago(f.modified_at)}</span>);
  return (
    <span className="flex flex-wrap gap-x-1.5">
      {bits.map((b, i) => (
        <span key={i}>
          {i > 0 && "· "}
          {b}
        </span>
      ))}
    </span>
  );
}

function Row({ f, topics, clients, onChanged }: { f: FileEntry; topics: ProjectConfig[]; clients: ClientConfig[]; onChanged: () => void }) {
  const k = KIND[f.type] ?? KIND.other;
  const [editing, setEditing] = useState(false);
  const why = f.tag_reason ? WHY[f.tag_reason] : undefined;
  return (
    <li className="flex items-start gap-3 px-4 py-2.5">
      <span
        className={`mt-0.5 inline-flex h-6 min-w-6 shrink-0 items-center justify-center rounded px-1 text-[10px] font-bold ${
          k.style ?? "bg-slate-100 text-slate-600 dark:bg-slate-700 dark:text-slate-300"
        }`}
        title={k.label}
        aria-hidden
      >
        {k.icon}
      </span>
      <div className="min-w-0 flex-1 text-sm">
        <div className="flex flex-wrap items-baseline gap-x-2">
          {f.url ? (
            <a href={f.url} target="_blank" rel="noreferrer" className="font-medium text-slate-900 hover:text-brand-700 hover:underline dark:text-slate-100 dark:hover:text-brand-300">
              {f.name} <span aria-hidden className="text-xs muted">↗</span>
            </a>
          ) : (
            <span className="font-medium">{f.name}</span>
          )}
          {f.editable ? (
            <span title={why}>
              <TopicChip
                project={f.project}
                client={f.client}
                projectId={f.project_id}
                clientId={f.client_id}
                locked={!!f.topic_locked}
                label={f.name}
                onPick={async (p) => {
                  const body = p.kind === "auto" ? { auto: true } : p.kind === "topic" ? { project_id: p.id } : p.kind === "client" ? { client_id: p.id } : {};
                  await api.put(`/api/files/${encodeURIComponent(f.id)}/topic`, body);
                  onChanged();
                }}
              />
            </span>
          ) : editing ? (
            <TopicEditor
              f={f}
              topics={topics}
              clients={clients}
              onDone={() => {
                setEditing(false);
                onChanged();
              }}
            />
          ) : (
            <>
              {(f.client || f.project) && (
                <span className="text-xs" title={why}>
                  {f.client && f.project && !f.project.toLowerCase().startsWith(f.client.toLowerCase()) && (
                    <span className="mr-1 rounded bg-slate-100 px-1.5 py-0.5 text-slate-700 dark:bg-slate-700 dark:text-slate-200">{f.client}</span>
                  )}
                  <span className="rounded bg-brand-50 px-1.5 py-0.5 text-brand-700 dark:bg-brand-950 dark:text-brand-300">
                    {f.topic_locked && <span aria-label="set by you">📌 </span>}
                    {f.project ?? f.client}
                  </span>
                </span>
              )}
              {f.editable && (
                <button
                  type="button"
                  className="text-xs text-slate-500 hover:text-brand-700 hover:underline dark:text-slate-400 dark:hover:text-brand-300"
                  onClick={() => setEditing(true)}
                  aria-label={`Change client or topic for ${f.name}`}
                  title={why ? `${why}. Change it` : "Set a client or topic"}
                >
                  {f.client || f.project ? "change" : "set topic"}
                </button>
              )}
            </>
          )}
        </div>
        <div className="mt-0.5 text-xs muted">
          {f.folder_path ? (
            <span className="mr-1.5">{f.folder_path.split("/").join(" › ")} ·</span>
          ) : (
            f.location && (
              <span className="mr-1.5" title={f.location.split("/").join(" › ")}>
                {shortPath(f.location)} ·
              </span>
            )
          )}
          <Activity f={f} />
        </div>
        {f.excerpt && <div className="reading mt-1 line-clamp-2 text-xs text-slate-600 dark:text-slate-300">{f.excerpt}</div>}
      </div>
      <div className="hidden shrink-0 flex-wrap justify-end gap-1 sm:flex">
        {f.origins.map((o) => (
          <span key={o} className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] text-slate-600 dark:bg-slate-700 dark:text-slate-300" title={ORIGIN_HINT[o]}>
            {ORIGIN_LABEL[o]}
          </span>
        ))}
      </div>
    </li>
  );
}

const ORIGIN_ICON: Record<FileOrigin, string> = { opened: "👁", folder: "📁", shared: "💬", search: "🔎", note: "📝" };

function lastActivity(f: FileEntry): string {
  const at = f.last_activity;
  if (!at) return "";
  const what = at === f.opened_at ? "opened" : at === f.shared_at ? "shared" : "edited";
  return `${what} ${short(at)}${what === "opened" && f.opened_visits > 1 ? ` (${f.opened_visits}×)` : ""}`;
}

function where(f: FileEntry): string {
  const p = f.folder_path || f.location;
  if (p) return p.split(/\/| › /).filter(Boolean).slice(-2).join(" › ");
  return f.shared_in ? `in ${f.shared_in}` : "";
}

function FileDetail({ f }: { f: FileEntry }) {
  const why = f.tag_reason ? WHY[f.tag_reason] : null;
  return (
    <div className="space-y-1.5 text-sm">
      <div className="break-words font-semibold text-slate-900 dark:text-white">{f.name}</div>
      {(f.folder_path || f.location) && <div className="text-xs muted">{(f.folder_path || f.location)!.split("/").join(" › ")}</div>}
      <div className="text-xs">
        <Activity f={f} />
      </div>
      {(f.project || f.client) && (
        <div className="text-xs">
          {[f.client, f.project].filter(Boolean).join(" · ")}
          {why && <span className="muted"> · {why.toLowerCase()}</span>}
        </div>
      )}
      <div className="flex flex-wrap gap-1 pt-0.5">
        {f.origins.map((o) => (
          <span key={o} className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] text-slate-600 dark:bg-slate-700 dark:text-slate-300">
            {ORIGIN_LABEL[o]}
          </span>
        ))}
      </div>
      {f.excerpt && <p className="line-clamp-3 text-xs text-slate-600 dark:text-slate-300">{f.excerpt}</p>}
    </div>
  );
}

type SortKey = "name" | "topic" | "activity";

function FileTable({ files, onChanged }: { files: FileEntry[]; onChanged: () => void }) {
  const [sort, setSort] = useState<{ key: SortKey; desc: boolean }>({ key: "activity", desc: true });
  const rows = [...files].sort((a, b) => {
    const v =
      sort.key === "name"
        ? a.name.localeCompare(b.name)
        : sort.key === "topic"
          ? (a.project ?? a.client ?? "~").localeCompare(b.project ?? b.client ?? "~")
          : (a.last_activity ?? "").localeCompare(b.last_activity ?? "");
    return sort.desc ? -v : v;
  });
  const th = (key: SortKey, label: string, cls = "") => (
    <th scope="col" className={`px-3 py-2 text-left text-[11px] font-semibold uppercase tracking-wider text-slate-400 ${cls}`} aria-sort={sort.key === key ? (sort.desc ? "descending" : "ascending") : "none"}>
      <button type="button" className="uppercase tracking-wider hover:text-brand-700" onClick={() => setSort((s) => ({ key, desc: s.key === key ? !s.desc : key === "activity" }))}>
        {label}
        {sort.key === key ? (sort.desc ? " ↓" : " ↑") : ""}
      </button>
    </th>
  );
  return (
    <table className="w-full table-fixed text-sm">
      <colgroup>
        <col className="w-[44%]" />
        <col className="w-[18%]" />
        <col className="w-[20%]" />
        <col className="w-[11%]" />
        <col className="w-[7%]" />
      </colgroup>
      <thead className="border-b border-slate-100 dark:border-slate-700/60">
        <tr>
          {th("name", "Name")}
          {th("topic", "Client / topic")}
          <th scope="col" className="px-3 py-2 text-left text-[11px] font-semibold uppercase tracking-wider text-slate-400">Where</th>
          {th("activity", "Last activity")}
          <th scope="col" className="px-3 py-2 text-left text-[11px] font-semibold uppercase tracking-wider text-slate-400">From</th>
        </tr>
      </thead>
      <tbody className="divide-y divide-slate-100 dark:divide-slate-700/40">
        {rows.map((f) => {
          const k = KIND[f.type] ?? KIND.other;
          return (
            <tr key={f.id} className="group hover:bg-slate-50 dark:hover:bg-slate-700/40">
              <td className="px-3 py-1.5">
                <HoverCard content={() => <FileDetail f={f} />}>
                  <span className="flex min-w-0 items-center gap-2">
                    <span className={`inline-flex h-5 min-w-5 shrink-0 items-center justify-center rounded px-0.5 text-[9px] font-bold ${k.style ?? "bg-slate-100 text-slate-600 dark:bg-slate-700 dark:text-slate-300"}`} aria-hidden>
                      {k.icon}
                    </span>
                    {f.url ? (
                      <a href={f.url} target="_blank" rel="noreferrer" className="truncate font-medium text-slate-900 hover:text-brand-700 hover:underline dark:text-slate-100 dark:hover:text-brand-300">
                        {f.name}
                      </a>
                    ) : (
                      <span className="truncate font-medium">{f.name}</span>
                    )}
                  </span>
                </HoverCard>
              </td>
              <td className="overflow-hidden px-3 py-1.5">
                {f.editable ? (
                  <TopicChip
                    maxW="max-w-full"
                    project={f.project}
                    client={f.client}
                    projectId={f.project_id}
                    clientId={f.client_id}
                    locked={!!f.topic_locked}
                    label={f.name}
                    onPick={async (p) => {
                      const body = p.kind === "auto" ? { auto: true } : p.kind === "topic" ? { project_id: p.id } : p.kind === "client" ? { client_id: p.id } : {};
                      await api.put(`/api/files/${encodeURIComponent(f.id)}/topic`, body);
                      onChanged();
                    }}
                  />
                ) : (
                  <span className="block truncate text-xs muted">{f.project ?? f.client ?? ""}</span>
                )}
              </td>
              <td className="truncate px-3 py-1.5 text-xs text-slate-500 dark:text-slate-400" title={(f.folder_path || f.location || f.shared_in) ?? ""}>
                {where(f)}
              </td>
              <td className="truncate px-3 py-1.5 text-xs text-slate-500 dark:text-slate-400" title={f.last_activity ? dateTime(f.last_activity) : ""}>
                {lastActivity(f)}
              </td>
              <td className="px-3 py-1.5 text-xs" title={f.origins.map((o) => ORIGIN_LABEL[o]).join(", ")}>
                {f.origins.map((o) => ORIGIN_ICON[o]).join(" ")}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

export default function FilesPage() {
  const { topics, clients } = useTopics();
  const [q, setQ] = useState("");
  const [debounced, setDebounced] = useState("");
  const [origin, setOrigin] = useState<FileOrigin | "">("");
  const [kind, setKind] = useState<FileKind | "">("");
  const [scope, setScope] = useState("");
  const [days, setDays] = useState(90);
  const [layout, setLayout0] = useState<"table" | "cards">(() => (localStorage.getItem("saw_files_layout") as "table" | "cards") || "table");
  const setLayout = (v: "table" | "cards") => (localStorage.setItem("saw_files_layout", v), setLayout0(v));
  useEffect(() => {
    const t = setTimeout(() => setDebounced(q), 250);
    return () => clearTimeout(t);
  }, [q]);

  const params = new URLSearchParams({ days: String(days), limit: "300" });
  if (debounced.trim()) params.set("q", debounced.trim());
  if (origin) params.set("origin", origin);
  if (kind) params.set("kind", kind);
  if (scope.startsWith("c")) params.set("client_id", scope.slice(1));
  if (scope.startsWith("t")) params.set("project_id", scope.slice(1));
  const { data, error, loadedAt, reload } = useApi<FilesResult>(`/api/files?${params}`);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Files</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Every document in one place, newest activity first: ones I've opened, filed in my client folders, shared in my email and
          Teams, or found for a topic, plus my OneNote pages.
        </p>
          <NotConnected what="SharePoint and OneDrive files and OneNote pages; only the names of email attachments are listed" />
      </div>

      <div className="card space-y-3 p-4">
        <div className="flex flex-wrap items-end gap-3">
          <div className="min-w-[16rem] flex-1">
            <label htmlFor="fq" className="eyebrow mb-1 block">
              Find
            </label>
            <input id="fq" type="search" className="input" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Name, folder, conversation or note text" />
          </div>
          <div>
            <label htmlFor="fscope" className="eyebrow mb-1 block">
              Client or topic
            </label>
            <select id="fscope" className="input w-auto" value={scope} onChange={(e) => setScope(e.target.value)}>
              <option value="">Everything</option>
              <optgroup label="Clients">
                {clients.map((c) => (
                  <option key={c.id} value={`c${c.id}`}>
                    {c.name}
                  </option>
                ))}
              </optgroup>
              <optgroup label="Topics">
                {topics.map((t) => (
                  <option key={t.id} value={`t${t.id}`}>
                    {t.name}
                  </option>
                ))}
              </optgroup>
            </select>
          </div>
          <div>
            <label htmlFor="fkind" className="eyebrow mb-1 block">
              Type
            </label>
            <select id="fkind" className="input w-auto" value={kind} onChange={(e) => setKind(e.target.value as FileKind | "")}>
              <option value="">Any type</option>
              {(Object.keys(KIND) as FileKind[]).map((k) => (
                <option key={k} value={k}>
                  {KIND[k].label}
                  {data?.facets.type[k] ? ` (${data.facets.type[k]})` : ""}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label htmlFor="fdays" className="eyebrow mb-1 block">
              Active in
            </label>
            <select id="fdays" className="input w-auto" value={days} onChange={(e) => setDays(Number(e.target.value))}>
              <option value={7}>Last week</option>
              <option value={30}>Last 30 days</option>
              <option value={90}>Last 90 days</option>
              <option value={365}>Last year</option>
            </select>
          </div>
        </div>
        <div className="flex flex-wrap gap-2" role="group" aria-label="Where from">
          {(["", "opened", "folder", "shared", "search", "note"] as const).map((o) => (
            <button
              key={o || "all"}
              type="button"
              onClick={() => setOrigin(o)}
              aria-pressed={origin === o}
              title={o ? ORIGIN_HINT[o] : undefined}
              className={`rounded-full px-3 py-1 text-xs font-medium ${
                origin === o ? "bg-brand-600 text-white dark:bg-brand-500" : "bg-slate-100 text-slate-700 hover:bg-slate-200 dark:bg-slate-700 dark:text-slate-200 dark:hover:bg-slate-600"
              }`}
            >
              {o ? ORIGIN_LABEL[o] : "All"}
              {o && data?.facets.origin[o] ? ` (${data.facets.origin[o]})` : ""}
            </button>
          ))}
        </div>
      </div>

      <section className="card" aria-live="polite">
        <LoadProblem className="m-4" error={error} loadedAt={loadedAt} reload={reload} />
        {!data ? (
          !error && <p className="p-4 text-sm muted">Loading…</p>
        ) : data.files.length ? (
          <>
            <div className="flex items-center justify-between border-b border-slate-100 px-4 py-2 text-xs muted dark:border-slate-700/60">
              <span>{data.total > data.files.length ? `Newest ${data.files.length} of ${data.total}` : `${data.total} file${data.total === 1 ? "" : "s"}`}</span>
              <span className="inline-flex overflow-hidden rounded-lg border border-slate-200 dark:border-slate-600" role="group" aria-label="Layout">
                {(["table", "cards"] as const).map((v) => (
                  <button key={v} type="button" aria-pressed={layout === v} onClick={() => setLayout(v)} className={`px-2.5 py-0.5 ${layout === v ? "bg-brand-600 text-white dark:bg-brand-500" : "hover:bg-slate-100 dark:hover:bg-slate-700"}`}>
                    {v === "table" ? "Table" : "Cards"}
                  </button>
                ))}
              </span>
            </div>
            {layout === "table" ? (
              <FileTable files={data.files} onChanged={reload} />
            ) : (
              <ul className="divide-y divide-slate-100 dark:divide-slate-700/60">
                {data.files.map((f) => (
                  <Row key={f.id} f={f} topics={topics} clients={clients} onChanged={reload} />
                ))}
              </ul>
            )}
          </>
        ) : (
          <div className="p-4">
            <EmptyState>Nothing matches.</EmptyState>
          </div>
        )}
      </section>
      <p className="text-xs muted">Updated {dateTime(new Date().toISOString())}. Opened documents come from my work Edge profiles only.</p>
    </div>
  );
}
