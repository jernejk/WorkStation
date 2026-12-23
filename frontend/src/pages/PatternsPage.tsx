import { useState } from "react";
import { Bar, BarChart, CartesianGrid, ComposedChart, Legend, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { PatternKpis, Patterns, Plate, ReplyStats } from "../api/types";
import ChartCard from "../components/ChartCard";
import ChartTooltip from "../components/ChartTooltip";
import { useChartTheme } from "../components/chartTheme";
import EmptyState from "../components/EmptyState";
import KpiCard from "../components/KpiCard";
import LoadProblem from "../components/LoadProblem";
import { useApi } from "../lib/useApi";
import Waiting from "../components/Waiting";
import { dayName, daysLabel, firstDay, LOCALE } from "../lib/locale";

const HOURS = Array.from({ length: 17 }, (_, i) => i + 6); // 6am to 10pm

const shortDate = (d: string) => new Date(`${d}T00:00:00`).toLocaleDateString(LOCALE, { day: "numeric", month: "short" });

/** "08:59" -> "9am", "18:11" -> "6:10pm" (to the nearest 5 minutes). */
function clock(hhmm: string | null): string {
  if (!hhmm) return "—";
  const [h0, m0] = hhmm.split(":").map(Number);
  const total = Math.round((h0 * 60 + m0) / 5) * 5;
  const h = Math.floor(total / 60) % 24;
  const m = total % 60;
  const h12 = h % 12 === 0 ? 12 : h % 12;
  return `${h12}${m ? `:${String(m).padStart(2, "0")}` : ""}${h < 12 ? "am" : "pm"}`;
}

function hourLabel(h: number): string {
  const whole = Math.floor(h);
  const mins = Math.round((h - whole) * 60);
  const shown = whole % 12 === 0 ? 12 : whole % 12;
  return `${shown}${mins ? `:${String(mins).padStart(2, "0")}` : ""}${whole >= 12 && whole < 24 ? "pm" : "am"}`;
}

/** "▲ 1.5 h on the previous 4 weeks". `better` says which direction is good, for colour. */
function Delta({ now, before, unit, better, weeks }: { now: number | null; before: number | null; unit: string; better: "up" | "down"; weeks: number }) {
  if (now == null || before == null) return null;
  const d = Math.round((now - before) * 10) / 10;
  if (Math.abs(d) < 0.1) return <span className="muted">same as the previous {weeks === 1 ? "week" : `${weeks} weeks`}</span>;
  const good = (d > 0) === (better === "up");
  return (
    <span className={good ? "text-emerald-700 dark:text-emerald-400" : "text-amber-700 dark:text-amber-400"}>
      {d > 0 ? "▲" : "▼"} {Math.abs(d)}
      {unit} on the previous {weeks === 1 ? "week" : `${weeks} weeks`}
    </span>
  );
}

function Bars({ rows, unit, max }: { rows: { name: string; value: number; hint?: string }[]; unit: string; max?: number }) {
  const top = max ?? Math.max(1, ...rows.map((r) => r.value));
  return (
    <ul className="space-y-2">
      {rows.map((r) => (
        <li key={r.name} className="text-sm">
          <div className="flex justify-between gap-3">
            <span className="truncate" title={r.name}>
              {r.name}
            </span>
            <span className="shrink-0 tabular-nums text-slate-600 dark:text-slate-300">
              {r.value}
              {unit}
              {r.hint && <span className="ml-1 text-xs muted">{r.hint}</span>}
            </span>
          </div>
          <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-slate-100 dark:bg-slate-700">
            <div className="h-full rounded-full bg-brand-500" style={{ width: `${Math.min(100, (100 * r.value) / top)}%` }} />
          </div>
        </li>
      ))}
    </ul>
  );
}

function Heatmap({ p }: { p: Patterns }) {
  const [mode, setMode] = useState<"sent" | "meeting_minutes">("sent");
  const grid = p.heatmap[mode];
  const max = Math.max(1, ...grid.flatMap((row) => HOURS.map((h) => row[h])));
  const { start, end, days } = p.work_hours;
  return (
    <ChartCard
      title="When I'm working"
      subtitle={
        <>
          By weekday and hour. Outlined: my working hours ({hourLabel(start)} to {hourLabel(end)}).
        </>
      }
    >
      <div className="mb-3 flex gap-2" role="group" aria-label="Show">
        {(
          [
            ["sent", "Messages I sent"],
            ["meeting_minutes", "Meetings"],
          ] as const
        ).map(([k, label]) => (
          <button
            key={k}
            type="button"
            aria-pressed={mode === k}
            onClick={() => setMode(k)}
            className={`rounded-full px-3 py-1 text-xs font-medium ${
              mode === k ? "bg-brand-600 text-white dark:bg-brand-500" : "bg-slate-100 text-slate-700 hover:bg-slate-200 dark:bg-slate-700 dark:text-slate-200"
            }`}
          >
            {label}
          </button>
        ))}
      </div>
      <div className="overflow-x-auto">
        <table className="border-separate border-spacing-0.5 text-[10px]" aria-label={mode === "sent" ? "Messages sent by weekday and hour" : "Meeting minutes by weekday and hour"}>
          <thead>
            <tr>
              <th />
              {HOURS.map((h) => (
                <th key={h} scope="col" className="w-7 font-normal muted">
                  {h % 2 === 0 ? hourLabel(h) : ""}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {Array.from({ length: 7 }, (_, k) => (k + firstDay()) % 7).map((i) => {
              const d = dayName(i, "short");
              return (
              <tr key={i}>
                <th scope="row" className="pr-2 text-right font-normal muted">
                  {d}
                </th>
                {HOURS.map((h) => {
                  const v = grid[i][h];
                  const inHours = days.includes(i) && h + 1 > start && h < end; // any of the hour, for half-hour starts and ends
                  return (
                    <td
                      key={h}
                      title={`${d} ${hourLabel(h)}: ${v}${mode === "sent" ? " messages" : " min of meetings"}`}
                      className={`h-6 w-7 rounded ${inHours ? "ring-1 ring-inset ring-slate-300 dark:ring-slate-600" : ""}`}
                      style={{ background: v ? `rgba(59, 110, 245, ${0.12 + (0.88 * v) / max})` : undefined }}
                    />
                  );
                })}
              </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </ChartCard>
  );
}

function Weekly({ p }: { p: Patterns }) {
  const t = useChartTheme();
  const tick = { fill: t.axis, fontSize: 12 };
  const data = p.weekly.map((w) => ({
    label: shortDate(w.week),
    Meetings: w.meeting_hours,
    Focus: w.focus_hours,
  }));
  return (
    <ChartCard title="Week by week" subtitle="Hours in meetings and in focus blocks of an hour or more">
      <ResponsiveContainer width="100%" height={240}>
        <BarChart data={data} margin={{ top: 4, right: 8, bottom: 0, left: -16 }}>
          <CartesianGrid vertical={false} stroke={t.grid} />
          <XAxis dataKey="label" tick={tick} stroke={t.grid} />
          <YAxis tick={tick} stroke={t.grid} allowDecimals={false} />
          <Tooltip content={<ChartTooltip unit=" h" />} cursor={{ fill: t.cursor }} />
          <Legend wrapperStyle={{ fontSize: 12 }} />
          <Bar dataKey="Meetings" fill={t.bar} radius={[4, 4, 0, 0]} isAnimationActive={false} />
          <Bar dataKey="Focus" fill="#10b981" radius={[4, 4, 0, 0]} isAnimationActive={false} />
        </BarChart>
      </ResponsiveContainer>
    </ChartCard>
  );
}

const PLATE_LISTS = [
  ["me", "On me"],
  ["theirs", "Waiting on others"],
  ["all", "All three"],
] as const;

function PlateChart({ weeks }: { weeks: number }) {
  const t = useChartTheme();
  const tick = { fill: t.axis, fontSize: 12 };
  const [lists, setLists] = useState<Plate["lists"]>("me");
  const { data: p, error, reload } = useApi<Plate>(`/api/patterns/plate?weeks=${weeks}&lists=${lists}`);
  const span = weeks === 1 ? "week" : `${weeks} weeks`;
  const data = (p?.days ?? []).map((d) => ({
    label: shortDate(d.day),
    Added: d.added,
    "Back on a list": d.back,
    "Cleared by you": d.cleared_me,
    "Tidied by WorkStation": d.cleared_workstation,
    "Still open": d.open,
  }));
  const tot = p?.totals;
  const prev = p?.previous;
  const change = tot?.change;
  return (
    <ChartCard
      title="Things on your plate"
      subtitle={
        lists === "theirs"
          ? "What others said they'd do: added each day, cleared each day, and still open at the end of it"
          : lists === "all"
            ? "Asked of me, I said I'd and Waiting on others: added each day, cleared each day, and still open at the end of it"
            : "Asked of me and I said I'd: added each day, cleared each day, and still open at the end of it"
      }
    >
      <div className="mb-3 flex flex-wrap gap-2" role="group" aria-label="Lists">
        {PLATE_LISTS.map(([k, label]) => (
          <button
            key={k}
            type="button"
            aria-pressed={lists === k}
            onClick={() => setLists(k)}
            className={`rounded-full px-3 py-1 text-xs font-medium ${
              lists === k ? "bg-brand-600 text-white dark:bg-brand-500" : "bg-slate-100 text-slate-700 hover:bg-slate-200 dark:bg-slate-700 dark:text-slate-200"
            }`}
          >
            {label}
          </button>
        ))}
      </div>
      {!p || !tot ? (
        error ? <LoadProblem error={error} reload={reload} /> : <p className="text-sm muted">Counting…</p>
      ) : !p.tracking_from ? (
        <EmptyState>Nothing tracked yet. WorkStation starts counting the next time it starts.</EmptyState>
      ) : (
        <div className="grid gap-6 lg:grid-cols-[1fr_15rem]">
          <div>
            {p.partial && <p className="mb-2 text-xs muted">Tracking started on {shortDate(p.tracking_from)}, so there's nothing to show before then.</p>}
            <ResponsiveContainer width="100%" height={260}>
              <ComposedChart data={data} margin={{ top: 4, right: 0, bottom: 0, left: -16 }}>
                <CartesianGrid vertical={false} stroke={t.grid} />
                <XAxis dataKey="label" tick={tick} stroke={t.grid} interval="preserveStartEnd" minTickGap={16} />
                <YAxis yAxisId="day" tick={tick} stroke={t.grid} allowDecimals={false} />
                <YAxis yAxisId="open" orientation="right" tick={tick} stroke={t.grid} allowDecimals={false} />
                <Tooltip content={<ChartTooltip />} cursor={{ fill: t.cursor }} />
                <Legend wrapperStyle={{ fontSize: 12 }} />
                <Bar yAxisId="day" dataKey="Added" stackId="in" fill={t.bar} isAnimationActive={false} />
                <Bar yAxisId="day" dataKey="Back on a list" stackId="in" fill={t.barAlt} isAnimationActive={false} />
                <Bar yAxisId="day" dataKey="Cleared by you" stackId="out" fill="#10b981" isAnimationActive={false} />
                <Bar yAxisId="day" dataKey="Tidied by WorkStation" stackId="out" fill="#6ee7b7" isAnimationActive={false} />
                <Line yAxisId="open" dataKey="Still open" type="monotone" stroke="#f59e0b" strokeWidth={2} dot={false} connectNulls={false} isAnimationActive={false} />
              </ComposedChart>
            </ResponsiveContainer>
          </div>
          <dl className="grid grid-cols-2 content-start gap-x-4 gap-y-4 text-sm lg:grid-cols-1">
            <div>
              <dt className="eyebrow">Added</dt>
              <dd className="mt-0.5 text-2xl font-bold tabular-nums">{tot.added}</dd>
              <dd className="text-xs muted">
                {tot.back ? `and ${tot.back} back on a list; ` : ""}
                {prev ? `${prev.added} the previous ${span}` : ""}
              </dd>
            </div>
            <div>
              <dt className="eyebrow">Cleared</dt>
              <dd className="mt-0.5 text-2xl font-bold tabular-nums">{tot.cleared}</dd>
              <dd className="text-xs muted">
                {tot.cleared_me} by you, {tot.cleared_workstation} by WorkStation
                {prev ? `; ${prev.cleared} the previous ${span}` : ""}
              </dd>
            </div>
            <div>
              <dt className="eyebrow">Open now</dt>
              <dd className="mt-0.5 text-2xl font-bold tabular-nums">{tot.open_now}</dd>
              <dd className="text-xs">
                {change == null ? null : change === 0 ? (
                  <span className="muted">no change over the period</span>
                ) : (
                  <span className={change < 0 ? "text-emerald-700 dark:text-emerald-400" : "text-amber-700 dark:text-amber-400"}>
                    {change < 0 ? `down ${-change}` : `up ${change}`} over the period
                  </span>
                )}
                {prev?.change != null && (
                  <span className="muted">
                    {" "}
                    ({prev.change === 0 ? "no change" : prev.change < 0 ? `down ${-prev.change}` : `up ${prev.change}`} the previous {span})
                  </span>
                )}
              </dd>
            </div>
          </dl>
        </div>
      )}
      <p className="mt-3 text-xs muted">
        Cleared by you: done, no longer needed, on hold, a suggestion you confirmed, or a conversation you closed. By WorkStation: tidied or
        merged, a conversation it closed, an item it no longer finds when it reads the conversation again, or no messages for 30 days. Undo
        cancels what it undid. Automated conversations are left out.
      </p>
    </ChartCard>
  );
}

function ReplyRow({ label, r }: { label: string; r: ReplyStats }) {
  return (
    <tr>
      <td className="py-1.5 pr-3">{label}</td>
      <td className="whitespace-nowrap py-1.5 pr-3 text-right font-semibold tabular-nums">{r.median ?? "—"}</td>
      <td className="py-1.5 pr-3 text-right tabular-nums">{r.within_hour != null ? `${r.within_hour}%` : "—"}</td>
      <td className="py-1.5 pr-3 text-right tabular-nums">{r.within_day != null ? `${r.within_day}%` : "—"}</td>
      <td className="py-1.5 text-right tabular-nums muted">{r.count}</td>
    </tr>
  );
}

export default function PatternsPage() {
  const [weeks, setWeeks] = useState(4);
  const { data: p, error, reload } = useApi<Patterns>(`/api/patterns?weeks=${weeks}`);
  const k = p?.kpis;
  const prev = p?.previous;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold">My work patterns</h1>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
            Where my time and attention go, from my calendar, what I send and my work browser.
            {p && (
              <>
                {" "}
                {shortDate(p.period.from)} to {shortDate(p.period.to)}: {k?.working_days} working days
                {k?.days_onsite ? ` (${k.days_onsite} onsite or at events)` : ""}
                {k?.days_away ? `, ${k.days_away} off` : ""}.
              </>
            )}
          </p>
        </div>
        <div className="flex gap-2" role="group" aria-label="Period">
          {[1, 4, 12].map((w) => (
            <button
              key={w}
              type="button"
              aria-pressed={weeks === w}
              onClick={() => setWeeks(w)}
              className={`rounded-lg px-3 py-1.5 text-sm font-medium ${
                weeks === w ? "bg-brand-600 text-white dark:bg-brand-500" : "border border-slate-200 text-slate-700 hover:bg-slate-100 dark:border-slate-600 dark:text-slate-200 dark:hover:bg-slate-700"
              }`}
            >
              {w === 1 ? "Last week" : `Last ${w} weeks`}
            </button>
          ))}
        </div>
      </div>

      {error && !p && <LoadProblem error={error} reload={reload} />}
      {!p || !k || !prev ? (
        !error && <Waiting steps={["Counting your meetings…", "Finding your focus time…", "Working out how quickly you reply…", "Comparing with the period before…"]} />
      ) : (
        <>
          {p.coverage.calendar_partial && (
            <p className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-600 dark:border-slate-700 dark:bg-slate-900/40 dark:text-slate-300">
              Meetings and focus time cover {k.calendar_days} of {k.working_days} working days so far: older calendar history (back to 120 days) is
              still being fetched, a few weeks per collection run. Messages and replies cover the whole period.
            </p>
          )}

          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
            <KpiCard
              label="Meetings a week"
              value={k.meeting_hours_per_week != null ? `${k.meeting_hours_per_week} h` : "—"}
              hint={
                <>
                  <Delta now={k.meeting_hours_per_week} before={prev.meeting_hours_per_week} unit=" h" better="down" weeks={weeks} />
                  {k.unanswered_hours_per_week ? <div>plus {k.unanswered_hours_per_week} h of invites I haven't answered</div> : null}
                </>
              }
            />
            <KpiCard
              label="Focus time a week"
              value={k.focus_hours_per_week != null ? `${k.focus_hours_per_week} h` : "—"}
              hint={
                <>
                  <Delta now={k.focus_hours_per_week} before={prev.focus_hours_per_week} unit=" h" better="up" weeks={weeks} />
                  <div>
                    {k.deep_focus_blocks} block{k.deep_focus_blocks === 1 ? "" : "s"} of 2 hours or more
                  </div>
                </>
              }
            />
            <KpiCard
              label="After hours"
              value={k.after_hours_share != null ? `${k.after_hours_share}%` : "—"}
              attention={(k.after_hours_share ?? 0) >= 20}
              hint={
                <>
                  <Delta now={k.after_hours_share} before={prev.after_hours_share} unit=" pts" better="down" weeks={weeks} />
                  <div>
                    of messages; {p.messages.evenings} evening{p.messages.evenings === 1 ? "" : "s"}, {p.messages.weekend_days} weekend day
                    {p.messages.weekend_days === 1 ? "" : "s"}
                  </div>
                </>
              }
            />
            <KpiCard
              label="Reply time"
              value={p.replies.all.median ?? "—"}
              hint={
                <>
                  median;{" "}
                  {Object.entries(p.replies.by_channel)
                    .filter(([, r]) => r.count)
                    .map(([ch, r]) => `${ch === "chat" ? "Teams" : "email"} ${r.median}`)
                    .join(", ")}
                </>
              }
            />
            <KpiCard
              label="Typical day"
              value={`${clock(p.day.typical_start)}–${clock(p.day.typical_end)}`}
              hint={<>first to last meeting or message; {k.messages_per_day} messages a day</>}
            />
          </div>

          <div className="grid items-start gap-4 xl:grid-cols-2">
            <Weekly p={p} />
            <Heatmap p={p} />
          </div>

          <PlateChart weeks={weeks} />

          <div className="grid items-start gap-4 xl:grid-cols-3">
            <ChartCard title="Where meetings go" subtitle={`${p.meetings.hours} hours in ${p.meetings.count} meetings, by client`}>
              {p.meetings.by_client.length ? (
                <>
                  <Bars rows={p.meetings.by_client.map((c) => ({ name: c.name, value: c.hours }))} unit=" h" />
                  {p.meetings.by_topic.length > 0 && (
                    <>
                      <div className="eyebrow mb-2 mt-5">By topic</div>
                      <Bars rows={p.meetings.by_topic.map((c) => ({ name: c.name, value: c.hours }))} unit=" h" />
                    </>
                  )}
                </>
              ) : (
                <EmptyState>No meetings in this period.</EmptyState>
              )}
            </ChartCard>

            <ChartCard title="About my meetings" subtitle="Accepted, tentative or organised by me">
              <dl className="grid grid-cols-2 gap-x-4 gap-y-3 text-sm">
                {[
                  ["Average length", p.meetings.average_minutes != null ? `${p.meetings.average_minutes} min` : "—"],
                  ["Organised by me", `${p.meetings.organised_by_me} of ${p.meetings.count}`],
                  ["With people outside", `${p.meetings.with_external}`],
                  ["Back to back", `${p.meetings.back_to_back}`],
                  ["Outside working hours", `${p.meetings.outside_hours}`],
                  ["Invites not answered", `${p.meetings.unanswered_count} (${p.meetings.unanswered_hours} h)`],
                  ["Focus share of the day", `${p.focus.share_of_work_hours}%`],
                  ["Fragmented time", `${p.focus.fragmented_hours} h`],
                ].map(([dt, dd]) => (
                  <div key={dt}>
                    <dt className="eyebrow">{dt}</dt>
                    <dd className="mt-0.5 font-semibold tabular-nums">{dd}</dd>
                  </div>
                ))}
              </dl>
              <p className="mt-3 text-xs muted">Fragmented time: gaps of under an hour between meetings, too short to get into anything.</p>
            </ChartCard>

            <ChartCard title="How quickly I reply" subtitle="From the first message I hadn't answered to my reply">
              {p.replies.all.count ? (
                <>
                  <table className="w-full text-sm">
                    <thead className="eyebrow text-left">
                      <tr>
                        <th className="pb-1 font-medium" />
                        <th className="pb-1 pr-3 text-right font-medium">Median</th>
                        <th className="pb-1 pr-3 text-right font-medium">≤ 1 h</th>
                        <th className="pb-1 pr-3 text-right font-medium">≤ 1 day</th>
                        <th className="pb-1 text-right font-medium">Replies</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 dark:divide-slate-700/60">
                      {p.replies.by_channel.chat?.count ? <ReplyRow label="Teams" r={p.replies.by_channel.chat} /> : null}
                      {p.replies.by_channel.mail?.count ? <ReplyRow label="Email" r={p.replies.by_channel.mail} /> : null}
                    </tbody>
                  </table>
                  {p.replies.by_person.length > 0 && (
                    <>
                      <div className="eyebrow mb-1 mt-4">People I reply to most</div>
                      <table className="w-full text-sm">
                        <tbody className="divide-y divide-slate-100 dark:divide-slate-700/60">
                          {p.replies.by_person.map((r) => (
                            <ReplyRow key={r.email} label={r.name} r={r} />
                          ))}
                        </tbody>
                      </table>
                    </>
                  )}
                </>
              ) : (
                <EmptyState>No replies in this period.</EmptyState>
              )}
            </ChartCard>
          </div>

          <ChartCard
            title="Where my browser goes"
            subtitle={
              p.coverage.browser_from
                ? `Visits in my work Edge profiles since ${shortDate(p.coverage.browser_from)}, by kind of site`
                : "Browser history isn't switched on"
            }
          >
            {p.browser.kinds.length ? (
              <div className="grid gap-6 lg:grid-cols-2">
                <Bars rows={p.browser.kinds.map((x) => ({ name: x.kind, value: x.share, hint: `${x.visits} visits` }))} unit="%" max={100} />
                <div>
                  <div className="eyebrow mb-2">Top sites</div>
                  <Bars rows={p.browser.sites.map((x) => ({ name: x.domain, value: x.visits, hint: x.kind }))} unit="" />
                </div>
              </div>
            ) : (
              <EmptyState>No browser history in this period.</EmptyState>
            )}
          </ChartCard>

          <p className="text-xs muted">
            Meetings count if they're timed, have someone else in them and weren't declined. Focus time is free blocks of an hour or
            more inside my working hours ({hourLabel(p.work_hours.start)} to {hourLabel(p.work_hours.end)}, {daysLabel(p.work_hours.days)}) around
            anything that shows me busy. Days off (a private out-of-office block over most of the day) are left out; days onsite or at
            an event count as working days but not for focus. Nothing here is shared or stored.
          </p>
        </>
      )}
    </div>
  );
}
