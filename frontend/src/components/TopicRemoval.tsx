import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { api } from "../api/client";
import { useToast } from "./Toast";

type Removed = { kind: "thread" | "file"; key: string; title: string };
type RemovalContext = { rows: Removed[]; busy: boolean; error: string | null; change: (row: Removed, restore?: boolean) => Promise<void> };
const Context = createContext<RemovalContext | null>(null);

export function TopicRemovalProvider({ topicId, onChanged, children }: { topicId: number | null; onChanged: () => unknown; children: ReactNode }) {
  const [rows, setRows] = useState<Removed[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const pending = useRef(false);
  const live = useRef(true);
  const requests = useRef(0);
  const activeTopic = useRef(topicId);
  activeTopic.current = topicId;
  const notify = useToast();
  const load = useCallback(async () => {
    if (!topicId || !live.current || activeTopic.current !== topicId) return;
    const generation = ++requests.current;
    const current = () => live.current && generation === requests.current && activeTopic.current === topicId;
    try {
      const next = await api.get<Removed[]>(`/api/projects/${topicId}/removed`);
      if (current()) { setRows(next); setError(null); }
    } catch (e) {
      if (current()) setError((e as Error).message);
      throw e;
    }
  }, [topicId]);
  useEffect(() => {
    live.current = true;
    setRows([]);
    setError(null);
    void load().catch(() => {});
    return () => { live.current = false; requests.current += 1; };
  }, [load]);
  const change = async (row: Removed, restore = false) => {
    if (!topicId || pending.current) return;
    pending.current = true;
    setBusy(true);
    setError(null);
    try {
      await api.post(`/api/projects/${topicId}/removed`, { kind: row.kind, key: row.key, restore });
      await Promise.all([load(), onChanged()]);
      if (restore) notify(`Automatic matching allowed again for ${row.title}. The item appears here only if it matches this topic.`);
      else notify(`${row.title} removed from this topic. The original ${row.kind === "file" ? "file" : "conversation"} is unchanged.`,
        { ms: 10000, action: { label: "Undo", run: () => change(row, true) } });
    } catch (e) {
      const message = (e as Error).message;
      setError(message);
      notify(`Could not ${restore ? "restore automatic matching" : "remove the item"}: ${message}`, { kind: "error" });
    } finally {
      pending.current = false;
      setBusy(false);
    }
  };
  return <Context.Provider value={topicId ? { rows, busy, error, change } : null}>{children}</Context.Provider>;
}

export function TopicRemoveButton({ kind, itemKey, title }: { kind: Removed["kind"]; itemKey: string; title: string }) {
  const ctx = useContext(Context);
  if (!ctx) return null;
  return <button type="button" className="btn-secondary my-1 shrink-0 self-center px-2.5 py-1 text-xs" disabled={ctx.busy}
    title="Keep this item out of this topic. The original and other topics are unchanged."
    aria-label={`Remove from this topic: ${title}`}
    onClick={(e) => { e.stopPropagation(); void ctx.change({ kind, key: itemKey, title }); }}>
    {ctx.busy ? "Saving…" : "Remove from this topic"}
  </button>;
}

export function TopicRemovedItems() {
  const ctx = useContext(Context);
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [kind, setKind] = useState<Removed["kind"] | "">("");
  const [reverse, setReverse] = useState(false);
  if (!ctx) return null;
  const shown = ctx.rows.filter((r) => (!kind || r.kind === kind) && r.title.toLowerCase().includes(q.trim().toLowerCase()))
    .sort((a, b) => (reverse ? -1 : 1) * a.title.localeCompare(b.title));
  return <section className="space-y-3 text-sm" aria-label="Removed items">
    <button type="button" className="text-brand-700 underline dark:text-brand-300" aria-expanded={open} aria-controls="removed-topic-items" onClick={() => setOpen(!open)}>
      {open ? "Hide removed items" : "Manage removed items"} ({ctx.rows.length})
    </button>
    {ctx.error && <p role="alert" className="text-red-600 dark:text-red-400">Could not update removed items: {ctx.error}. Reload this page to check the saved result.</p>}
    {open && <div id="removed-topic-items" className="card space-y-3 p-5">
      <h2 className="font-semibold">Removed from this topic</h2>
      <p className="muted">The originals stay available. Allowing automatic matching again removes only this exclusion; an item returns here only if it still matches this topic.</p>
      {ctx.rows.length > 0 && <>
        <div className="flex flex-wrap items-center gap-3">
          <input className="input max-w-md" type="search" aria-label="Filter removed items" placeholder="Find a removed item" value={q} onChange={(e) => setQ(e.target.value)} />
          <button type="button" className="btn-secondary" onClick={() => setReverse(!reverse)}>{reverse ? "▼ Name descending" : "▲ Name ascending"}</button>
          <select className="input w-auto" aria-label="Removed item type" value={kind} onChange={(e) => setKind(e.target.value as typeof kind)}>
            <option value="">All items</option><option value="thread">Conversations</option><option value="file">Documents</option>
          </select>
        </div>
        <p className="text-xs muted">{shown.length} of {ctx.rows.length} removed items</p>
      </>}
      {shown.length ? <ul className="divide-y divide-slate-100 dark:divide-slate-700">
        {shown.map((r) => <li key={`${r.kind}:${r.key}`} className="flex items-start justify-between gap-4 py-3">
          <div className="min-w-0 flex-1 break-words"><span className="block font-medium">{r.title}</span><span className="text-xs muted">{r.kind === "file" ? "Document" : "Conversation"}</span></div>
          <button type="button" className="btn-secondary shrink-0" disabled={ctx.busy} onClick={() => void ctx.change(r, true)}>{ctx.busy ? "Saving…" : "Allow automatic matching again"}</button>
        </li>)}
      </ul> : ctx.rows.length ? <p>No removed items match. <button type="button" className="text-brand-700 underline dark:text-brand-300" onClick={() => { setQ(""); setKind(""); }}>Clear filter</button></p>
        : <p className="muted">No removed items. Use Remove from this topic beside an unrelated conversation or document.</p>}
    </div>}
  </section>;
}
