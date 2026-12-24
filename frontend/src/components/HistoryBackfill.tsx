import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { HistoryState } from "../api/types";
import { ago } from "../lib/format";
import { useApi } from "../lib/useApi";
import CollapsibleCard from "./CollapsibleCard";
import { LOCALE } from "../lib/locale";
import { useDirectOutlook } from "../lib/outlook";
import NotConnected from "./NotConnected";

const longDate = (iso: string) =>
  new Date(iso).toLocaleDateString(LOCALE, { day: "numeric", month: "short", year: "numeric" });

const WEIGHTS = { mail: 0.55, discover: 0.1, chats: 0.35 };

function percent(h: HistoryState): number {
  const p = h.progress;
  return Math.round(100 * (p.mail * WEIGHTS.mail + p.discover * WEIGHTS.discover + p.chats * WEIGHTS.chats));
}

function stage(h: HistoryState): string {
  if (h.phase === "mail") return `email back to ${longDate(h.mail_floor)}`;
  if (h.phase === "discover") return `finding older Teams chats, back to ${longDate(h.discover_floor)}`;
  if (h.phase === "chats") return `Teams chats, ${h.chats_done} of ${h.chats_total}`;
  return "finishing";
}

function outcome(h: HistoryState): string {
  const s = h.stats;
  const mail = (s.mail_stored ?? 0) + (s.mail_automated ?? 0);
  return `${mail.toLocaleString()} emails and ${(s.chat_messages_stored ?? 0).toLocaleString()} chat messages from ${s.chats_fetched ?? 0} chats`;
}

function Spinner() {
  return (
    <span className="inline-block h-3.5 w-3.5 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden />
  );
}

/**
 * Fetches older mail and chats in the background (the worker does it between regular runs).
 * `compact` is a single line for pages that just need "fetch more" and progress.
 */
export default function HistoryBackfill({
  compact = false,
  wantDays,
  onAdvance,
}: {
  compact?: boolean;
  wantDays?: number;
  onAdvance?: () => void;
}) {
  const [polling, setPolling] = useState(false);
  const { data: h, loadedAt, reload } = useApi<HistoryState | null>("/api/history", polling ? 10000 : 0);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const direct = useDirectOutlook();
  const running = h?.status === "running";
  const lastUpdate = useRef<string | null>(null);

  useEffect(() => setPolling(running), [running]);

  useEffect(() => {
    if (!h?.updated_at || h.updated_at === lastUpdate.current) return;
    if (lastUpdate.current) onAdvance?.();
    lastUpdate.current = h.updated_at;
  }, [h?.updated_at, onAdvance]);

  const start = async (days: number) => {
    setBusy(true);
    setErr(null);
    try {
      await api.post("/api/history", { days });
      await reload();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const cancel = async () => {
    setBusy(true);
    try {
      await api.post("/api/history/cancel");
      await reload();
    } finally {
      setBusy(false);
    }
  };

  if (compact) {
    if (running && h) {
      return (
        <span className="inline-flex items-center gap-1.5 text-brand-700 dark:text-brand-300" role="status">
          <Spinner />
          Fetching history to {longDate(h.target)}: {stage(h)} ({percent(h)}%)
        </span>
      );
    }
    if (!wantDays) return null;
    return (
      <>
        <button
          type="button"
          onClick={() => start(wantDays)}
          disabled={busy}
          className="whitespace-nowrap font-semibold text-brand-700 underline hover:text-brand-800 disabled:opacity-60 dark:text-brand-300 dark:hover:text-brand-200"
        >
          Fetch {wantDays} days of history
        </button>
        {err && <span className="text-red-600 dark:text-red-400"> ({err})</span>}
      </>
    );
  }

  const summary =
    h && running
      ? `Fetching ${h.days} days: ${stage(h)} (${percent(h)}%)`
      : h?.status === "done"
        ? `✓ ${h.days} days fetched ${h.finished_at ? ago(h.finished_at) : ""}`
        : h?.status === "error"
          ? "Stopped after errors"
          : loadedAt
            ? direct ? "Recent mail only" : "Recent mail and chats only"
            : undefined;
  return (
    <CollapsibleCard id="history" title="History" summary={summary}>
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0 flex-1 space-y-1 text-sm">
          <p className="muted">
            Regular runs only collect recent email{direct ? "" : " and chats"}. Fetch older history once, in the background between runs.
            {!direct && " Teams search only finds chats as far back as your chat retention allows."}
          </p>
          <NotConnected what="older Teams chats" />
          {h && running && (
            <div className="space-y-2 pt-2">
              <div className="flex items-center justify-between gap-3">
                <span className="inline-flex items-center gap-1.5">
                  <Spinner /> Fetching {h.days} days, back to {longDate(h.target)}: {stage(h)}
                </span>
                <span className="font-semibold tabular-nums">{percent(h)}%</span>
              </div>
              <div
                className="h-2 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-700"
                role="progressbar"
                aria-valuenow={percent(h)}
                aria-valuemin={0}
                aria-valuemax={100}
                aria-label="History backfill progress"
              >
                <div className="h-full rounded-full bg-brand-600 transition-all dark:bg-brand-500" style={{ width: `${percent(h)}%` }} />
              </div>
              <p className="text-xs muted">
                So far: {outcome(h)}. Updated {ago(h.updated_at)}.
                {h.consecutive_errors > 0 && ` Retrying after an error: ${h.last_error}`}
              </p>
            </div>
          )}
          {h && h.status === "done" && (
            <p className="pt-1">
              ✓ Fetched {h.days} days of history {h.finished_at ? ago(h.finished_at) : ""}: {outcome(h)}.
            </p>
          )}
          {h && h.status === "cancelled" && <p className="pt-1 muted">Cancelled {h.finished_at ? ago(h.finished_at) : ""}. Progress so far is kept.</p>}
          {h && h.status === "error" && (
            <p className="pt-1 text-red-600 dark:text-red-400">Stopped after repeated errors: {h.last_error}. Start again to resume.</p>
          )}
          {err && <p className="pt-1 text-red-600 dark:text-red-400">{err}</p>}
        </div>
        <div className="flex flex-wrap gap-2">
          {running ? (
            <button className="btn-secondary" onClick={cancel} disabled={busy}>
              Cancel
            </button>
          ) : (
            <>
              <button className="btn-secondary" onClick={() => start(90)} disabled={busy}>
                Fetch 90 days
              </button>
              <button className="btn-primary" onClick={() => start(365)} disabled={busy}>
                Fetch 365 days
              </button>
            </>
          )}
        </div>
      </div>
    </CollapsibleCard>
  );
}
