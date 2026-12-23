import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { AzureUsage, CopilotUsage, CoworkUsage, CreditPace } from "../api/types";
import { ago } from "../lib/format";
import { loadSubscriptions, SubscriptionsProgress, type Subscription, type SubscriptionsStatus } from "../lib/azure";
import { useApi } from "../lib/useApi";
import CollapsibleCard from "./CollapsibleCard";
import { GitHubTokenForm } from "./GitHubToken";
import LoadProblem from "./LoadProblem";
import { LOCALE } from "../lib/locale";

const n = (v: number | null | undefined) => (v ?? 0).toLocaleString(LOCALE);
const shortDate = (d?: string | null) =>
  d ? new Date(`${d.slice(0, 10)}T00:00:00`).toLocaleDateString(LOCALE, { day: "numeric", month: "short" }) : "";
const daysBetween = (a: string, b: string) => Math.round((Date.parse(b.slice(0, 10)) - Date.parse(a.slice(0, 10))) / 86400000);
/** The extension only reports while a Copilot page is open, so older numbers are flagged. */
const STALE_HOURS = 24;

/** One shape for both allowances. */
interface Allowance extends CreditPace {
  used: number;
  total: number;
  remaining: number;
}

function fromGitHub(u: CopilotUsage | null): Allowance | null {
  if (!u?.configured || u.used == null || u.unlimited || !u.entitlement) return null;
  return { ...u, used: u.used, total: u.entitlement, remaining: u.remaining ?? Math.max(0, u.entitlement - u.used) };
}

/** Cowork's allowance is the group's; your own use is a slice of it. */
function fromCowork(c: CoworkUsage | null): Allowance | null {
  const g = c?.reported ? c.group : undefined;
  if (!g?.limit) return null;
  return { ...c, used: g.consumed, total: g.limit, remaining: g.remaining };
}

/** The GitHub mark, so these credits aren't mistaken for Microsoft 365 Copilot (Cowork) ones. */
export function GitHubMark({ className = "h-3.5 w-3.5" }: { className?: string }) {
  return (
    <svg viewBox="0 0 16 16" aria-hidden className={`shrink-0 fill-current ${className}`}>
      <path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.013 8.013 0 0 0 16 8c0-4.42-3.58-8-8-8z" />
    </svg>
  );
}

/** The Copilot Cowork logo. */
export function CoworkMark({ className = "h-3.5 w-3.5" }: { className?: string }) {
  return <img src="/copilot-cowork.png" alt="" aria-hidden className={`shrink-0 object-contain ${className}`} />;
}

/** Allowance used, with a tick for how far through the month we are: past the tick means ahead of pace. */
/** With `mine`, the used part splits into your share (dark) and everyone else's in the group (light). */
function Bar({ a, thick = false, mine }: { a: Allowance; thick?: boolean; mine?: number }) {
  const used = Math.min(100, a.percent_used ?? (100 * a.used) / a.total);
  const me = mine != null ? Math.min(used, (100 * mine) / a.total) : null;
  const pace = a.percent_of_period;
  const fill = a.on_track === false ? "bg-amber-500" : me != null ? "bg-brand-400 dark:bg-brand-400" : "bg-brand-600 dark:bg-brand-500";
  return (
    <div
      className={`relative w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-700 ${thick ? "h-3" : "h-1.5"}`}
      role="img"
      aria-label={`${Math.round(used)}% of allowance used${me != null ? `, ${Math.round(me)}% by you` : ""}${pace != null ? `, ${Math.round(pace)}% of the month gone` : ""}`}
    >
      <div className={`relative h-full rounded-full ${fill}`} style={{ width: `${Math.max(used, me ?? 0)}%` }}>
        {me != null && <div className="absolute inset-y-0 left-0 rounded-full bg-brand-800 dark:bg-brand-200" style={{ width: `${(100 * me) / Math.max(used, me, 0.0001)}%` }} />}
      </div>
      {pace != null && (
        <div className="absolute inset-y-0 w-0.5 bg-slate-800 dark:bg-white" style={{ left: `${Math.min(100, pace)}%` }} title="Where an even pace would be today" />
      )}
    </div>
  );
}

const compact = (v: number) => (v >= 10000 ? `${(v / 1000).toFixed(v >= 100000 ? 0 : 1)}k` : n(v));

function Meter({
  icon,
  label,
  a,
  anchor,
  stale,
  mine,
  note,
}: {
  icon: ReactNode;
  label: string;
  a: Allowance;
  anchor: string;
  stale?: boolean;
  mine?: number;
  note?: string;
}) {
  const warn = a.on_track === false;
  const left = Math.max(0, Math.round((100 * a.remaining) / a.total));
  return (
    <Link to={`/token-burn#${anchor}`} className="group block space-y-1" title={`${label} credits`}>
      <div className="flex items-baseline justify-between text-xs">
        <span className="inline-flex items-center gap-1.5 font-medium text-slate-600 group-hover:text-brand-700 dark:text-slate-300 dark:group-hover:text-brand-300">
          {icon} {label}
        </span>
        <span className="tabular-nums text-slate-500 dark:text-slate-400">{left}% left</span>
      </div>
      <Bar a={a} mine={mine} />
      <div className={`text-[11px] ${warn ? "font-medium text-amber-700 dark:text-amber-400" : "text-slate-500 dark:text-slate-400"}`}>
        {warn && a.runs_out_on
          ? `Runs out ~${shortDate(a.runs_out_on)} at this pace`
          : note ?? `${n(a.remaining)} left · resets ${shortDate(a.reset_date)}`}
        {stale && <span className="text-slate-400"> · old</span>}
      </div>
    </Link>
  );
}

const isStale = (iso?: string) => !!iso && Date.now() - Date.parse(iso) > STALE_HOURS * 3600000;

/** Near its limit: on course to run out before it resets, or 10% or less left. */
const NEAR_LEFT = 0.1;
const isNear = (a: Allowance) => a.on_track === false || a.remaining / a.total <= NEAR_LEFT;

/** Compact meters for the sidebar; each appears once its numbers have arrived. Folded, only those near their limit show. */
export function CreditMeters() {
  const { data: gh } = useApi<CopilotUsage>("/api/copilot-usage", 300000);
  const { data: cw } = useApi<CoworkUsage>("/api/cowork-usage", 300000);
  const { data: az } = useApi<AzureUsage>("/api/azure-usage", 600000);
  const [open, setOpen0] = useState(() => localStorage.getItem("saw_usage_open") !== "0");
  const setOpen = (v: boolean) => (localStorage.setItem("saw_usage_open", v ? "1" : "0"), setOpen0(v));
  const z = fromAzure(az);
  const g = fromGitHub(gh);
  const c = fromCowork(cw);
  const meters = [
    g && { key: "gh", a: g, node: <Meter key="gh" icon={<GitHubMark />} label="GitHub Copilot" a={g} anchor="copilot" /> },
    c && {
      key: "cw",
      a: c,
      node: (
        <Meter
          key="cw"
          icon={<CoworkMark />}
          label="Cowork"
          a={c}
          anchor="cowork"
          stale={isStale(cw?.received_at)}
          mine={cw?.me?.consumed}
          note={cw?.me ? `You ${compact(cw.me.consumed)} · group ${compact(c.used)} of ${compact(c.total)}` : undefined}
        />
      ),
    },
    z &&
      az && {
        key: "az",
        a: z,
        node: <Meter key="az" icon={<AzureMark />} label="Azure" a={z} anchor="azure" mine={az.station} note={`${money(az, az.used)} of ${money(az, z.total)} · WorkStation ${money(az, az.station)}`} />,
      },
  ].filter(Boolean) as { key: string; a: Allowance; node: ReactNode }[];
  const near = meters.filter((m) => isNear(m.a));
  const unlimited = gh?.configured && gh.unlimited;
  if (!meters.length && !unlimited) return null;
  return (
    <div className="space-y-3">
      <button
        type="button"
        onClick={() => setOpen(!open)}
        aria-expanded={open}
        className="flex w-full items-center gap-1.5 text-left text-[11px] font-semibold uppercase tracking-wider text-slate-400 hover:text-brand-700 dark:hover:text-brand-300"
        title={open ? "Fold away: only allowances near their limit will show" : "Show all allowances"}
      >
        <svg aria-hidden viewBox="0 0 20 20" className={`h-3.5 w-3.5 shrink-0 transition-transform ${open ? "rotate-90" : ""}`} fill="currentColor">
          <path d="M7.2 4.7a1 1 0 0 1 1.4 0l4.6 4.6a1 1 0 0 1 0 1.4l-4.6 4.6a1 1 0 1 1-1.4-1.4L11.1 10 7.2 6.1a1 1 0 0 1 0-1.4z" />
        </svg>
        Usage
        {!open && (
          <span className={`ml-auto normal-case tracking-normal ${near.length ? "text-amber-700 dark:text-amber-400" : "font-normal"}`}>
            {near.length ? `${near.length} near the limit` : "all on track"}
          </span>
        )}
      </button>
      {open && unlimited && (
        <Link to="/token-burn#copilot" className="inline-flex items-center gap-1.5 text-xs text-slate-500 hover:text-brand-700 dark:text-slate-400">
          <GitHubMark /> GitHub Copilot: unlimited
        </Link>
      )}
      {(open ? meters : near).map((m) => m.node)}
    </div>
  );
}

function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div>
      <div className="eyebrow">{label}</div>
      <div className="mt-1 text-2xl font-bold tabular-nums text-slate-900 dark:text-white">{value}</div>
      {hint && <div className="text-xs muted">{hint}</div>}
    </div>
  );
}

/** Day-by-day use from running totals: the change between one day's snapshot and the next. */
const perDay = (history: { date: string; used: number }[]) =>
  history.slice(1).map((h, i) => ({ date: h.date, used: Math.max(0, h.used - history[i].used) }));

/** Every day from `from` to today, zero where nothing was used. */
type DayBar = { date: string; used: number; kind?: "worked_out" | "spread" };

function fillDays(days: DayBar[], from?: string): DayBar[] {
  if (!from) return days;
  const byDate = new Map(days.map((d) => [d.date, d]));
  const out: DayBar[] = [];
  const today = new Date().toLocaleDateString("en-CA");
  for (let d = new Date(`${from}T00:00:00`); d.toLocaleDateString("en-CA") <= today; d.setDate(d.getDate() + 1)) {
    const key = d.toLocaleDateString("en-CA");
    out.push(byDate.get(key) ?? { date: key, used: 0 });
  }
  return out;
}

/** Cowork: Microsoft's days, the days WorkStation worked out, and blocks it couldn't split spread evenly over their days. */
function coworkDays(c: CoworkUsage): DayBar[] {
  const out = new Map<string, DayBar>();
  for (const d of c.me_daily ?? []) out.set(d.date, { date: d.date, used: d.credits, kind: d.source === "worked_out" ? "worked_out" : undefined });
  for (const b of c.me_unsplit ?? []) {
    const each = b.credits / b.days;
    for (let d = new Date(`${b.from}T00:00:00`); d.toLocaleDateString("en-CA") <= b.to; d.setDate(d.getDate() + 1)) {
      const key = d.toLocaleDateString("en-CA");
      if (!out.has(key)) out.set(key, { date: key, used: Math.round(each * 100) / 100, kind: "spread" });
    }
  }
  return [...out.values()].sort((a, b) => a.date.localeCompare(b.date));
}

const HATCH = "repeating-linear-gradient(135deg, rgb(99 102 241 / 0.55) 0 3px, transparent 3px 6px)";

function Daily({ days: shown, title = "Used per day", note }: { days: DayBar[]; title?: string; note?: ReactNode }) {
  if (!shown.some((d) => d.used > 0)) return null;
  const max = Math.max(...shown.map((d) => d.used), 1);
  return (
    <div className="mt-5">
      <div className="eyebrow mb-2">{title}</div>
      <div className="flex h-20 items-end gap-1">
        {shown.map((d) => (
          <div
            key={d.date}
            className="flex flex-1 flex-col items-center gap-1"
            title={`${shortDate(d.date)}: ${d.kind === "spread" ? `about ${n(Math.round(d.used))} (an even share of a block)` : n(d.used)}${d.kind === "worked_out" ? " (worked out from your total)" : ""}`}
          >
            <div
              className={`w-full rounded-t ${d.kind === "spread" ? "border border-b-0 border-brand-400" : d.kind === "worked_out" ? "bg-brand-300 dark:bg-brand-400/60" : "bg-brand-500/80"}`}
              style={{ height: `${d.used ? Math.max(2, (d.used / max) * 64) : 0}px`, ...(d.kind === "spread" ? { backgroundImage: HATCH } : {}) }}
            />
            <span className="text-[10px] muted">{new Date(`${d.date}T00:00:00`).getDate()}</span>
          </div>
        ))}
      </div>
      {note && <div className="mt-1 text-xs muted">{note}</div>}
    </div>
  );
}

/** Numbers, bar, run-out warning and daily chart for one allowance. Pass `stats`, `mine` and `daily` to override. */
function AllowanceDetail({
  a,
  overage,
  stats,
  mine,
  legend,
  daily,
}: {
  a: Allowance;
  overage?: ReactNode;
  stats?: ReactNode;
  mine?: number;
  legend?: ReactNode;
  daily?: ReactNode;
}) {
  return (
    <>
      <div className="mt-5 grid grid-cols-[repeat(auto-fit,minmax(8.5rem,1fr))] gap-6">
        {stats ?? (
          <>
            <Stat label="Left" value={n(a.remaining)} hint={`${Math.round((100 * a.remaining) / a.total)}% of ${n(a.total)}`} />
            <Stat label="Used" value={n(a.used)} hint={a.period_start ? `since ${shortDate(a.period_start)}` : undefined} />
            <Stat label="Resets" value={shortDate(a.reset_date) || "—"} hint={a.days_left != null ? `in ${Math.ceil(a.days_left)} days` : undefined} />
            <Stat
              label="Pace"
              value={a.per_day != null ? `${n(a.per_day)}/day` : "—"}
              hint={a.projected != null ? `≈ ${n(a.projected)} by the reset` : "Needs a day of data"}
            />
          </>
        )}
      </div>
      <div className="mt-5">
        <Bar a={a} thick mine={mine} />
        <div className="mt-1 flex flex-wrap justify-between gap-x-4 text-xs muted">
          <span>{legend ?? `${Math.round(a.percent_used ?? 0)}% used`}</span>
          {a.percent_of_period != null && <span>The line is today: {Math.round(a.percent_of_period)}% through the month</span>}
        </div>
      </div>
      {a.on_track === false && a.runs_out_on && (
        <p className="mt-4 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-200">
          At this pace the allowance runs out around <strong>{shortDate(a.runs_out_on)}</strong>
          {a.reset_date && ` (${daysBetween(a.runs_out_on, a.reset_date)} days before it resets)`}.{overage}
        </p>
      )}
      {daily ?? (a.history && <Daily days={perDay(a.history)} />)}
    </>
  );
}

/** "60% left · resets 1 Nov" (or when it'll run out at this pace). */
function allowanceSummary(a: Allowance): string {
  const left = `${Math.max(0, Math.round((100 * a.remaining) / a.total))}% left`;
  if (a.on_track === false && a.runs_out_on) return `${left} · runs out ~${shortDate(a.runs_out_on)} at this pace`;
  return `${left} · resets ${shortDate(a.reset_date)}`;
}

/** Token burn card for GitHub Copilot, with a refresh. */
export function CopilotCreditsCard() {
  const { data, error, reload } = useApi<CopilotUsage>("/api/copilot-usage");
  const [busy, setBusy] = useState(false);
  const [u, setU] = useState<CopilotUsage | null>(null);
  const cur = u ?? data;
  const a = fromGitHub(cur);

  async function refresh() {
    setBusy(true);
    try {
      setU(await api.post<CopilotUsage>("/api/copilot-usage/refresh"));
    } finally {
      setBusy(false);
      reload();
    }
  }

  return (
    <CollapsibleCard
      id="copilot"
      icon={<GitHubMark className="h-4 w-4" />}
      title="GitHub Copilot credits"
      subtitle={
        cur?.configured &&
        cur.login && (
          <>
            Premium requests for <strong>{cur.login}</strong>
            {cur.orgs?.length ? ` (seat from ${cur.orgs.join(", ")})` : ""}
            {cur.checked_at && ` · checked ${ago(cur.checked_at)}`}
          </>
        )
      }
      summary={a ? allowanceSummary(a) : cur && !cur.configured ? "Not set up" : undefined}
      action={
        cur?.configured && (
          <button className="btn-secondary" onClick={refresh} disabled={busy}>
            {busy ? "Checking…" : "Check now"}
          </button>
        )
      }
    >
      {!cur ? (
        error ? <LoadProblem className="mt-3" error={error} reload={reload} /> : <p className="mt-3 text-sm muted">Loading…</p>
      ) : !cur.configured ? (
        <div className="reading mt-3 space-y-3 text-sm">
          <p className="muted">
            Not set up. Optional: if you use GitHub Copilot, connect it to see your premium requests here and in the sidebar.
          </p>
          <GitHubTokenForm onSaved={(x) => (setU(x), reload())} />
        </div>
      ) : (
        <>
          {cur.error && (
            <div className="mt-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
              {cur.error}
            </div>
          )}
          {cur.token_rejected && (
            <div className="reading mt-3">
              <GitHubTokenForm replacing onSaved={(x) => (setU(x), reload())} />
            </div>
          )}
          {cur.unlimited ? (
            <p className="mt-3 text-sm">Your premium requests are unlimited.</p>
          ) : a ? (
            <AllowanceDetail
              a={a}
              overage={
                cur.overage_permitted
                  ? " Your organisation allows requests beyond the allowance, so you won't be cut off; the extra is billed to them."
                  : " Your organisation doesn't allow requests beyond the allowance, so premium models stop until the reset."
              }
            />
          ) : (
            <p className="mt-3 text-sm muted">No numbers yet. Press Check now.</p>
          )}
        </>
      )}
    </CollapsibleCard>
  );
}

/** How to load the extension: from the desktop app's folder, or downloaded from this WorkStation, so it doesn't need the repo. */
function ExtensionSteps({ version, folder }: { version?: string | null; folder?: string | null }) {
  const link = "text-brand-700 underline dark:text-brand-300";
  const cowork = (
    <li>
      Open <a className={link} href="https://copilot.cloud.microsoft/cowork" target="_blank" rel="noreferrer">Cowork</a>. The numbers appear
      here within a minute.
    </li>
  );
  if (folder) {
    return (
      <ol className="list-decimal space-y-1 pl-5">
        <li>
          Right-click the WorkStation icon in the taskbar's notification area (under <strong>^</strong> if it's hidden) and choose{" "}
          <strong>Set up the Edge extension</strong>. It copies the extension's folder and opens Edge's Extensions page.
        </li>
        <li>
          Turn on <strong>Developer mode</strong>, choose <strong>Load unpacked</strong>, paste the folder (<code>{folder}</code>) and
          choose <strong>Select Folder</strong>. Do this in the Edge profile you use for work.
        </li>
        {cowork}
      </ol>
    );
  }
  return (
    <ol className="list-decimal space-y-1 pl-5">
      <li>
        <a className={link} href="/api/extension.zip" download>
          Download the extension
        </a>
        {version ? ` (version ${version})` : ""} and unzip it into a folder you'll keep, such as <code>Documents\WorkStation extension</code>. Edge
        loads it from there each time.
      </li>
      <li>
        In Edge, open <code>edge://extensions</code> and turn on <strong>Developer mode</strong>.
      </li>
      <li>
        Choose <strong>Load unpacked</strong> and pick that folder. Do this in the Edge profile you use for work.
      </li>
      {cowork}
    </ol>
  );
}

/** Token burn card for Microsoft 365 Copilot Cowork, fed by the Edge extension. */
/** Says where the Cowork daily figures come from, and what the blocks add up to. */
function CoworkDailyNote({ c }: { c: CoworkUsage }) {
  const worked = (c.me_daily ?? []).some((d) => d.source === "worked_out");
  const blocks = c.me_unsplit ?? [];
  if (!worked && !blocks.length) return <>As Cowork's own Usage chart shows it; recent days can lag behind your total.</>;
  return (
    <>
      Solid: Cowork's own figures.{worked && " Lighter: worked out from your running total, where Cowork has no figure."}
      {blocks.map((b) => (
        <span key={b.from}>
          {" "}
          Hatched: {n(Math.round(b.credits))} credits between {shortDate(b.from)} and {shortDate(b.to)}, shown spread evenly; WorkStation
          wasn't told about those days one by one, so how they divide isn't known.
        </span>
      ))}{" "}
      Open Cowork on days you use it for exact days.
    </>
  );
}

export function CoworkCreditsCard() {
  const { data: c, error, reload } = useApi<CoworkUsage>("/api/cowork-usage", 60000);
  const a = fromCowork(c);
  const stale = isStale(c?.received_at);
  return (
    <CollapsibleCard
      id="cowork"
      icon={<CoworkMark className="h-5 w-5" />}
      title="Copilot Cowork credits"
      subtitle={
        c?.received_at && (
          <>
            {c.group?.name ? (
              <>
                Shared allowance <strong>{c.group.name}</strong> ·{" "}
              </>
            ) : null}
            reported by the WorkStation Edge extension {ago(c.received_at)}
          </>
        )
      }
      summary={a ? `${c?.me ? `Me ${n(c.me.consumed)} · ` : ""}group ${allowanceSummary(a)}` : c ? "Not reported yet" : undefined}
    >
      {!c ? (
        error ? <LoadProblem className="mt-3" error={error} reload={reload} /> : <p className="mt-3 text-sm muted">Loading…</p>
      ) : !a ? (
        <div className="reading mt-3 space-y-2 text-sm muted">
          <p>
            Not reported yet. Cowork's credit service only answers Microsoft's own apps, so WorkStation can't ask for it. A small Edge
            extension asks from inside the Copilot page, the same way Cowork's own Usage details does, and sends just the numbers
            here.
          </p>
          <ExtensionSteps version={c.extension_latest} folder={c.extension_folder} />
        </div>
      ) : (
        <>
          {c?.extension_outdated && (
            <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-800 dark:border-amber-800/60 dark:bg-amber-900/20 dark:text-amber-200">
              A newer Edge extension is available ({c.extension_latest}; you have {c.extension_version ?? "an earlier one"}).{" "}
              {c.extension_folder ? (
                <>
                  If you loaded it from <code>{c.extension_folder}</code>, it's already there: restart Edge, or choose <strong>Reload</strong> on
                  it in <code>edge://extensions</code>. Otherwise use <strong>Set up the Edge extension</strong> in the tray menu.
                </>
              ) : (
                <>
                  <a className="underline" href="/api/extension.zip" download>
                    Download it
                  </a>
                  , unzip it over the folder you loaded it from, then choose <strong>Reload</strong> on it in <code>edge://extensions</code>.
                </>
              )}
            </div>
          )}
          {stale && (
            <div className="mt-3 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-600 dark:border-slate-700 dark:bg-slate-900/40 dark:text-slate-300">
              These numbers are from {ago(c?.received_at ?? null)}. They update whenever you have Copilot open in Edge.
            </div>
          )}
          {c?.me ? (
            <AllowanceDetail
              a={a}
              mine={c.me.consumed}
              stats={
                <>
                  <Stat label="Me" value={n(c.me.consumed)} hint={`${Math.round(c.me_share ?? 0)}% of the group's use${c.me.limit ? ` · cap ${n(c.me.limit)}` : ""}`} />
                  <Stat label="Group used" value={n(a.used)} hint={`of ${n(a.total)} since ${shortDate(a.period_start)}`} />
                  <Stat label="Group left" value={n(a.remaining)} hint={`${Math.round((100 * a.remaining) / a.total)}% · resets ${shortDate(a.reset_date)}`} />
                  <Stat
                    label="Group pace"
                    value={a.per_day != null ? `${n(a.per_day)}/day` : "—"}
                    hint={a.projected != null ? `≈ ${n(a.projected)} by the reset` : "Needs a day of data"}
                  />
                </>
              }
              legend={
                <span className="inline-flex items-center gap-3">
                  <span className="inline-flex items-center gap-1">
                    <span className="h-2 w-2 rounded-full bg-brand-800 dark:bg-brand-200" /> Me
                  </span>
                  <span className="inline-flex items-center gap-1">
                    <span className="h-2 w-2 rounded-full bg-brand-400" /> Rest of the group
                  </span>
                  <span>{Math.round(a.percent_used ?? 0)}% used</span>
                </span>
              }
              daily={
                <Daily
                  title="My credits per day"
                  days={fillDays(coworkDays(c), a.period_start)}
                  note={<CoworkDailyNote c={c} />}
                />
              }
            />
          ) : (
            <>
              <p className="mt-3 text-sm muted">
                Only the group total so far. Your own share arrives the next time Cowork is open in Edge with the extension loaded.
              </p>
              <AllowanceDetail a={a} />
            </>
          )}
          <p className="mt-3 text-xs muted">
            Edge extension {c?.extension_version ?? "(version not reported)"} ·{" "}
            {c?.extension_folder ? (
              <>
                for another Edge profile, use <strong>Set up the Edge extension</strong> in the tray menu
              </>
            ) : (
              <>
                <a className="underline" href="/api/extension.zip" download>
                  download {c?.extension_latest ? `version ${c.extension_latest}` : "it"}
                </a>{" "}
                to set it up in another Edge profile
              </>
            )}
          </p>
        </>
      )}
    </CollapsibleCard>
  );
}

function fromAzure(u: AzureUsage | null): Allowance | null {
  if (!u?.total || u.used == null) return null;
  return { ...u, used: u.used, total: u.total, remaining: u.remaining ?? Math.max(0, u.total - u.used) };
}

/** "A$69.15", "£12.40", "US$5.00": the currency's own symbol (US$ and A$ spelt out, so they can't be mixed up). */
const money = (u: AzureUsage, v?: number | null) => {
  const value = v ?? 0;
  const digits = value < 100 ? 2 : 0;
  const amount = value.toLocaleString(LOCALE, { minimumFractionDigits: digits, maximumFractionDigits: digits });
  if (!u.currency) return amount;
  let symbol = u.currency === "USD" ? "US$" : u.currency;
  try {
    if (u.currency !== "USD")
      symbol = new Intl.NumberFormat("en-US", { style: "currency", currency: u.currency }).formatToParts(0).find((x) => x.type === "currency")?.value ?? u.currency;
  } catch {
    // An unknown code: show it as it is.
  }
  return /^[A-Z]{3}$/.test(symbol) ? `${amount} ${symbol}` : `${symbol}${amount}`;
};

/** The Azure logo's "A", in Azure blue. */
export function AzureMark({ className = "h-3.5 w-3.5" }: { className?: string }) {
  return (
    <svg viewBox="0 0 18 18" aria-hidden className={`shrink-0 ${className}`}>
      <path fill="#0078D4" d="M6.1.9h5.2L5.9 17H1.2a.8.8 0 0 1-.8-1.1L5.3 1.5A.8.8 0 0 1 6.1.9z" />
      <path fill="#50E6FF" d="M13.7 11.7H5.4a.4.4 0 0 0-.3.7l5.3 4.6H17z" />
      <path fill="#0078D4" opacity=".8" d="M11.3.9 17 17h-6.5L6.1.9z" />
    </svg>
  );
}

/** Token burn: this month's Azure cost in WorkStation's subscription against its monthly credit. */
export function AzureUsageCard() {
  const { data, error, reload } = useApi<AzureUsage>("/api/azure-usage");
  const [u, setU] = useState<AzureUsage | null>(null);
  const [busy, setBusy] = useState(false);
  const [subs, setSubs] = useState<Subscription[] | null>(null);
  const [subsStatus, setSubsStatus] = useState<SubscriptionsStatus | null>(null);
  const [credit, setCredit] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const cur = u ?? data;
  const a = cur ? fromAzure(cur) : null;

  async function run(fn: () => Promise<AzureUsage>) {
    setBusy(true);
    setErr(null);
    try {
      setU(await fn());
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
      reload();
    }
  }
  async function signIn() {
    setBusy(true);
    try {
      await api.post("/api/setup/azure/signin");
      for (let i = 0; i < 100; i++) {
        await new Promise((r) => setTimeout(r, 3000));
        const s = await api.get<{ azure: { signin: string; error?: string } }>("/api/setup");
        if (s.azure.signin === "done") break;
        if (s.azure.signin === "error") throw new Error(s.azure.error || "Sign-in didn't complete");
      }
      await loadSubs();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
      reload();
    }
  }
  async function loadSubs() {
    if (subsStatus?.status === "running") return;
    try {
      setSubs((await loadSubscriptions(setSubsStatus)).subscriptions ?? []);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  }

  const station = new Set(cur?.station_groups ?? []);
  return (
    <CollapsibleCard
      id="azure"
      icon={<AzureMark className="h-4 w-4" />}
      title="Azure usage"
      subtitle={
        cur?.subscription_name ? (
          <>
            This month in <strong>{cur.subscription_name}</strong>
            {cur.fetched_at && ` · checked ${ago(cur.fetched_at)}`}
          </>
        ) : (
          "What your Azure subscription is costing this month, against its monthly credit"
        )
      }
      summary={
        a && cur
          ? `${money(cur, cur.used)} of ${money(cur, a.total)} · forecast ${money(cur, cur.forecast)} by the end of the month`
          : cur && !cur.signed_in
            ? "Not signed in to Azure"
            : undefined
      }
      action={
        cur?.signed_in &&
        cur.subscription && (
          <button className="btn-secondary" onClick={() => run(() => api.post<AzureUsage>("/api/azure-usage/refresh"))} disabled={busy}>
            {busy ? "Checking…" : "Check now"}
          </button>
        )
      }
    >
      <div className="space-y-4 text-sm">
        {err && <p className="text-red-600 dark:text-red-400">{err}</p>}
        {cur?.error && <p className="text-amber-700 dark:text-amber-400">Azure said: {cur.error}</p>}
        {!cur ? (
          error ? <LoadProblem error={error} reload={reload} /> : <p className="muted">Loading…</p>
        ) : !cur.signed_in ? (
          <div className="space-y-2">
            <p className="muted">WorkStation uses your own Azure sign-in (the one from setup) to read costs. It only reads; it can't change anything.</p>
            <button className="btn-primary" onClick={signIn} disabled={busy}>
              {busy ? "Waiting for the browser…" : "Sign in to Azure"}
            </button>
          </div>
        ) : !cur.subscription || subs || subsStatus?.status === "running" ? (
          <div className="flex flex-wrap items-center gap-2">
            <span className="muted">Subscription</span>
            {subs ? (
              <select className="input w-auto" value={cur.subscription ?? ""} onChange={(e) => run(() => api.put<AzureUsage>("/api/azure-usage", { subscription: e.target.value }))}>
                <option value="">Choose…</option>
                {subs.map((x) => (
                  <option key={x.id} value={x.id}>
                    {x.name}
                  </option>
                ))}
              </select>
            ) : subsStatus?.status === "running" ? (
              <SubscriptionsProgress s={subsStatus} />
            ) : (
              <button className="btn-secondary" onClick={loadSubs}>
                Choose the subscription WorkStation runs in
              </button>
            )}
            {subs && <SubscriptionsProgress s={subsStatus} />}
          </div>
        ) : null}

        {a && cur && (
          <>
            <Bar a={a} thick mine={cur.station} />
            <div className="grid grid-cols-[repeat(auto-fit,minmax(8.5rem,1fr))] gap-3">
              <Stat label="Spent so far" value={money(cur, cur.used)} hint={`of ${money(cur, a.total)} credit`} />
              <Stat label="Forecast" value={money(cur, cur.forecast)} hint={a.on_track === false ? "over the credit" : "by the end of the month"} />
              <Stat label="WorkStation" value={money(cur, cur.station)} hint="its proxy and AI model" />
              <Stat label="Everything else" value={money(cur, cur.other)} hint="other resource groups" />
            </div>
            {a.on_track === false && (
              <p className="font-medium text-amber-700 dark:text-amber-400">
                At this pace the subscription goes over its credit{a.runs_out_on ? ` around ${shortDate(a.runs_out_on)}` : ""}. Azure then turns it off until{" "}
                {shortDate(cur.reset_date)}, and WorkStation stops collecting.
                {cur.groups?.find((g) => !station.has(g.name.toLowerCase()) && g.cost > 0) &&
                  ` The biggest cost outside WorkStation is ${cur.groups.find((g) => !station.has(g.name.toLowerCase()) && g.cost > 0)!.name}.`}
              </p>
            )}
          </>
        )}

        {cur?.groups && cur.groups.length > 0 && (
          <table className="w-full max-w-lg text-sm">
            <thead>
              <tr className="text-left text-xs uppercase tracking-wider text-slate-400">
                <th className="py-1 font-semibold">Resource group</th>
                <th className="py-1 text-right font-semibold">This month</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-700/40">
              {cur.groups.filter((g) => g.cost >= 0.01).map((g) => (
                <tr key={g.name}>
                  <td className="py-1">
                    {g.name}
                    {station.has(g.name.toLowerCase()) && <span className="ml-2 rounded-full bg-brand-100 px-2 py-0.5 text-xs text-brand-800 dark:bg-brand-900/50 dark:text-brand-200">WorkStation</span>}
                  </td>
                  <td className="py-1 text-right tabular-nums">{money(cur, g.cost)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}

        {cur?.signed_in && cur.subscription && (
          <form
            className="flex flex-wrap items-center gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              run(() => api.put<AzureUsage>("/api/azure-usage", { credit: Number(credit) || 0 }));
            }}
          >
            <span className="muted">Monthly credit</span>
            <input className="input w-28" inputMode="decimal" value={credit} onChange={(e) => setCredit(e.target.value)} placeholder={a ? String(a.total) : "e.g. 80"} aria-label="Monthly credit" />
            <button className="btn-secondary" disabled={busy}>
              Save
            </button>
            <span className="text-xs muted">
              {cur.credit_set ? "Set here." : cur.budget ? `From your Azure budget "${cur.budget.name}".` : "No Azure budget found; enter your credit (a Visual Studio subscription's is in my.visualstudio.com)."}
              {cur.credit_set && cur.budget ? " Clear it (0) to use your Azure budget's amount." : ""}
            </span>
            {subs === null && subsStatus?.status !== "running" && (
              <button type="button" className="text-xs text-brand-700 hover:underline dark:text-brand-300" onClick={loadSubs}>
                Change subscription
              </button>
            )}
          </form>
        )}
        <p className="text-xs muted">Checked every 6 hours. Azure's cost figures run up to a day behind.</p>
      </div>
    </CollapsibleCard>
  );
}