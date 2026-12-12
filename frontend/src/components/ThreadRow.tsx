import { useState, type KeyboardEvent, type MouseEvent } from "react";
import { api, threadPath, topicPatch } from "../api/client";
import type { Ask, Status, Thread } from "../api/types";
import { ago, CLOSE_HINT, dateTime, ENGAGE_WHY, importanceDots, SOURCE_APP, STATUS_LABEL, stillOpen } from "../lib/format";
import { dayLabel } from "../lib/schedule";
import { Avatars, Edge, moveFocus, short, useDensity, useMeName } from "../lib/ui";
import HoverCard from "./HoverCard";
import TopicChip from "./TopicChip";
import SourceIcon from "./SourceIcon";
import { useDrawer } from "./ThreadDrawer";
import StatusPill from "./StatusPill";
import TopicPills from "./TopicPills";
import { TopicRemoveButton } from "./TopicRemoval";
import Schedule, { ScheduledChip } from "./Schedule";

const QUICK: { status: Status; icon: string; label: string }[] = [
  { status: "done", icon: "✓", label: "Done — I've done it" },
  { status: "acknowledged", icon: "◎", label: "Acknowledge — seen it, nothing to do" },
  { status: "dismissed", icon: "✕", label: "Dismiss — not doing this" },
];

/** The line that says what to do: the first ask of me, else the latest from the summary. */
export function nextStep(t: Thread): string {
  const asks = stillOpen(t.asks);
  const theirs = stillOpen(t.their_commitments);
  if (t.status === "waiting_on_me" && asks.length) return asks[0].text;
  if (t.status === "waiting_on_others" && theirs.length) return `${theirs[0].who ?? "They"}: ${theirs[0].text}`;
  const s = (t.summary || "").replace(/\s+/g, " ").trim();
  const first = s.split(/(?<=[.!?])\s/)[0];
  return first.length > 10 ? first : s;
}

function people(t: Thread, me: string | null): string[] {
  const names = [t.last_from_me ? null : t.last_sender, ...(t.participants || []).map((p) => p.name)];
  return [...new Set(names.filter((n): n is string => !!n && n !== me && !(me && n.replace(/,.*$/, "").trim() === me.split(" ").pop())))].slice(0, 6);
}

/** Prefer the earliest concrete deadline. Keep phrases like "next week" as a fallback. */
function nextRequest(asks: Ask[]) {
  let ask = asks[0];
  let due = "";
  let earliest = Infinity;
  for (const item of asks) {
    const value = item.due?.trim();
    if (!value || /^(none|null)$/i.test(value)) continue;
    if (!due) {
      ask = item;
      due = value;
    }
    if (!/^\d{4}-\d{2}-\d{2}(T|$)/.test(value)) continue;
    const day = /^\d{4}-\d{2}-\d{2}$/.test(value);
    // A calendar day starts at local midnight, including west of UTC.
    const time = Date.parse(day ? value + "T00:00:00" : value);
    if (!Number.isFinite(time) || time >= earliest) continue;
    if (day && !new Date(value).toISOString().startsWith(value)) continue;
    earliest = time;
    ask = item;
    due = day ? dayLabel(value) : dateTime(value);
  }
  return { ask, due };
}

function AskLine({ text, due }: { text: string; due: string }) {
  return (
    <>
      <span className="min-w-[min(100%,16rem)] flex-1 text-sm font-semibold text-slate-900 [overflow-wrap:anywhere] group-hover:text-brand-700 dark:text-slate-100 dark:group-hover:text-brand-300">
        {text}
      </span>
      {due && (
        <span className="max-w-full rounded-full bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-800 [overflow-wrap:anywhere] dark:bg-amber-900/40 dark:text-amber-200">
          Due {due}
        </span>
      )}
    </>
  );
}

export function ThreadDetail({ t }: { t: Thread }) {
  return (
    <div className="space-y-2 text-sm">
      <div className="font-semibold text-slate-900 dark:text-white">{t.title || "(no subject)"}</div>
      <div className="flex flex-wrap items-center gap-1.5 text-xs">
        <StatusPill status={t.status} />
        <TopicPills t={t} />
        {t.place && <span className="muted">in {t.place}</span>}
      </div>
      {t.summary && <p className="reading text-slate-700 dark:text-slate-300">{t.summary}</p>}
      {stillOpen(t.asks).length > 0 && (
        <div>
          <div className="eyebrow">Asked of me</div>
          <ul className="mt-0.5 list-disc pl-5">
            {stillOpen(t.asks).slice(0, 4).map((a, i) => (
              <li key={i}>
                {a.text}
                {a.from && <span className="muted"> · {a.from}</span>}
                {a.due && <span className="muted"> · due {a.due}</span>}
              </li>
            ))}
          </ul>
        </div>
      )}
      {t.decisions?.length > 0 && (
        <div>
          <div className="eyebrow">Decided</div>
          <p className="mt-0.5">{t.decisions[0]}</p>
        </div>
      )}
      <div className="text-xs muted">
        {t.last_from_me ? "You" : t.last_sender || "Someone"} · {ago(t.last_ts)} · {t.item_count} message{t.item_count === 1 ? "" : "s"}
      </div>
    </div>
  );
}

export default function ThreadRow({
  t,
  showProject = true,
  compact = false,
  todayPanel,
  selected,
  onSelect,
  active = false,
  onActivate,
}: {
  t: Thread;
  showProject?: boolean;
  compact?: boolean;
  todayPanel?: "needs-you" | "waiting" | "recent";
  selected?: boolean;
  onSelect?: (checked: boolean) => void;
  /** In a list with a reading pane: this row is the one shown. */
  active?: boolean;
  /** In a list with a reading pane: show this row there instead of expanding it. */
  onActivate?: (t: Thread) => void;
}) {
  const { open, refresh } = useDrawer();
  const [busy, setBusy] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [scheduling, setScheduling] = useState(false);
  const [density] = useDensity();
  const me = useMeName();
  const title = t.title || "(no subject)";
  const needs = todayPanel === "needs-you";
  // Keep the date with its own request, even if an undated ask comes first.
  const { ask, due } = nextRequest(needs ? stillOpen(t.asks) : []);

  async function setStatus(status: Status) {
    setBusy(true);
    try {
      await api.patch(threadPath(t.key), { status });
      refresh();
    } finally {
      setBusy(false);
    }
  }
  async function quick(e: MouseEvent, status: Status) {
    e.stopPropagation();
    await setStatus(status);
  }

  if (density === "compact") {
    const toggle = () => (onActivate ? onActivate(t) : setExpanded((v) => !v));
    const onKey = (e: KeyboardEvent<HTMLDivElement>) => {
      if (e.target !== e.currentTarget || e.ctrlKey || e.metaKey || e.altKey) return;
      const k = e.key;
      const act: Record<string, () => void> = {
        j: () => moveFocus(e.currentTarget, 1),
        ArrowDown: () => moveFocus(e.currentTarget, 1),
        k: () => moveFocus(e.currentTarget, -1),
        ArrowUp: () => moveFocus(e.currentTarget, -1),
        Enter: toggle,
        ArrowRight: () => (onActivate ? onActivate(t) : setExpanded(true)),
        ArrowLeft: () => setExpanded(false),
        o: () => open(t.key),
        e: () => setStatus("done"),
        a: () => setStatus("acknowledged"),
        d: () => setStatus("dismissed"),
        x: () => onSelect?.(!selected),
        s: () => setScheduling(true),
        t: () => e.currentTarget.querySelector<HTMLButtonElement>("[data-topic-chip]")?.click(),
      };
      if (act[k]) {
        e.preventDefault();
        act[k]();
      }
    };
    const step = ask?.text || nextStep(t);
    const rowLabel = [title, STATUS_LABEL[t.status], needs && step, due && `Due ${due}`].filter(Boolean).join(". ");
    const wrap = needs ? "flex-wrap" : todayPanel ? "max-sm:flex-wrap" : "";
    const chipWidth = compact ? "max-w-[12rem]" : "max-w-[20rem]";
    return (
      <div
        data-row
        tabIndex={0}
        onKeyDown={onKey}
        className={`group rounded-lg outline-none focus-visible:ring-2 focus-visible:ring-brand-400 ${
          active ? "bg-brand-50 dark:bg-brand-950/50" : expanded ? "bg-slate-50 dark:bg-slate-700/40" : "hover:bg-slate-50 dark:hover:bg-slate-700/40"
        }`}
        aria-current={active || undefined}
        role={needs ? "group" : undefined}
        aria-label={rowLabel}
      >
        <HoverCard content={() => (onActivate ? null : <ThreadDetail t={t} />)}>
          <div className="flex min-h-[2.4rem] items-center gap-2.5 py-1.5 pl-1 pr-2">
            <Edge status={t.status} label={STATUS_LABEL[t.status]} />
            {onSelect && (
              <input type="checkbox" className="shrink-0" checked={!!selected} onChange={(e) => onSelect(e.target.checked)} aria-label={`Select ${title}`} tabIndex={-1} />
            )}
            <SourceIcon source={t.source} className="h-3.5 w-3.5" />
            <div className={needs ? "min-w-0 flex-1 space-y-1" : todayPanel ? "min-w-0 flex-1 max-sm:space-y-1 sm:contents" : "contents"}>
              <button
                type="button"
                onClick={toggle}
                className={`flex w-full min-w-0 flex-1 items-baseline gap-x-2 gap-y-1 text-left ${wrap}`}
                tabIndex={-1}
                aria-expanded={needs ? expanded : undefined}
              >
                {needs ? (
                  <AskLine text={step || title} due={due} />
                ) : (
                  <>
                    <span className={`${!compact && step ? "max-w-[45%] shrink-0" : "min-w-0 flex-1"} truncate text-sm font-semibold text-slate-900 group-hover:text-brand-700 dark:text-slate-100 dark:group-hover:text-brand-300`}>
                      {title}
                    </span>
                    {!compact && step && <span className="min-w-0 flex-1 truncate text-sm text-slate-500 dark:text-slate-400">{step}</span>}
                  </>
                )}
                {t.importance >= 4 && <span className="shrink-0 text-xs text-red-500" title={`Importance ${t.importance}/5`}>{importanceDots(t.importance)}</span>}
                {t.scheduled && <ScheduledChip s={t.scheduled} />}
              </button>
              <span className={`flex shrink-0 items-center gap-x-2 gap-y-1 ${wrap}`}>
                {needs && step && (
                  <span className="min-w-[min(100%,9rem)] flex-1 truncate text-xs text-slate-600 dark:text-slate-300" title={title}>{title}</span>
                )}
                {showProject && (
                  <TopicChip
                    project={t.project}
                    client={t.client}
                    projectId={t.project_id}
                    clientId={t.client_id}
                    locked={t.project_locked || t.client_locked}
                    themes={t.themes ?? []}
                    label={title}
                    topicOnly={needs}
                    maxW={needs ? "max-w-[min(100%,10rem)]" : todayPanel ? `${chipWidth} max-sm:max-w-full` : chipWidth}
                    onPick={async (p) => {
                      await api.patch(threadPath(t.key), topicPatch(p));
                      refresh();
                    }}
                  />
                )}
                <Avatars names={people(t, me)} />
                <span className="w-8 text-right text-xs tabular-nums text-slate-400" title={ago(t.last_ts)}>
                  {short(t.last_ts)}
                </span>
                <TopicRemoveButton kind="thread" itemKey={t.key} title={title} />
              </span>
            </div>
          </div>
        </HoverCard>
        {expanded && !onActivate && (
          <div className="space-y-2 pb-3 pl-9 pr-3 text-sm">
            {t.summary && <p className="reading text-slate-700 dark:text-slate-300">{t.summary}</p>}
            {stillOpen(t.asks).length > 0 && (
              <ul className="list-disc pl-5 text-slate-700 dark:text-slate-300">
                {stillOpen(t.asks).slice(0, 4).map((a, i) => (
                  <li key={i}>
                    {a.text}
                    {a.from && <span className="muted"> · {a.from}</span>}
                  </li>
                ))}
              </ul>
            )}
            <div className="flex flex-wrap items-center gap-1.5">
              {QUICK.filter((a) => a.status !== t.status).map((a) => (
                <button key={a.status} type="button" className="btn-secondary px-2.5 py-0.5 text-xs" disabled={busy} onClick={(e) => quick(e, a.status)}>
                  {a.icon} {a.label.split(" — ")[0]}
                </button>
              ))}
              <button type="button" className="btn-secondary px-2.5 py-0.5 text-xs" onClick={() => setScheduling(true)} title="Remind me, or block time to do it (s)">
                ⏰ Schedule…
              </button>
              <button type="button" className="btn-secondary px-2.5 py-0.5 text-xs" onClick={() => open(t.key)}>
                Open thread
              </button>
              {t.web_url && (
                <a href={t.web_url} target="_blank" rel="noreferrer" className="btn-secondary px-2.5 py-0.5 text-xs">
                  Open in {SOURCE_APP[t.source] ?? "Outlook"} ↗
                </a>
              )}
            </div>
          </div>
        )}
        {scheduling && <Schedule thread={t.key} onClose={() => setScheduling(false)} />}
      </div>
    );
  }

  return (
    <div className="group relative flex items-start gap-1 rounded-lg hover:bg-slate-50 focus-within:bg-slate-50 dark:hover:bg-slate-700/50 dark:focus-within:bg-slate-700/50">
      {onSelect && (
        <input
          type="checkbox"
          className="ml-3 mt-3.5 shrink-0"
          checked={!!selected}
          onChange={(e) => onSelect(e.target.checked)}
          aria-label={`Select ${title}`}
        />
      )}
      <button onClick={() => open(t.key)} className="block min-w-0 flex-1 px-3 py-3 text-left">
        <div className="flex items-start gap-3">
          <span className="mt-0.5">
            <SourceIcon source={t.source} />
          </span>
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2 pr-24">
              <span className="truncate text-sm font-semibold text-slate-900 group-hover:text-brand-700 dark:text-slate-100 dark:group-hover:text-brand-300">
                {title}
              </span>
              {t.importance >= 4 && (
                <span className="shrink-0 text-xs text-red-500 dark:text-red-400" title={`Importance ${t.importance}/5`}>
                  {importanceDots(t.importance)}
                </span>
              )}
            </div>
            {ask && (
              <div className="mt-1 flex flex-wrap items-baseline gap-x-2 gap-y-1">
                <AskLine text={ask.text} due={due} />
              </div>
            )}
            {!compact && t.summary && (
              <p className="reading mt-1 line-clamp-2 text-sm text-slate-700 [overflow-wrap:anywhere] dark:text-slate-300">{t.summary}</p>
            )}
            <div className={`mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-slate-500 dark:text-slate-400 ${needs ? "[overflow-wrap:anywhere]" : ""}`}>
              <StatusPill status={t.status} />
              {t.scheduled && <ScheduledChip s={t.scheduled} />}
              <TopicPills t={t} showTopic={showProject} />
              {t.source === "engage" &&
                (t.why ?? []).map((w) => (
                  <span key={w} className="rounded-full bg-teal-50 px-2 py-0.5 text-teal-800 dark:bg-teal-900/40 dark:text-teal-200" title={ENGAGE_WHY[w].hint}>
                    {ENGAGE_WHY[w].label}
                  </span>
                ))}
              {t.place && <span>in {t.place} ·</span>}
              <span>
                {t.last_from_me ? "You" : t.last_sender || "Someone"} · {ago(t.last_ts)}
              </span>
              {t.item_count > 1 && <span>· {t.item_count} messages</span>}
            </div>
          </div>
        </div>
      </button>
      <TopicRemoveButton kind="thread" itemKey={t.key} title={title} />
      <div className="absolute right-2 top-2 flex gap-1 opacity-0 transition-opacity focus-within:opacity-100 group-hover:opacity-100">
        {QUICK.filter((a) => a.status !== t.status).map((a) => (
          <button
            key={a.status}
            type="button"
            disabled={busy}
            onClick={(e) => quick(e, a.status)}
            aria-label={`${a.label}: ${title}`}
            title={CLOSE_HINT[a.status as keyof typeof CLOSE_HINT] ?? a.label}
            className="flex h-7 w-7 items-center justify-center rounded-md border border-slate-200 bg-white text-sm text-slate-600 hover:border-brand-300 hover:text-brand-700 disabled:opacity-50 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-300 dark:hover:border-brand-500 dark:hover:text-brand-300"
          >
            <span aria-hidden="true">{a.icon}</span>
          </button>
        ))}
        <button
          type="button"
          onClick={(e) => (e.stopPropagation(), setScheduling(true))}
          aria-label={`Schedule: ${title}`}
          title="Schedule: remind me, or block time on my calendar to do it"
          className="flex h-7 w-7 items-center justify-center rounded-md border border-slate-200 bg-white text-sm text-slate-600 hover:border-brand-300 hover:text-brand-700 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-300 dark:hover:border-brand-500 dark:hover:text-brand-300"
        >
          <span aria-hidden="true">⏰</span>
        </button>
      </div>
      {scheduling && <Schedule thread={t.key} onClose={() => setScheduling(false)} />}
    </div>
  );
}
