/** The daily usage summary (#155): what Settings → Privacy and About show. */
export type UsageSummary = {
  installation_id?: string;
  id?: string;
  day: string;
  ver: string;
  dist: string;
  os: string;
  open: boolean;
  weekday: boolean;
  mins: string;
  days7: number;
  pages: Record<string, number>;
  feat: Record<string, number>;
  runs: Record<string, number>;
  model: string;
  ai: string;
  [k: string]: unknown;
};

export type TelemetryInfo = {
  enabled: boolean;
  identity_error?: string | null;
  source: "env" | "saved" | "installer" | null;
  url: string;
  last: { at: string; summary: UsageSummary } | null;
  next: UsageSummary | null;
  next_goes: boolean;
};

/** Exactly what's (or would be) sent, field by field: its name in the summary, then its value. */
export function SummaryData({ summary }: { summary: UsageSummary }) {
  const show = (v: unknown) =>
    v && typeof v === "object"
      ? Object.entries(v as Record<string, unknown>)
          .map(([k, n]) => `${k} ${n}`)
          .join(" · ") || "none"
      : JSON.stringify(v);
  return (
    <dl className="mt-2 grid grid-cols-[max-content_minmax(0,1fr)] gap-x-4 gap-y-1 rounded-lg bg-slate-50 p-3 font-mono text-xs dark:bg-slate-900/60">
      {Object.entries(summary).map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="muted">{k === "installation_id" ? "Installation ID" : k === "id" ? "Daily report ID" : k}</dt>
          <dd className="break-words">{show(v)}</dd>
        </div>
      ))}
    </dl>
  );
}
