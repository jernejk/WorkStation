import { useState, type KeyboardEvent, type MouseEvent } from "react";
import { api, threadPath, topicPatch } from "../api/client";
import type { Status, Thread } from "../api/types";
import { ago, CLOSE_HINT, ENGAGE_WHY, importanceDots, SOURCE_APP, STATUS_LABEL, stillOpen } from "../lib/format";
import { dueBucket, dueLabel, hasDue } from "../lib/due";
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

function Deadline({ due }: { due?: string | null }) {
  if (!hasDue(due)) return null;
  const [bucket] = dueBucket(due);
  const label = dueLabel(due);
  const tone = bucket === 0 ? "bg-red-100 text-red-800 dark:bg-red-900/40 dark:text-red-200"
    : bucket === 1 ? "bg-amber-100 text-amber-900 dark:bg-amber-900/40 dark:text-amber-100"
    : "bg-slate-100 text-slate-700 dark:bg-slate-700 dark:text-slate-200";
  return (
    <span title={label} className={`inline-block max-w-full rounded-full px-2 py-0.5 text-[11px] font-medium [overflow-wrap:anywhere] ${tone}`}>
      {bucket === 1 ? "Due today" : bucket === 0 ? `Overdue · ${label}` : `Due ${label}`}
    </span>
  );
}

function people(t: Thread, me: string | null): string[] {
  const names = [t.last_from_me ? null : t.last_sender, ...(t.participants || []).map((p) => p.name)];
  return [...new Set(names.filter((n): n is string => !!n && n !== me && !(me && n.replace(/,.*$/, "").trim() === me.split(" ").pop())))].slice(0, 6);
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
  needsYou = false,
  selected,
  onSelect,
  active = false,
  onActivate,
}: {
  t: Thread;
  showProject?: boolean;
  compact?: boolean;
  needsYou?: boolean;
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
  const ask = needsYou ? stillOpen(t.asks)[0] : undefined;
  const step = nextStep(t);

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
    const onKey = (e: KeyboardEvent<HTMLDivElement>) => {
      if (e.target !== e.currentTarget || e.ctrlKey || e.metaKey || e.altKey) return;
      const k = e.key;
      const act: Record<string, () => void> = {
        j: () => moveFocus(e.currentTarget, 1),
        ArrowDown: () => moveFocus(e.currentTarget, 1),
        k: () => moveFocus(e.currentTarget, -1),
        ArrowUp: () => moveFocus(e.currentTarget, -1),
        Enter: () => (onActivate ? onActivate(t) : setExpanded((v) => !v)),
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

    return (
      <div
        data-row
        tabIndex={0}
        onKeyDown={onKey}
        className={`group rounded-lg outline-none focus-visible:ring-2 focus-visible:ring-brand-400 ${
          active ? "bg-brand-50 dark:bg-brand-950/50" : expanded ? "bg-slate-50 dark:bg-slate-700/40" : "hover:bg-slate-50 dark:hover:bg-slate-700/40"
        }`}
        aria-current={active || undefined}
        aria-label={needsYou && ask
          ? [ask.text, hasDue(ask.due) ? `Due ${dueLabel(ask.due)}` : null, title].filter(Boolean).join(". ")
          : `${title}. ${STATUS_LABEL[t.status]}`}
      >
        <HoverCard content={() => (onActivate ? null : <ThreadDetail t={t} />)}>
          <div className={`flex min-h-[2.4rem] items-center gap-x-2.5 gap-y-1 pl-1 pr-2 ${needsYou ? "flex-wrap py-2" : "py-1.5"}`}>
            <Edge status={t.status} label={STATUS_LABEL[t.status]} />
            {onSelect && (
              <input type="checkbox" className="shrink-0" checked={!!selected} onChange={(e) => onSelect(e.target.checked)} aria-label={`Select ${title}`} tabIndex={-1} />
            )}
            <SourceIcon source={t.source} className="h-3.5 w-3.5" />
            <button type="button" onClick={() => (onActivate ? onActivate(t) : setExpanded((v) => !v))} aria-expanded={needsYou ? expanded : undefined} className={`flex min-w-0 flex-1 items-baseline gap-2 text-left ${needsYou ? "flex-wrap gap-y-1" : ""}`} tabIndex={-1}>
              {needsYou ? (
                <>
                  <span className="min-w-0 flex-1 basis-48 text-sm font-semibold text-slate-900 [overflow-wrap:anywhere] group-hover:text-brand-700 dark:text-slate-100 dark:group-hover:text-brand-300">
                    {ask?.text || step || title}
                  </span>
                  <Deadline due={ask?.due} />
                </>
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
            <span className={`flex min-w-0 items-center gap-2 ${needsYou ? "basis-full pl-8 sm:pl-[3.75rem]" : "shrink-0"}`}>
              {needsYou && <span className="min-w-0 flex-1 truncate text-xs muted" title={title}>{title}</span>}
              {showProject && (
                <TopicChip
                  project={t.project}
                  client={t.client}
                  projectId={t.project_id}
                  clientId={t.client_id}
                  locked={t.project_locked || t.client_locked}
                  themes={t.themes ?? []}
                  label={title}
                  shortName={needsYou}
                  maxW={needsYou ? "max-w-[42%]" : compact ? "max-w-[30vw] sm:max-w-[12rem]" : "max-w-[30vw] sm:max-w-[20rem]"}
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
            {needsYou && (ask || step) ? (
              <div className="mt-1 flex flex-wrap items-baseline gap-2 text-sm [overflow-wrap:anywhere]">
                <span>{ask?.text || step}</span>
                <Deadline due={ask?.due} />
              </div>
            ) : !compact && t.summary && (
              <p className="reading mt-1 line-clamp-2 text-sm text-slate-700 [overflow-wrap:anywhere] dark:text-slate-300">{t.summary}</p>
            )}
            <div className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-slate-500 dark:text-slate-400">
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