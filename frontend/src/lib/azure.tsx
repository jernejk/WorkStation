import { api } from "../api/client";

export interface Subscription {
  id: string;
  name: string;
  tenant?: string | null;
}

export interface SubscriptionsStatus {
  status: "idle" | "running" | "done" | "error";
  checked: number;
  total: number;
  skipped: string[];
  subscriptions: Subscription[] | null;
  error: string | null;
}

/** Your Azure subscriptions. WorkStation asks every directory you can reach at once; this waits for them, reporting as they answer. */
export async function loadSubscriptions(onProgress: (s: SubscriptionsStatus) => void): Promise<SubscriptionsStatus> {
  for (;;) {
    const s = await api.get<SubscriptionsStatus>("/api/setup/azure/subscriptions");
    onProgress(s);
    if (s.status === "done") return s;
    if (s.status === "error") throw new Error(s.error || "Couldn't list your Azure subscriptions.");
    await new Promise((r) => setTimeout(r, 700));
  }
}

/** "Looking in 3 of 7 directories…" while the list comes in; which directories needed their own sign-in once it's done. */
export function SubscriptionsProgress({ s }: { s: SubscriptionsStatus | null }) {
  if (!s) return null;
  if (s.status === "running") {
    const pct = s.total ? Math.round((100 * s.checked) / s.total) : 0;
    return (
      <div className="space-y-1 text-xs muted" role="status" aria-live="polite">
        <div>
          {s.total
            ? `Looking for your subscriptions in ${s.total} Azure director${s.total === 1 ? "y" : "ies"}: ${s.checked} checked`
            : "Finding the Azure directories you can use…"}
        </div>
        <div className="h-1.5 w-full max-w-xs overflow-hidden rounded bg-slate-200 dark:bg-slate-700">
          <div className="h-full rounded bg-brand-500 transition-all" style={{ width: `${s.total ? pct : 15}%` }} />
        </div>
      </div>
    );
  }
  if (s.status === "done" && s.skipped.length)
    return (
      <details className="text-xs muted">
        <summary className="cursor-pointer">
          Skipped {s.skipped.length === 1 ? "a directory that needs its" : `${s.skipped.length} directories that need their`} own sign-in
        </summary>
        <div className="mt-1">{s.skipped.join(", ")}. A subscription in one of them won't be listed.</div>
      </details>
    );
  return null;
}
