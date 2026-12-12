import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { RunInfo, StatusInfo } from "../api/types";
import { ago } from "../lib/format";

export const RUN_REQUESTED = "collection-requested";

export function runLabel(run: RunInfo) {
  switch (run.status) {
    case "requested": return "Queued";
    case "running": return "Running";
    case "partial": return "Partial";
    case "error": return "Failed";
    case "ok": return "Up to date";
    default: return run.status;
  }
}

export function collectionText(status: StatusInfo) {
  const run = status.running_run ?? status.queued_run ?? status.last_run;
  if (!run) return "No runs yet";
  const label = runLabel(run);
  if (run.status === "partial" || run.status === "error") {
    const reason = run.failed_sources.length ? `Couldn't update ${run.failed_sources.join(", ")}`
      : run.sign_in_required ? "Sign in again" : "Check run details";
    return `${label} · ${reason}`;
  }
  return run.finished_at ? `${label} · ${ago(run.finished_at)}` : label;
}

export default function CollectionStatus({ status, reload }: { status: StatusInfo; reload: () => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  const active = status.running_run ?? status.queued_run;
  const last = status.last_run?.status;
  async function retry() {
    setBusy(true);
    setError(false);
    try {
      await api.post("/api/run");
      await reload();
    } catch {
      setError(true);
    } finally {
      setBusy(false);
    }
  }
  const color = active ? "bg-brand-500" : last === "ok" ? "bg-emerald-500" : last === "partial" ? "bg-amber-500" : "bg-red-500";
  return (
    <div className="text-xs text-slate-600 dark:text-slate-300">
      <div role="status" aria-label="Collection">
        <Link to="/settings#runs" className="hover:underline">
          {(active || last) && <span className={`mr-1.5 inline-block h-2 w-2 rounded-full ${color}`} />}
          {collectionText(status)}
        </Link>
      </div>
      {!active && (last === "error" || last === "partial") && (
        <button type="button" disabled={busy} onClick={retry} className="mt-1 font-semibold text-brand-700 hover:underline dark:text-brand-300">
          {busy ? "Requesting…" : "Retry"}
        </button>
      )}
      {error && <p role="alert">Couldn’t request a run. Try again.</p>}
    </div>
  );
}
