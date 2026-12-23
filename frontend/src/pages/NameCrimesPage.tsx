import { Fragment, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  LabelList,
  Legend,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api } from "../api/client";
import type { AuthorClass, Crime, CrimeOffender, CrimeSource, CrimeSummary, RescanResult } from "../api/crimeTypes";
import ChartCard from "../components/ChartCard";
import ChartTooltip from "../components/ChartTooltip";
import { useChartTheme } from "../components/chartTheme";
import EmptyState from "../components/EmptyState";
import HistoryBackfill from "../components/HistoryBackfill";
import KpiCard from "../components/KpiCard";
import LoadProblem from "../components/LoadProblem";
import SourceIcon from "../components/SourceIcon";
import { useDrawer } from "../components/ThreadDrawer";
import { ago, dateTime } from "../lib/format";
import { useApi } from "../lib/useApi";
import { LOCALE } from "../lib/locale";

const SITE = "https://www.letmecorrectthatforyou.com";
const PERIODS = [30, 90, 365] as const;
const CLASS_ORDER: AuthorClass[] = ["customer", "partner", "internal", "microsoft", "unknown"];

// Chart/legend wording. Pills use the shorter CLASS_PILL text.
const CLASS_LABEL: Record<AuthorClass, string> = {
  customer: "Customer",
  partner: "Partner",
  internal: "Internal",
  microsoft: "Microsoft (the irony)",
  unknown: "Unknown",
};
const CLASS_PILL: Record<AuthorClass, string> = {
  customer: "Customer",
  partner: "Partner",
  internal: "Internal",
  microsoft: "Microsoft",
  unknown: "Unknown",
};
// Shape + word, never colour alone.
const CLASS_SHAPE: Record<AuthorClass, string> = {
  customer: "◆",
  partner: "▲",
  internal: "●",
  microsoft: "■",
  unknown: "?",
};
const CLASS_PILL_STYLE: Record<AuthorClass, string> = {
  customer: "bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300",
  partner: "bg-sky-100 text-sky-800 dark:bg-sky-900/40 dark:text-sky-300",
  internal: "bg-brand-100 text-brand-800 dark:bg-brand-900/50 dark:text-brand-200",
  microsoft: "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-300",
  unknown: "bg-slate-100 text-slate-600 dark:bg-slate-700 dark:text-slate-300",
};

const SOURCE_NAME: Record<CrimeSource, string> = {
  mail: "Email",
  chat: "Teams",
  engage: "Viva Engage",
  recap: "Meeting recap",
  event: "Calendar",
  file: "File",
};

const MEDALS = ["🥇", "🥈", "🥉"];

function ClassPill({ cls }: { cls: AuthorClass }) {
  const c = CLASS_ORDER.includes(cls) ? cls : "unknown";
  return (
    <span
      className={`inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium ${CLASS_PILL_STYLE[c]}`}
    >
      <span aria-hidden>{CLASS_SHAPE[c]}</span>
      {CLASS_PILL[c]}
    </span>
  );
}

function CrimeSourceIcon({ source, className = "h-4 w-4" }: { source: CrimeSource; className?: string }) {
  if (source === "mail" || source === "chat" || source === "engage" || source === "recap") {
    return <SourceIcon source={source} className={className} />;
  }
  const label = SOURCE_NAME[source] ?? source;
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={2}
      strokeLinecap="round"
      strokeLinejoin="round"
      className={`inline-block shrink-0 ${
        source === "event" ? "text-amber-600 dark:text-amber-400" : "text-slate-600 dark:text-slate-300"
      } ${className}`}
      role="img"
      aria-label={label}
    >
      <title>{label}</title>
      {source === "event" ? (
        <>
          <rect x="3" y="5" width="18" height="16" rx="2" />
          <path d="M3 10h18M8 3v4M16 3v4" />
        </>
      ) : (
        <>
          <path d="M14 3H6v18h12V7z" />
          <path d="M14 3v4h4" />
        </>
      )}
    </svg>
  );
}

/** The wrong spelling, struck through. */
function Wrong({ children }: { children: ReactNode }) {
  return (
    <s className="text-red-700 decoration-red-500 decoration-2 dark:text-red-300 dark:decoration-red-400">
      {children}
    </s>
  );
}

function Correction({ variant, product }: { variant: string; product: string }) {
  return (
    <span className="whitespace-nowrap">
      <Wrong>{variant}</Wrong> <span aria-label="should be">→</span>{" "}
      <strong className="font-semibold text-slate-900 dark:text-white">{product}</strong>
    </span>
  );
}

/** Splits the snippet into plain text + <mark> nodes around every case-insensitive match of the variant. */
function Highlighted({ text, variant }: { text: string; variant: string }) {
  const nodes: ReactNode[] = [];
  if (variant) {
    const hay = text.toLowerCase();
    const needle = variant.toLowerCase();
    let from = 0;
    let at = hay.indexOf(needle, from);
    while (at !== -1) {
      if (at > from) nodes.push(text.slice(from, at));
      nodes.push(
        <mark
          key={at}
          className="rounded bg-red-100 px-0.5 text-red-800 line-through decoration-red-500 decoration-2 dark:bg-red-900/40 dark:text-red-200 dark:decoration-red-400"
        >
          {text.slice(at, at + needle.length)}
        </mark>,
      );
      from = at + needle.length;
      at = hay.indexOf(needle, from);
    }
    if (from < text.length) nodes.push(text.slice(from));
  } else {
    nodes.push(text);
  }
  return (
    <>
      {nodes.map((n, i) => (
        <Fragment key={i}>{n}</Fragment>
      ))}
    </>
  );
}

function Spinner() {
  return (
    <span
      className="inline-block h-4 w-4 animate-spin rounded-full border-2 border-current border-r-transparent"
      aria-hidden
    />
  );
}

async function copyText(text: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    document.execCommand("copy");
    ta.remove();
  }
}

function weekLabel(week: string): string {
  return new Date(`${week}T00:00:00`).toLocaleDateString(LOCALE, { day: "numeric", month: "short" });
}

function qs(params: Record<string, string | number | null | undefined>): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== null && v !== undefined && v !== "") p.set(k, String(v));
  return p.toString();
}

function Charts({ summary }: { summary: CrimeSummary }) {
  const t = useChartTheme();
  const products = summary.by_product.slice(0, 10);
  const classes = CLASS_ORDER.map((c) => ({
    cls: c,
    name: CLASS_LABEL[c],
    value: summary.by_class.find((b) => b.author_class === c)?.count ?? 0,
  })).filter((c) => c.value > 0);
  const classTotal = classes.reduce((n, c) => n + c.value, 0);
  const weekClasses = CLASS_ORDER.filter((c) => summary.by_week.some((w) => (w[c] ?? 0) > 0));
  const weeks = summary.by_week.map((w) => ({ ...w, label: weekLabel(w.week) }));
  const sources = summary.by_source.map((s) => ({ name: SOURCE_NAME[s.source] ?? s.source, count: s.count }));
  const tick = { fill: t.axis, fontSize: 12 };

  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <ChartCard title="Most abused products" subtitle="Top 10 products by number of offences">
        {products.length ? (
          <ResponsiveContainer width="100%" height={Math.max(160, products.length * 32 + 30)}>
            <BarChart data={products} layout="vertical" margin={{ top: 0, right: 36, bottom: 0, left: 0 }}>
              <CartesianGrid horizontal={false} stroke={t.grid} />
              <XAxis type="number" allowDecimals={false} tick={tick} stroke={t.grid} />
              <YAxis
                type="category"
                dataKey="product"
                width={150}
                tick={tick}
                stroke={t.grid}
                interval={0}
              />
              <Tooltip content={<ChartTooltip />} cursor={{ fill: t.cursor }} />
              <Bar dataKey="count" name="Offences" fill={t.bar} radius={[0, 4, 4, 0]} isAnimationActive={false}>
                <LabelList dataKey="count" position="right" fill={t.axis} fontSize={12} />
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        ) : (
          <EmptyState>No products to chart.</EmptyState>
        )}
      </ChartCard>

      <ChartCard title="Who did it" subtitle="Offences by who wrote them">
        {classes.length ? (
          <div className="flex flex-col items-center gap-4 sm:flex-row">
            <div className="h-56 w-full sm:w-1/2">
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie
                    data={classes}
                    dataKey="value"
                    nameKey="name"
                    innerRadius="55%"
                    outerRadius="85%"
                    paddingAngle={2}
                    stroke={t.surface}
                    isAnimationActive={false}
                  >
                    {classes.map((c) => (
                      <Cell key={c.cls} fill={t.classes[c.cls]} />
                    ))}
                  </Pie>
                  <Tooltip content={<ChartTooltip />} />
                </PieChart>
              </ResponsiveContainer>
            </div>
            <ul className="w-full space-y-1.5 text-sm sm:w-1/2">
              {classes.map((c) => (
                <li key={c.cls} className="flex items-center gap-2">
                  <span
                    className="inline-flex h-4 w-4 items-center justify-center text-sm leading-none"
                    style={{ color: t.classes[c.cls] }}
                    aria-hidden
                  >
                    {CLASS_SHAPE[c.cls]}
                  </span>
                  <span className="text-slate-700 dark:text-slate-200">{c.name}</span>
                  <span className="ml-auto font-semibold tabular-nums text-slate-900 dark:text-white">{c.value}</span>
                  <span className="w-10 text-right text-xs tabular-nums muted">
                    {Math.round((c.value / classTotal) * 100)}%
                  </span>
                </li>
              ))}
            </ul>
          </div>
        ) : (
          <EmptyState>No offenders to chart.</EmptyState>
        )}
      </ChartCard>

      <ChartCard title="Crime wave" subtitle="Offences per week, by who wrote them">
        {weeks.length ? (
          <ResponsiveContainer width="100%" height={260}>
            <BarChart data={weeks} margin={{ top: 4, right: 8, bottom: 0, left: -16 }}>
              <CartesianGrid vertical={false} stroke={t.grid} />
              <XAxis dataKey="label" tick={tick} stroke={t.grid} minTickGap={12} />
              <YAxis allowDecimals={false} tick={tick} stroke={t.grid} />
              <Tooltip content={<ChartTooltip />} cursor={{ fill: t.cursor }} />
              <Legend
                iconType="square"
                wrapperStyle={{ fontSize: 12 }}
                formatter={(v: string) => <span style={{ color: t.axis }}>{v}</span>}
              />
              {weekClasses.map((c, i) => (
                <Bar
                  key={c}
                  dataKey={c}
                  name={CLASS_LABEL[c]}
                  stackId="week"
                  fill={t.classes[c]}
                  radius={i === weekClasses.length - 1 ? [3, 3, 0, 0] : undefined}
                  isAnimationActive={false}
                />
              ))}
            </BarChart>
          </ResponsiveContainer>
        ) : (
          <EmptyState>No weekly data yet.</EmptyState>
        )}
      </ChartCard>

      <ChartCard title="Scene of the crime" subtitle="Where the offences turned up">
        {sources.length ? (
          <ResponsiveContainer width="100%" height={260}>
            <BarChart data={sources} margin={{ top: 16, right: 8, bottom: 0, left: -16 }}>
              <CartesianGrid vertical={false} stroke={t.grid} />
              <XAxis dataKey="name" tick={tick} stroke={t.grid} interval={0} />
              <YAxis allowDecimals={false} tick={tick} stroke={t.grid} />
              <Tooltip content={<ChartTooltip />} cursor={{ fill: t.cursor }} />
              <Bar dataKey="count" name="Offences" fill={t.barAlt} radius={[4, 4, 0, 0]} isAnimationActive={false}>
                <LabelList dataKey="count" position="top" fill={t.axis} fontSize={12} />
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        ) : (
          <EmptyState>No sources to chart.</EmptyState>
        )}
      </ChartCard>
    </div>
  );
}

/** Long lists scroll inside their card instead of stretching the page. */
const SCROLL = "overflow-y-auto overscroll-contain";

function MostWanted({
  rows,
  selected,
  onPick,
}: {
  rows: CrimeOffender[];
  selected: string;
  onPick: (o: CrimeOffender) => void;
}) {
  return (
    <section className="card overflow-hidden" aria-labelledby="most-wanted">
      <div className="px-4 pt-4">
        <h2 id="most-wanted" className="text-base font-semibold text-slate-900 dark:text-slate-100">
          Most wanted
        </h2>
        <p className="mt-0.5 text-xs muted">Select someone to see their rap sheet below.</p>
      </div>
      {rows.length ? (
        <div className={`mt-3 overflow-x-auto ${SCROLL} max-h-[26rem]`}>
          <table className="w-full text-sm">
            <thead className="sticky top-0 z-10 border-b border-slate-200 bg-white text-left shadow-[0_1px_0_rgb(226_232_240)] dark:border-slate-700 dark:bg-slate-800 dark:shadow-[0_1px_0_rgb(51_65_85)]">
              <tr className="eyebrow whitespace-nowrap">
                <th className="px-4 py-2 font-medium">Rank</th>
                <th className="px-4 py-2 font-medium">Offender</th>
                <th className="px-4 py-2 font-medium">Type</th>
                <th className="px-4 py-2 text-right font-medium" title="Each wrong spelling counts once per message">
                  Offences
                </th>
                <th className="px-4 py-2 font-medium">Crimes</th>
                <th className="px-4 py-2 font-medium">Last offence</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-700/60">
              {rows.map((o, i) => {
                const active = !!o.email && o.email === selected;
                return (
                  <tr
                    key={`${o.email ?? o.name}-${i}`}
                    onClick={() => o.email && onPick(o)}
                    className={`${o.email ? "cursor-pointer" : ""} ${
                      active
                        ? "bg-brand-50 dark:bg-brand-950/60"
                        : "hover:bg-slate-50 dark:hover:bg-slate-700/40"
                    }`}
                  >
                    <td className="px-4 py-2.5 text-lg tabular-nums">
                      {i < 3 ? (
                        <span role="img" aria-label={`Rank ${i + 1}`}>
                          {MEDALS[i]}
                        </span>
                      ) : (
                        <span className="text-sm muted">{i + 1}</span>
                      )}
                    </td>
                    <td className="px-4 py-2.5">
                      {o.email ? (
                        <button
                          className="whitespace-nowrap text-left font-medium text-slate-900 hover:text-brand-700 hover:underline dark:text-slate-100 dark:hover:text-brand-300"
                          onClick={(e) => {
                            e.stopPropagation();
                            onPick(o);
                          }}
                          aria-pressed={active}
                          aria-label={`Show crimes by ${o.name}`}
                        >
                          {o.name}
                        </button>
                      ) : (
                        <span className="whitespace-nowrap font-medium text-slate-900 dark:text-slate-100">{o.name}</span>
                      )}
                      {o.domain && <div className="text-xs muted">{o.domain}</div>}
                    </td>
                    <td className="px-4 py-2.5">
                      <ClassPill cls={o.author_class} />
                    </td>
                    <td
                      className="px-4 py-2.5 text-right font-semibold tabular-nums text-slate-900 dark:text-white"
                      title={`${o.count} offence${o.count === 1 ? "" : "s"} in ${o.messages} message${o.messages === 1 ? "" : "s"} (${o.mentions} mention${o.mentions === 1 ? "" : "s"} in all)`}
                    >
                      {o.count}
                    </td>
                    <td className="px-4 py-2.5">
                      <div className="flex flex-wrap gap-x-3 gap-y-1">
                        {o.crimes.slice(0, 3).map((x) => (
                          <span key={`${x.product}-${x.variant}`} className="whitespace-nowrap">
                            <Correction variant={x.variant} product={x.product} />
                            <span className="ml-1 text-xs muted">×{x.count}</span>
                          </span>
                        ))}
                        {o.crimes.length > 3 && <span className="text-xs muted">+{o.crimes.length - 3} more</span>}
                      </div>
                    </td>
                    <td className="whitespace-nowrap px-4 py-2.5 muted" title={dateTime(o.last_ts)}>
                      {ago(o.last_ts)}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="p-4">
          <EmptyState>Nobody on the list. Suspiciously clean.</EmptyState>
        </div>
      )}
    </section>
  );
}

function HallOfShame({ summary, onPick }: { summary: CrimeSummary; onPick: (product: string) => void }) {
  const items = summary.by_product.filter((p) => p.variants.length);
  return (
    <section className="card p-4" aria-labelledby="hall-of-shame">
      <h2 id="hall-of-shame" className="text-base font-semibold text-slate-900 dark:text-slate-100">
        Variants hall of shame
      </h2>
      <p className="mt-0.5 text-xs muted">Every creative way people have found to get it wrong.</p>
      {items.length ? (
        <ul className={`mt-3 space-y-3 pr-1 ${SCROLL} max-h-[26rem]`}>
          {items.map((p) => (
            <li key={p.product}>
              <button
                className="text-sm font-semibold text-slate-900 hover:text-brand-700 hover:underline dark:text-slate-100 dark:hover:text-brand-300"
                onClick={() => onPick(p.product)}
                aria-label={`Show offences against ${p.product}`}
              >
                {p.product}
              </button>{" "}
              <span className="text-xs muted">({p.count})</span>
              <div className="mt-1 flex flex-wrap gap-1.5">
                {p.variants.map((v) => (
                  <span
                    key={v.variant}
                    className="inline-flex items-center gap-1 rounded-full border border-red-200 bg-red-50 px-2 py-0.5 text-xs dark:border-red-900/60 dark:bg-red-950/40"
                  >
                    <Wrong>{v.variant}</Wrong>
                    <span className="tabular-nums text-slate-600 dark:text-slate-300">×{v.count}</span>
                  </span>
                ))}
              </div>
            </li>
          ))}
        </ul>
      ) : (
        <div className="mt-3">
          <EmptyState>No variants yet.</EmptyState>
        </div>
      )}
    </section>
  );
}

function CrimeItem({ c }: { c: Crime }) {
  const { open } = useDrawer();
  const [copied, setCopied] = useState(false);
  const timer = useRef<number>();
  useEffect(() => () => window.clearTimeout(timer.current), []);
  const canOpen = !!c.thread_key || !!c.web_url;
  const who = c.author_name || c.author_email || "Someone";

  const onOpen = () => {
    if (c.thread_key) open(c.thread_key);
    else if (c.web_url) window.open(c.web_url, "_blank", "noopener,noreferrer");
  };
  const onCopy = async () => {
    await copyText(c.correction_url);
    setCopied(true);
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setCopied(false), 1800);
  };

  return (
    <li className="py-3">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        <div className="text-sm">
          <Correction variant={c.variant} product={c.product} />
          {c.times > 1 && <span className="ml-1.5 text-xs muted">×{c.times} in this message</span>}
        </div>
        <div className="flex shrink-0 gap-1.5">
          <button
            className="rounded border border-slate-300 px-2 py-0.5 text-xs text-slate-700 hover:bg-slate-100 disabled:opacity-50 dark:border-slate-600 dark:text-slate-200 dark:hover:bg-slate-700"
            onClick={onOpen}
            disabled={!canOpen}
            aria-label={`Open the ${SOURCE_NAME[c.source] ?? "item"} where ${who} wrote ${c.variant}`}
          >
            Open{!c.thread_key && c.web_url ? " ↗" : ""}
          </button>
          <button
            className="min-w-[9.5rem] rounded border border-slate-300 px-2 py-0.5 text-xs text-slate-700 hover:bg-slate-100 dark:border-slate-600 dark:text-slate-200 dark:hover:bg-slate-700"
            onClick={onCopy}
            aria-label={`Copy correction link for ${c.product}`}
          >
            <span aria-live="polite">{copied ? "✓ Copied" : "Copy correction link"}</span>
          </button>
        </div>
      </div>
      {c.snippet && (
        <p className="mt-1 text-sm text-slate-700 dark:text-slate-300">
          “<Highlighted text={c.snippet} variant={c.variant} />”
        </p>
      )}
      <div className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs muted">
        <CrimeSourceIcon source={c.source} className="h-3.5 w-3.5" />
        <span className="font-medium text-slate-700 dark:text-slate-200">{who}</span>
        <ClassPill cls={c.author_class} />
        {c.project && (
          <>
            <span aria-hidden>·</span>
            <span>{c.project}</span>
          </>
        )}
        <span aria-hidden>·</span>
        <span title={dateTime(c.ts)}>{ago(c.ts)}</span>
      </div>
    </li>
  );
}

export default function NameCrimesPage() {
  const [days, setDays] = useState<number>(90);
  const [product, setProduct] = useState("");
  const [cls, setCls] = useState<"" | AuthorClass>("");
  const [person, setPerson] = useState<{ email: string; name: string } | null>(null);
  const [rescanning, setRescanning] = useState(false);
  const [rescanMsg, setRescanMsg] = useState<string | null>(null);
  const feedRef = useRef<HTMLElement>(null);

  const summary = useApi<CrimeSummary>(`/api/crimes/summary?${qs({ days })}`);
  const offenders = useApi<CrimeOffender[]>(`/api/crimes/offenders?${qs({ days, limit: 20 })}`);
  const feed = useApi<Crime[]>(
    `/api/crimes?${qs({ days, product, author_class: cls, email: person?.email, limit: 100 })}`,
  );

  const s = summary.data;
  const productOptions = useMemo(() => (s?.by_product ?? []).map((p) => p.product), [s]);
  const { reload: reloadSummary } = summary;
  const { reload: reloadOffenders } = offenders;
  const { reload: reloadFeed } = feed;
  const reloadAll = useCallback(() => Promise.all([reloadSummary(), reloadOffenders(), reloadFeed()]), [reloadSummary, reloadOffenders, reloadFeed]);

  const rescan = async () => {
    setRescanning(true);
    setRescanMsg(null);
    try {
      const r = await api.post<RescanResult>("/api/crimes/rescan");
      await Promise.all([summary.reload(), offenders.reload(), feed.reload()]);
      setRescanMsg(
        `✓ Rescan finished: checked ${r.scanned?.item ?? 0} messages, ${r.scanned?.event ?? 0} meetings and ${r.scanned?.file ?? 0} files against ${r.terms ?? 0} products. ` +
          `${r.total ?? 0} crimes on record.`,
      );
    } catch (e) {
      setRescanMsg(`Rescan failed: ${(e as Error).message}`);
    } finally {
      setRescanning(false);
    }
  };

  const focusFeed = () => feedRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });

  const rescanButton = (
    <button
      className="btn-primary inline-flex items-center gap-2"
      onClick={rescan}
      disabled={rescanning}
      title="Re-check everything already collected against the latest dictionary. It doesn't fetch older mail or chats."
    >
      {rescanning && <Spinner />}
      {rescanning ? "Rescanning…" : "Run rescan"}
    </button>
  );

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="min-w-0 flex-1">
          <h1 className="text-2xl font-bold">Name crimes</h1>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
            Product names written wrong in my email, chats, meetings and files. Corrections courtesy of{" "}
            <a
              href={SITE}
              target="_blank"
              rel="noopener noreferrer"
              className="font-medium text-brand-700 underline hover:text-brand-800 dark:text-brand-300 dark:hover:text-brand-200"
            >
              letmecorrectthatforyou.com
            </a>
            .
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <div role="group" aria-label="Period" className="inline-flex rounded-lg border border-slate-300 p-0.5 dark:border-slate-600">
            {PERIODS.map((d) => (
              <button
                key={d}
                onClick={() => setDays(d)}
                aria-pressed={days === d}
                className={`rounded-md px-3 py-1.5 text-sm font-medium ${
                  days === d
                    ? "bg-brand-600 text-white dark:bg-brand-500"
                    : "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-700"
                }`}
              >
                {d} days
              </button>
            ))}
          </div>
          {rescanButton}
        </div>
      </div>

      {rescanMsg && (
        <p role="status" className="text-sm text-slate-600 dark:text-slate-300">
          {rescanMsg}
        </p>
      )}

      <LoadProblem error={summary.error} loadedAt={summary.loadedAt} reload={reloadAll} />
      {!s ? (
        summary.loading && <EmptyState>Gathering evidence…</EmptyState>
      ) : s.total === 0 ? (
        <div className="card p-8 text-center">
          <p className="text-4xl" aria-hidden>
            🕵️
          </p>
          <p className="mt-3 text-sm text-slate-600 dark:text-slate-300">
            No name crimes found yet. Either everyone's being careful, or the scan hasn't run.
          </p>
          <div className="mt-4">{rescanButton}</div>
        </div>
      ) : (
        <div className="space-y-4">
          <p className="text-xs muted">
            Dictionary: {s.dictionary.terms} terms ({s.dictionary.source}
            {s.dictionary.fetched_at ? `, fetched ${ago(s.dictionary.fetched_at)}` : ""}).
            {s.coverage_from && (
              <>
                {" "}
                Evidence goes back to {new Date(s.coverage_from).toLocaleDateString(LOCALE, { day: "numeric", month: "long", year: "numeric" })}
                {Date.now() - new Date(s.coverage_from).getTime() < (days - 1) * 86400000 ? (
                  <>
                    , so the last {days} days is only partly covered.{" "}
                    <HistoryBackfill compact wantDays={days} onAdvance={reloadAll} />
                  </>
                ) : (
                  <>
                    . <HistoryBackfill compact onAdvance={reloadAll} />
                  </>
                )}
              </>
            )}
          </p>
          <div className="grid gap-4 sm:grid-cols-3">
            <KpiCard
              label="Total crimes"
              value={s.total}
              hint={`Across ${s.products} products, last ${days} days. Each wrong spelling counts once per message.`}
            />
            <KpiCard label="Repeat offenders" value={s.people} hint="People" />
            <KpiCard label="Most abused product" value={s.worst_product ?? "—"} />
          </div>

          <Charts summary={s} />

          <div className="grid gap-4 2xl:grid-cols-3">
            <div className="min-w-0 2xl:col-span-2">
              <MostWanted
                rows={offenders.data ?? []}
                selected={person?.email ?? ""}
                onPick={(o) => {
                  setPerson(o.email === person?.email ? null : { email: o.email!, name: o.name });
                  focusFeed();
                }}
              />
            </div>
            <HallOfShame
              summary={s}
              onPick={(p) => {
                setProduct(p);
                focusFeed();
              }}
            />
          </div>

          <section ref={feedRef} className="card scroll-mt-4 p-4" aria-labelledby="recent-offences">
            <h2 id="recent-offences" className="text-base font-semibold text-slate-900 dark:text-slate-100">
              Recent offences
            </h2>
            <div className="mt-3 flex flex-wrap items-end gap-3">
              <div className="w-full sm:w-56">
                <label htmlFor="crime-product" className="eyebrow mb-1 block">
                  Product
                </label>
                <select
                  id="crime-product"
                  className="input"
                  value={product}
                  onChange={(e) => setProduct(e.target.value)}
                >
                  <option value="">All products</option>
                  {productOptions.map((p) => (
                    <option key={p} value={p}>
                      {p}
                    </option>
                  ))}
                </select>
              </div>
              <div className="w-full sm:w-56">
                <label htmlFor="crime-class" className="eyebrow mb-1 block">
                  Written by
                </label>
                <select
                  id="crime-class"
                  className="input"
                  value={cls}
                  onChange={(e) => setCls(e.target.value as "" | AuthorClass)}
                >
                  <option value="">Anyone</option>
                  {CLASS_ORDER.map((c) => (
                    <option key={c} value={c}>
                      {CLASS_LABEL[c]}
                    </option>
                  ))}
                </select>
              </div>
              {person && (
                <span className="inline-flex items-center gap-2 rounded-full bg-brand-50 py-1 pl-3 pr-1 text-sm text-brand-800 dark:bg-brand-950/60 dark:text-brand-200">
                  Only {person.name}
                  <button
                    className="rounded-full px-2 py-0.5 text-xs font-semibold hover:bg-brand-100 dark:hover:bg-brand-900"
                    onClick={() => setPerson(null)}
                    aria-label={`Clear person filter (${person.name})`}
                  >
                    ✕ Clear
                  </button>
                </span>
              )}
            </div>
            {feed.error && !feed.data ? (
              <LoadProblem className="mt-3" error={feed.error} reload={reloadFeed} />
            ) : feed.data?.length ? (
              <ul className={`mt-2 divide-y divide-slate-100 dark:divide-slate-700/60 ${SCROLL} max-h-[36rem]`}>
                {feed.data.map((c) => (
                  <CrimeItem key={c.id} c={c} />
                ))}
              </ul>
            ) : (
              <div className="mt-3">
                <EmptyState>{feed.data ? "No offences match those filters." : "Loading…"}</EmptyState>
              </div>
            )}
          </section>
        </div>
      )}
    </div>
  );
}
