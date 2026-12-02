import { useState } from "react";
import { api } from "../api/client";
import type { Status } from "../api/types";
import { CLOSE_HINT, STATUS_HINT, STATUS_LABEL, STATUS_SHAPE } from "../lib/format";
import { TopicOptions, useTopics } from "../lib/topics";
import { useDrawer } from "./ThreadDrawer";

const ACTIONS: { status: Status; label: string }[] = [
  { status: "waiting_on_me", label: STATUS_LABEL.waiting_on_me },
  { status: "waiting_on_others", label: STATUS_LABEL.waiting_on_others },
  { status: "fyi", label: STATUS_LABEL.fyi },
  { status: "done", label: STATUS_LABEL.done },
  { status: "acknowledged", label: STATUS_LABEL.acknowledged },
  { status: "dismissed", label: "Dismiss" },
];

/** Sticky action bar for the conversations you've ticked. */
export default function BulkBar({ keys, onClear }: { keys: string[]; onClear: () => void }) {
  const { refresh } = useDrawer();
  const { topics, clients } = useTopics();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!keys.length) return null;

  async function apply(body: object) {
    setBusy(true);
    setError(null);
    try {
      await api.post("/api/threads/bulk", { keys, ...body });
      onClear();
      refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Update failed");
    } finally {
      setBusy(false);
    }
  }

  function move(value: string) {
    if (value === "") return;
    apply(value === "0" ? { clear_project: true } : { project_id: Number(value) });
  }

  function setClient(value: string) {
    if (value === "") return;
    apply(value === "0" ? { clear_client: true } : { client_id: Number(value) });
  }

  return (
    <div
      role="region"
      aria-label="Bulk actions"
      className="card sticky bottom-4 z-30 flex flex-wrap items-center gap-2 border-brand-200 p-3 text-sm shadow-lg dark:border-brand-800"
    >
      <span className="font-semibold">{keys.length} selected</span>
      <span className="muted" aria-hidden="true">
        ·
      </span>
      <span className="muted">Mark as:</span>
      {ACTIONS.map((a) => (
        <button
          key={a.status}
          type="button"
          className="btn-secondary px-2.5 py-1 text-xs"
          disabled={busy}
          title={a.status in CLOSE_HINT ? CLOSE_HINT[a.status as keyof typeof CLOSE_HINT] : STATUS_HINT[a.status]}
          onClick={() => apply({ status: a.status })}
        >
          <span aria-hidden="true">{STATUS_SHAPE[a.status]}</span> {a.label}
        </button>
      ))}
      <span className="muted" aria-hidden="true">
        ·
      </span>
      <label className="flex items-center gap-1.5">
        <span className="muted">Topic</span>
        <select className="input w-auto py-1" value="" disabled={busy} onChange={(e) => move(e.target.value)}>
          <option value="">Move to…</option>
          <option value="0">No topic</option>
          <TopicOptions topics={topics} clients={clients} includeThemes={false} />
        </select>
      </label>
      <label className="flex items-center gap-1.5">
        <span className="muted">Client</span>
        <select className="input w-auto py-1" value="" disabled={busy} onChange={(e) => setClient(e.target.value)}>
          <option value="">Set to…</option>
          <option value="0">No client</option>
          {clients.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </select>
      </label>
      <button type="button" className="btn-secondary ml-auto px-2.5 py-1 text-xs" onClick={onClear} disabled={busy}>
        Clear
      </button>
      {error && (
        <p role="alert" className="w-full text-xs text-red-600 dark:text-red-400">
          {error}
        </p>
      )}
    </div>
  );
}

/** Selection state for a list of conversations; drops keys that leave the list. */
export function useSelection(visible: string[]) {
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const keys = visible.filter((k) => picked.has(k));
  const all = visible.length > 0 && keys.length === visible.length;
  return {
    keys,
    all,
    some: keys.length > 0 && !all,
    has: (k: string) => picked.has(k),
    toggle: (k: string, on: boolean) =>
      setPicked((prev) => {
        const next = new Set(prev);
        if (on) next.add(k);
        else next.delete(k);
        return next;
      }),
    setAll: (on: boolean) => setPicked(on ? new Set(visible) : new Set()),
    /** Tick or untick a subset (e.g. one panel's "Select all") without touching the rest. */
    setMany: (subset: string[], on: boolean) =>
      setPicked((prev) => {
        const next = new Set(prev);
        for (const k of subset) {
          if (on) next.add(k);
          else next.delete(k);
        }
        return next;
      }),
    clear: () => setPicked(new Set()),
  };
}