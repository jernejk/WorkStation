import { CopilotChip, StartInCopilot, type CopilotTask } from "../components/CopilotStart";
import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, threadPath, topicPatch } from "../api/client";
import type { AskRef, AsksResponse, FollowupCheckJob, HiddenCounts, ItemState, ScheduleSettings, TaskItem, TidiedRef } from "../api/types";
import BulkBar, { useSelection } from "../components/BulkBar";
import EmptyState from "../components/EmptyState";
import LoadProblem from "../components/LoadProblem";
import SelectAll from "../components/SelectAll";
import SourceIcon from "../components/SourceIcon";
import TaskList from "../components/TaskList";
import { useDrawer } from "../components/ThreadDrawer";
import { ago, CLOSE_HINT } from "../lib/format";
import { TopicOptions, useTopics } from "../lib/topics";
import { useApi } from "../lib/useApi";
import { Avatars, moveFocus, short } from "../lib/ui";
import HoverCard from "../components/HoverCard";
import TopicChip from "../components/TopicChip";
import { LOCALE } from "../lib/locale";
import { useToast } from "../components/Toast";
import ReviewProposals, { PROPOSAL_TAG, SUGGESTED, bucket as reviewBucket } from "../components/ReviewProposals";
import { ReplyChip, TeamsReply } from "../components/TeamsReply";
import Schedule, { type ScheduleMode } from "../components/Schedule";
import { minutesLabel } from "../lib/schedule";
import NotConnected from "../components/NotConnected";
import { useDirectOutlook } from "../lib/outlook";

type Kind = "asks" | "mine" | "theirs";
type Selection = ReturnType<typeof useSelection>;

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

/** What a Check what I've done run found, in a sentence or two. */
function checkedText(o: NonNullable<FollowupCheckJob["outcome"]>): { text: string; bad: boolean } {
  if (o.error && !o.checked && o.failed) return { text: `The AI model didn't answer: ${o.error}. Try again in a few minutes.`, bad: true };
  const r = o.rules ?? {};
  const found = o.proposed + o.duplicates;
  const asked = (r.overdue ?? 0) + (r.did_it_happen ?? 0);
  const parts = [
    o.no_model
      ? "Without an AI model, WorkStation can only tidy by rule."
      : found
        ? `Found ${plural(found, "item")} that may be finished.`
        : o.checked
          ? `Checked ${plural(o.checked, "item")}: nothing looks finished yet.`
          : "Nothing new to check: nothing has come in about your items since they were last looked at.",
    asked ? `${plural(asked, "overdue item")} to answer.` : "",
    r.tidied ? `Tidied ${plural(r.tidied, "item")} whose moment had passed.` : "",
    r.merged ? `Merged ${plural(r.merged, "duplicate")}.` : "",
    o.failed ? `The AI model didn't answer for ${plural(o.failed, "item")}${o.error ? ` (${o.error})` : ""}.` : "",
    o.waiting ? `${plural(o.waiting, "more item")} to check: run it again.` : "",
  ];
  return { text: parts.filter(Boolean).join(" "), bad: false };
}

/** Check what I've done (#191): run the rules and the AI check now, instead of waiting for the next collection. */
function CheckDone({ onFinished }: { onFinished: (said: { text: string; bad: boolean } | null) => void }) {
  const [job, setJob] = useState<FollowupCheckJob | null>(null);
  const mine = useRef(false); // started from this page, so say what it found
  const finished = useRef(onFinished);
  finished.current = onFinished;

  useEffect(() => {
    api.get<FollowupCheckJob>("/api/followups/check").then((j) => {
      if (j.status === "running") {
        mine.current = true;
        setJob(j);
      }
    }, () => undefined);
  }, []);

  const running = job?.status === "running";
  useEffect(() => {
    if (!running) return;
    const t = window.setInterval(async () => {
      try {
        const j = await api.get<FollowupCheckJob>("/api/followups/check");
        setJob(j);
        if (j.status !== "running" && mine.current && j.outcome) {
          mine.current = false;
          finished.current(checkedText(j.outcome));
        }
      } catch {
        /* try again next tick */
      }
    }, 1200);
    return () => window.clearInterval(t);
  }, [running]);

  async function start() {
    finished.current(null);
    try {
      const j = await api.post<FollowupCheckJob>("/api/followups/check");
      mine.current = true;
      setJob(j);
    } catch (e) {
      finished.current({ text: (e as Error).message, bad: false });
    }
  }

  const label = !running ? "Check what I've done" : job?.step === "checking" && job.total ? `Checking ${job.done} of ${job.total}…` : "Checking…";
  return (
    <button
      type="button"
      className="btn-secondary h-8 py-0 text-sm"
      onClick={start}
      disabled={running}
      title="Look now at what's happened since each item was said, and suggest the ones that look finished. Nothing comes off a list until you say so."
    >
      {label}
    </button>
  );
}

const SECTIONS: { kind: Kind; title: string; blurb: string; accent: string; who?: "from" | "who" }[] = [
  {
    kind: "asks",
    title: "Asked of me",
    blurb: "Someone wants something specific from me.",
    accent: "border-l-amber-500 dark:border-l-amber-400",
    who: "from",
  },
  {
    kind: "mine",
    title: "I said I'd",
    blurb: "Things I promised to do.",
    accent: "border-l-brand-600 dark:border-l-brand-400",
  },
  {
    kind: "theirs",
    title: "Waiting on others",
    blurb: "Things other people said they'd do.",
    accent: "border-l-slate-400 dark:border-l-slate-500",
    who: "who",
  },
];

function hasDue(d?: string | null) {
  return !!d && !["null", "none"].includes(d.trim().toLowerCase());
}

type Group = "due" | "client" | "person";
type View = Kind | "tasks";

/** A due date as a date, if it is one ("2026-10-12", "12 Oct 2026"); free text stays text. */
function dueDate(d?: string | null): Date | null {
  if (!hasDue(d)) return null;
  const t = Date.parse(d!);
  return Number.isNaN(t) ? null : new Date(t);
}

function dueBucket(d?: string | null): [number, string] {
  if (!hasDue(d)) return [4, "No date"];
  const when = dueDate(d);
  if (!when) return [3, "Later"];
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const days = Math.round((when.getTime() - today.getTime()) / 86400000);
  if (days < 0) return [0, "Overdue"];
  if (days <= 7) return [1, "Due this week"];
  return [2, "Later"];
}

function dueLabel(d?: string | null): string {
  const when = dueDate(d);
  if (!when) return d ?? "";
  return when.toLocaleDateString(LOCALE, { weekday: "short", day: "numeric", month: "short" });
}

function AskDetail({ a, who }: { a: AskRef; who?: "from" | "who" }) {
  const person = who ? a[who] : null;
  return (
    <div className="space-y-1.5 text-sm">
      <div className="font-semibold text-slate-900 dark:text-white">{a.text}</div>
      <div className="flex flex-wrap items-center gap-1.5 text-xs muted">
        <SourceIcon source={a.source} className="h-3.5 w-3.5" />
        {person && <span>{person} ·</span>}
        <span>{a.title || "(no title)"}</span>
        <span>· {ago(a.ts)}</span>
      </div>
      {hasDue(a.due) && <div className="text-xs">Due {dueLabel(a.due)}</div>}
      {(a.client || a.project) && <div className="text-xs muted">{[a.client, a.project].filter(Boolean).join(" · ")}</div>}
    </div>
  );
}

const ITEM_ACTIONS: { state: ItemState; label: string; key: string; tip: string; said: string }[] = [
  { state: "done", label: "✓ Done", key: "c", tip: "I've done this one (c). Takes just this item off the list; the rest of the conversation stays.", said: "Done" },
  { state: "not_needed", label: "No longer needed", key: "n", tip: "This one doesn't need doing any more (n). Just this item; the rest of the conversation stays.", said: "No longer needed" },
  { state: "on_hold", label: "On hold", key: "h", tip: "Put this one aside for now (h). Bring it back any time from Done for you.", said: "On hold" },
];
const STILL_NEEDED = { state: "open" as ItemState, label: "Still needed", key: "s", tip: "Keep it on the list and stop asking (s).", said: "Still needed" };
const itemActions = (a: AskRef) => (a.proposal ? [STILL_NEEDED, ...ITEM_ACTIONS] : ITEM_ACTIONS);


/** "3 done · 1 on hold (hidden)", or nothing. */
function hiddenLine(h?: HiddenCounts): string {
  if (!h) return "";
  const parts = [
    h.done ? `${h.done} done` : "",
    h.not_needed ? `${h.not_needed} no longer needed` : "",
    h.on_hold ? `${h.on_hold} on hold` : "",
  ].filter(Boolean);
  return parts.length ? `${parts.join(" · ")} (hidden)` : "";
}

/** "Tidied for you (n)": what WorkStation took off this list, folded away, each with Undo (the same undo as Done for you). */
function Tidied({ rows, onUndone }: { rows: TidiedRef[]; onUndone: () => void }) {
  const { open } = useDrawer();
  const notify = useToast();
  const [busy, setBusy] = useState<number | null>(null);
  async function undo(r: TidiedRef) {
    if (r.action_id === null) return;
    setBusy(r.id);
    try {
      await api.post(`/api/actions/${r.action_id}/undo`);
      notify(`Back on the list: ${r.text.length > 80 ? `${r.text.slice(0, 79)}…` : r.text}`);
      onUndone();
    } catch (e) {
      notify(`Couldn't undo that. ${(e as Error).message}`, { kind: "error" });
    } finally {
      setBusy(null);
    }
  }
  return (
    <details className="px-3 pb-3 pt-2 text-xs">
      <summary className="cursor-pointer muted hover:text-brand-700" title="Items WorkStation took off this list because they look finished or were said twice. Everything it does is also on Done for you.">
        Tidied for you ({rows.length})
      </summary>
      <ul className="mt-2 space-y-2">
        {rows.map((r) => (
          <li key={r.id} className="flex items-start gap-2">
            <div className="min-w-0 flex-1">
              <div className="text-slate-700 line-through decoration-slate-300 dark:text-slate-300 dark:decoration-slate-600">{r.text}</div>
              <div className="muted">
                {r.reason}{" "}
                <button type="button" className="text-brand-700 hover:underline dark:text-brand-300" onClick={() => open(r.thread)}>
                  {r.title || "the conversation"}
                </button>
                {r.at && <> · {ago(r.at)}</>}
              </div>
            </div>
            {r.action_id !== null && (
              <button className="btn-secondary shrink-0 px-2.5 py-0.5 text-xs" disabled={busy === r.id} title="Put it back on the list" onClick={() => undo(r)}>
                Undo
              </button>
            )}
          </li>
        ))}
      </ul>
    </details>
  );
}

/** "~1h focus": the analysis's rough time for an item, muted so it never competes with the item itself. */
function Estimate({ minutes, focus }: { minutes: number; focus?: boolean | null }) {
  return (
    <span
      className="shrink-0 whitespace-nowrap rounded border border-slate-300 px-1.5 text-[11px] font-medium text-slate-500 dark:border-slate-600 dark:text-slate-400"
      title={`About ${minutesLabel(minutes, false)}${focus ? " of focused work" : ""}, estimated from the conversation`}
    >
      {minutesLabel(minutes)}
      {focus && <span className="ml-1 text-violet-600 dark:text-violet-300">focus</span>}
    </span>
  );
}

function AskRow({ a, kind, onClose, onItem, onReview, sel, onChanged, estimates }: { a: AskRef; kind: Kind; onClose: (key: string, status: string) => void; onItem: (a: AskRef, state: ItemState) => void; onReview: (a: AskRef) => void; sel: Selection; onChanged: () => void; estimates: boolean }) {
  const { open } = useDrawer();
  const [expanded, setExpanded] = useState(false);
  const [copilot, setCopilot] = useState(false);
  const [replying, setReplying] = useState(false);
  // Schedule… for just this item; `mode` "block" when opened with b.
  const [scheduling, setScheduling] = useState<{ mode?: ScheduleMode } | null>(null);
  const task: CopilotTask | null = kind === "theirs" ? null : { thread: a.thread, text: a.text, kind, due: a.due, from: a.from };
  const who = SECTIONS.find((s) => s.kind === kind)?.who;
  const person = who ? a[who] : null;
  const [bucket] = dueBucket(a.due);
  const edge = bucket === 0 ? "bg-red-500" : kind === "asks" ? "bg-amber-500" : kind === "mine" ? "bg-brand-500" : "bg-transparent";
  const onKey = (e: KeyboardEvent<HTMLLIElement>) => {
    if (e.target !== e.currentTarget || e.ctrlKey || e.metaKey || e.altKey) return;
    const row = e.currentTarget;
    const item = (state: ItemState) => () => {
      moveFocus(row, 1); // this row is about to go
      onItem(a, state);
    };
    const act: Record<string, () => void> = {
      j: () => moveFocus(row, 1),
      ArrowDown: () => moveFocus(row, 1),
      k: () => moveFocus(row, -1),
      ArrowUp: () => moveFocus(row, -1),
      Enter: () => setExpanded((v) => !v),
      o: () => open(a.thread),
      c: item("done"),
      n: item("not_needed"),
      h: item("on_hold"),
      s: () => a.proposal && onItem(a, "open"),
      r: () => a.proposal && onReview(a),
      e: () => onClose(a.thread, "done"),
      a: () => onClose(a.thread, "acknowledged"),
      d: () => onClose(a.thread, "dismissed"),
      x: () => sel.toggle(a.thread, !sel.has(a.thread)),
      // s is already Still needed here, so Schedule… (Block time) is b.
      b: () => setScheduling({ mode: "block" }),
      t: () => row.querySelector<HTMLButtonElement>("[data-topic-chip]")?.click(),
    };
    if (act[e.key]) {
      e.preventDefault();
      act[e.key]();
    }
  };
  return (
    <li data-row tabIndex={0} onKeyDown={onKey} className={`group rounded-lg outline-none focus-visible:ring-2 focus-visible:ring-brand-400 ${expanded ? "bg-slate-50 dark:bg-slate-700/40" : "hover:bg-slate-50 dark:hover:bg-slate-700/40"}`}>
      <HoverCard content={() => <AskDetail a={a} who={who} />}>
        <div className="flex min-h-[2.4rem] items-center gap-2.5 py-1.5 pl-1 pr-2">
          <span className={`w-[3px] shrink-0 self-stretch rounded ${edge}`} aria-hidden />
          <input type="checkbox" className="shrink-0" tabIndex={-1} checked={sel.has(a.thread)} onChange={(e) => sel.toggle(a.thread, e.target.checked)} aria-label={`Select: ${a.text}`} title="Selects the whole conversation" />
          <SourceIcon source={a.source} className="h-3.5 w-3.5" />
          <button type="button" tabIndex={-1} className="min-w-0 flex-1 truncate text-left text-sm font-medium text-slate-900 group-hover:text-brand-700 dark:text-slate-100 dark:group-hover:text-brand-300" onClick={() => setExpanded((v) => !v)}>
            {a.text}
          </button>
          {estimates && !!a.minutes && <Estimate minutes={a.minutes} focus={a.focus} />}
          {a.proposal && PROPOSAL_TAG[a.proposal.verdict] && (
            <button
              type="button"
              tabIndex={-1}
              onClick={() => onReview(a)}
              className={`shrink-0 rounded-full px-2 py-0.5 text-[11px] font-medium hover:ring-1 hover:ring-amber-400 ${SUGGESTED.has(a.proposal.verdict) ? "bg-amber-50 text-amber-700/80 dark:bg-amber-900/20 dark:text-amber-200/70" : "bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-200"}`}
              title={`${a.proposal.verdict === "duplicate_of" && a.proposal.duplicate_text ? `Same as “${a.proposal.duplicate_text}”. ` : ""}${a.proposal.reason} Click to review (r).`}
            >
              {PROPOSAL_TAG[a.proposal.verdict]}
            </button>
          )}
          {!!a.similar?.length && (
            <button type="button" tabIndex={-1} className="shrink-0 rounded-full bg-slate-100 px-2 py-0.5 text-[11px] text-slate-600 hover:bg-slate-200 dark:bg-slate-700 dark:text-slate-300" title="The same thing was said elsewhere too. Click to see where." onClick={() => setExpanded(true)}>
              +{a.similar.length} similar
            </button>
          )}
          <span className="flex shrink-0 items-center gap-2">
            <span className={`hidden items-center gap-1 ${expanded ? "" : "group-focus-within:flex group-hover:flex"}`} aria-label="This item">
              {itemActions(a).map((x) => (
                <button
                  key={x.state}
                  type="button"
                  tabIndex={-1}
                  title={x.tip}
                  className="rounded px-1.5 py-0.5 text-[11px] text-slate-500 hover:bg-slate-200 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-600 dark:hover:text-white"
                  onClick={() => onItem(a, x.state)}
                >
                  {x.label}
                </button>
              ))}
            </span>
            {task && a.copilot && <CopilotChip tool={a.copilot} onClick={() => setCopilot(true)} />}
            <button
              type="button"
              tabIndex={-1}
              onClick={(e) => (e.stopPropagation(), setScheduling({}))}
              title="Schedule: remind me, or block time to do it (b opens Block time)"
              aria-label={`Schedule: ${a.text}`}
              className={`hidden shrink-0 rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-700 hover:bg-slate-200 dark:bg-slate-700 dark:text-slate-200 ${expanded ? "!inline-flex" : "group-focus-within:inline-flex group-hover:inline-flex"}`}
            >
              ⏰
            </button>
            {(a.source === "chat" || a.source === "mail") && (
              <span className={`hidden ${expanded ? "!inline-flex" : "group-focus-within:inline-flex group-hover:inline-flex"}`}>
                <ReplyChip
                  title={a.source === "chat" ? "Reply in the Teams chat: WorkStation drafts it, you check it" : "Reply by email: WorkStation drafts it, you check it"}
                  onClick={() => (a.source === "chat" ? setReplying(true) : open(a.thread, { draft: true, about: a.text }))}
                />
              </span>
            )}
            <TopicChip
              project={a.project}
              client={a.client}
              projectId={a.project_id}
              clientId={a.client_id}
              label={a.title ?? a.text}
              onPick={async (p) => {
                await api.patch(threadPath(a.thread), topicPatch(p));
                onChanged();
              }}
            />
            {person && <Avatars names={[person]} />}
            {hasDue(a.due) && (
              <span className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${bucket === 0 ? "bg-red-100 text-red-700 dark:bg-red-900/40 dark:text-red-300" : "bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-200"}`}>
                {dueLabel(a.due)}
              </span>
            )}
            <span className="w-8 text-right text-xs tabular-nums text-slate-400" title={ago(a.ts)}>
              {short(a.ts)}
            </span>
          </span>
        </div>
      </HoverCard>
      {expanded && (
        <div className="flex flex-wrap items-center gap-1.5 pb-3 pl-12 pr-3 text-xs">
          <span className="muted">
            {person ? `${person} in ` : "In "}
            <button type="button" className="text-brand-700 hover:underline dark:text-brand-300" onClick={() => open(a.thread)}>
              {a.title || "the conversation"}
            </button>{" "}
            · {ago(a.ts)}
          </span>
          <span className="flex-1" />
          <button className="btn-secondary px-2.5 py-0.5 text-xs" onClick={() => setScheduling({})} title="Remind me about this item, or block time on my calendar to do it (b)">
            ⏰ Schedule…
          </button>
          {task && (
            <button className="btn-secondary px-2.5 py-0.5 text-xs" onClick={() => setCopilot(true)} title="A ready-made prompt for Copilot Chat or Cowork">
              ✨ Start in Copilot
            </button>
          )}
        </div>
      )}
      {expanded && a.proposal?.reason && (
        <div className="pb-2 pl-12 pr-3 text-xs text-amber-800 dark:text-amber-200">{a.proposal.reason}</div>
      )}
      {expanded && !!a.similar?.length && (
        <div className="pb-2 pl-12 pr-3 text-xs muted">
          Also said in{" "}
          {a.similar.map((x, i) => (
            <span key={x.id}>
              {i > 0 && ", "}
              <button type="button" className="text-brand-700 hover:underline dark:text-brand-300" title={x.text} onClick={() => open(x.thread)}>
                {x.title || "another conversation"}
              </button>
            </span>
          ))}
        </div>
      )}
      {expanded && (
        <div className="flex flex-wrap items-center gap-1.5 pb-3 pl-12 pr-3 text-xs">
          <span className="muted">This item:</span>
          {itemActions(a).map((x) => (
            <button key={x.state} className="btn-secondary px-2.5 py-0.5 text-xs" title={x.tip} onClick={() => onItem(a, x.state)}>
              {x.label}
            </button>
          ))}
          <span className="flex-1" />
          <span className="muted" title="These close the whole conversation, with everything listed from it. To clear just this item, use the buttons on the left.">
            Close conversation:
          </span>
          <button className="btn-secondary px-2.5 py-0.5 text-xs" title={`${CLOSE_HINT.done} (e)`} onClick={() => onClose(a.thread, "done")}>✓ Done</button>
          <button className="btn-secondary px-2.5 py-0.5 text-xs" title={`${CLOSE_HINT.acknowledged} (a)`} onClick={() => onClose(a.thread, "acknowledged")}>◎ Acknowledge</button>
          <button className="btn-secondary px-2.5 py-0.5 text-xs" title={`${CLOSE_HINT.dismissed} (d)`} onClick={() => onClose(a.thread, "dismissed")}>✕ Dismiss</button>
        </div>
      )}
      {copilot && task && <StartInCopilot task={task} onClose={() => setCopilot(false)} />}
      {replying && <TeamsReply thread={a.thread} title={a.title || "Chat"} about={a.text} onClose={() => setReplying(false)} />}
      {scheduling && <Schedule thread={a.thread} followup={a.id} mode={scheduling.mode} onClose={() => setScheduling(null)} />}
    </li>
  );
}

function groupKey(a: AskRef, by: Group, kind: Kind): [number | string, string] {
  if (by === "due") return dueBucket(a.due);
  if (by === "person") {
    const who = SECTIONS.find((s) => s.kind === kind)?.who;
    const p = (who && a[who]) || "Someone";
    return [p, p];
  }
  const label = a.client ?? (a.project ? a.project : "No client or topic");
  return [label === "No client or topic" ? "~" : label, label];
}

/** A row of options, one chosen. `big` is for the page's main switch (#114): larger, with each count as a badge. */
function Seg<T extends string>({ value, options, onChange, label, big = false }: { value: T; options: [T, string, number?, string?][]; onChange: (v: T) => void; label: string; big?: boolean }) {
  return (
    <span
      className={`inline-flex overflow-hidden rounded-lg border dark:border-slate-600 ${big ? "border-slate-300 text-sm font-medium shadow-sm" : "border-slate-200 text-xs"}`}
      role="group"
      aria-label={label}
    >
      {options.map(([v, text, count, tip]) => (
        <button
          key={v}
          type="button"
          title={tip}
          aria-pressed={value === v}
          onClick={() => onChange(v)}
          className={`inline-flex items-center gap-2 ${big ? "px-4 py-2" : "px-2.5 py-1"} ${value === v ? "bg-brand-600 text-white dark:bg-brand-500" : "text-slate-700 hover:bg-slate-100 dark:text-slate-200 dark:hover:bg-slate-700"}`}
        >
          {text}
          {count !== undefined && (
            <span
              className={`min-w-[1.5rem] rounded-full px-1.5 text-center text-xs font-semibold tabular-nums ${value === v ? "bg-white/25 text-white" : "bg-slate-200 text-slate-700 dark:bg-slate-600 dark:text-slate-100"}`}
            >
              {count}
            </span>
          )}
        </button>
      ))}
    </span>
  );
}

export default function AsksPage() {
  const [params, setParams] = useSearchParams();
  const project = params.get("project") ?? "";
  const client = params.get("client") ?? "";
  const { version, refresh } = useDrawer();
  const path = `/api/asks?days=30${project !== "" ? `&project_id=${project}` : ""}${client ? `&client_id=${client}` : ""}`;
  const { data, error, loading, loadedAt, reload } = useApi<AsksResponse>(path);
  const { topics, clients } = useTopics();
  const taskPath = `/api/tasks${client ? `?client_id=${client}` : project !== "" ? `?project_id=${project}` : ""}`;
  const taskList = useApi<TaskItem[]>(taskPath);
  const tasks = taskList.data;
  const direct = useDirectOutlook();
  const { data: app } = useApi<{ schedule?: ScheduleSettings }>("/api/settings/app");
  const estimates = !!app?.schedule?.time_estimates;
  const sel = useSelection(data ? [...new Set(SECTIONS.flatMap((s) => data[s.kind].map((a) => a.thread)))] : []);
  const [view, setView] = useState<View>(() => (localStorage.getItem("saw_asks_view") as View) || "asks");
  const [groupBy, setGroupBy0] = useState<Group>(() => (localStorage.getItem("saw_asks_group") as Group) || "due");
  const setGroupBy = (g: Group) => (localStorage.setItem("saw_asks_group", g), setGroupBy0(g));
  useEffect(() => localStorage.setItem("saw_asks_view", view), [view]);

  useEffect(() => {
    reload();
  }, [version, reload]);

  async function close(key: string, status: string) {
    await api.patch(threadPath(key), { status });
    refresh();
  }

  // Items I've just marked, hidden straight away rather than waiting for the reload.
  const notify = useToast();
  const [marked, setMarked] = useState<Set<number>>(new Set());
  const unmark = (id: number) => setMarked((m) => {
    const n = new Set(m);
    n.delete(id);
    return n;
  });
  async function markItem(a: AskRef, state: ItemState) {
    const keep = state === "open"; // "Still needed": stays on the list, just without the question
    if (!keep) setMarked((m) => new Set(m).add(a.id));
    let action: number | null = null;
    try {
      action = (await api.patch<{ action_id: number | null }>(`/api/followups/${a.id}`, { state })).action_id;
    } catch {
      unmark(a.id);
      notify("Couldn't change that item. Try again.", { kind: "error" });
      return;
    }
    reload();
    const said = [STILL_NEEDED, ...ITEM_ACTIONS].find((x) => x.state === state)?.said;
    notify(`${said}: ${a.text.length > 80 ? `${a.text.slice(0, 79)}…` : a.text}`, {
      id: `item-${a.id}`,
      ms: 8000,
      action: action === null ? undefined : {
        label: "Undo",
        // Same undo as on Done for you, so the log shows it too.
        run: async () => {
          try {
            await api.post(`/api/actions/${action}/undo`);
            unmark(a.id);
            reload();
          } catch (e) {
            notify(`Couldn't undo that. ${(e as Error).message}`, { kind: "error" });
          }
        },
      },
    });
  }

  const shown = (rows: AskRef[] = []) => rows.filter((a) => !marked.has(a.id));
  // No number until a list has loaded: 0 would say there's nothing to do.
  const count = (kind: Kind) => (data ? shown(data[kind]).length : undefined);
  const overdue = data ? shown(data.asks).filter((a) => dueBucket(a.due)[0] === 0).length : 0;
  const items = view === "tasks" || !data ? [] : shown(data[view]);
  const hidden = view === "tasks" ? "" : hiddenLine(data?.hidden?.[view]);
  const groups = (() => {
    const m = new Map<string, { order: number | string; label: string; rows: AskRef[] }>();
    for (const a of items) {
      const [order, label] = groupKey(a, groupBy, view as Kind);
      const g = m.get(label) ?? { order, label, rows: [] };
      g.rows.push(a);
      m.set(label, g);
    }
    return [...m.values()].sort((x, y) => (typeof x.order === "number" && typeof y.order === "number" ? x.order - y.order : String(x.order).localeCompare(String(y.order))));
  })();
  const [closedGroups, setClosedGroups] = useState<Set<string>>(new Set(["No date"]));
  const [checked, setChecked] = useState<{ text: string; bad: boolean } | null>(null);

  // Everything WorkStation has a suggestion or question about, across the three lists, "looks done" first.
  const [review, setReview] = useState<{ start: number | null } | null>(() => (params.get("review") ? { start: null } : null));
  const setReviewing = (id: number) => setReview({ start: id });
  const closeReview = () => {
    setReview(null);
    if (params.has("review")) {
      const p = new URLSearchParams(params);
      p.delete("review");
      setParams(p, { replace: true });
    }
  };
  const order = { done: 0, check: 1, overdue: 2 };
  const proposed = data
    ? SECTIONS.flatMap((s) => shown(data[s.kind]))
        .filter((a, i, all) => a.state === "proposed" && reviewBucket(a.proposal?.verdict) && all.findIndex((x) => x.id === a.id) === i)
        .sort((x, y) => order[reviewBucket(x.proposal?.verdict)!] - order[reviewBucket(y.proposal?.verdict)!])
    : [];
  const tally = { done: 0, overdue: 0, check: 0 };
  for (const a of proposed) tally[reviewBucket(a.proposal?.verdict)!] += 1;
  const tallyLine = [
    tally.done ? `${tally.done} look${tally.done === 1 ? "s" : ""} done` : "",
    tally.overdue ? `${tally.overdue} overdue` : "",
    tally.check ? `${tally.check} to check` : "",
  ].filter(Boolean).join(", ");

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900 dark:text-slate-100">Asked of me</h1>
          <p className="muted text-sm">
            {data && `${count("asks")} open${overdue ? ` · ${overdue} overdue` : ""} · ${count("mine")} I said I'd · `}
            {tasks && `${tasks.length} task${tasks.length === 1 ? "" : "s"} · `}
            {data || tasks ? "last" : "Last"} 30 days
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <CheckDone onFinished={(said) => (setChecked(said), said && (refresh(), reload()))} />
          <select
            className="input h-8 w-auto py-0 text-sm"
            aria-label="Client or topic"
            value={client ? `c${client}` : project}
            onChange={(e) => {
              const v = e.target.value;
              setParams(!v ? {} : v.startsWith("c") ? { client: v.slice(1) } : { project: v });
            }}
          >
            <option value="">Everything</option>
            <option value="0">No topic</option>
            {clients.length > 0 && (
              <optgroup label="Clients (all their topics)">
                {clients.map((c) => (
                  <option key={c.id} value={`c${c.id}`}>
                    {c.name}
                  </option>
                ))}
              </optgroup>
            )}
            <TopicOptions topics={topics} clients={clients} />
          </select>
        </div>
      </header>
      {checked && (
        <p role="status" className={`-mt-2 text-sm ${checked.bad ? "text-red-600 dark:text-red-400" : "muted"}`}>
          {checked.text}{" "}
          {!checked.bad && !review && proposed.length > 0 && (
            <button type="button" className="font-medium text-brand-700 hover:underline dark:text-brand-300" onClick={() => (setChecked(null), setReview({ start: null }))}>
              Review
            </button>
          )}
          {!checked.bad && (
            <>
              {" · "}
              <Link to="/settings#done-check" className="hover:underline" title="Settings: how keen WorkStation is to say something's finished">
                How keen it is
              </Link>
            </>
          )}
        </p>
      )}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Seg<View>
          big
          label="What to show"
          value={view}
          onChange={setView}
          options={[
            ["asks", "Asked of me", count("asks"), "Requests people have made of you that you haven't answered yet"],
            ["mine", "I said I'd", count("mine"), "Things you said you'd do, from your own messages"],
            ["theirs", "Waiting on others", count("theirs"), "Things others said they'd do, or you asked for and haven't had"],
            ["tasks", "Tasks", tasks?.length, "Your Planner tasks and To Do items, soonest due first"],
          ]}
        />
        {view !== "tasks" && (
          <Seg<Group>
            label="Group by"
            value={groupBy}
            onChange={setGroupBy}
            options={[
              ["due", "By due date", undefined, "Overdue first, then today, this week and later"],
              ["client", "By client", undefined, "Grouped by client and topic"],
              ["person", "By person", undefined, "Grouped by who asked, or who you're waiting on"],
            ]}
          />
        )}
      </div>
      {review && data ? (
        <ReviewProposals items={proposed} start={review.start} onClose={closeReview} onChanged={refresh} sure={data.done_check?.confirm_all} />
      ) : proposed.length > 0 && (
        <div className="card flex flex-wrap items-center justify-between gap-2 border-l-4 border-l-amber-400 px-4 py-2.5 text-sm">
          <span title="WorkStation looked at later messages and meetings for these items. Nothing changes until you say so.">{tallyLine}</span>
          <button className="btn-primary px-3 py-1 text-xs" onClick={() => setReview({ start: null })}>
            Review
          </button>
        </div>
      )}
      {view !== "tasks" && <NotConnected what="Teams chats and meeting recaps, so only email is read for requests and promises" />}
      {view !== "tasks" && <LoadProblem error={error} loadedAt={loadedAt} reload={reload} />}
      {view === "tasks" ? (
        <section className="card p-4" aria-label="Tasks">
          <p className="mb-1 text-sm muted">Planner tasks assigned to me and my To Do tasks, soonest due first.</p>
          <NotConnected what="Planner and To Do tasks" className="mb-2" />
          <LoadProblem className="my-2" error={taskList.error} loadedAt={taskList.loadedAt} reload={taskList.reload} />
          {tasks?.length ? <TaskList tasks={tasks} showWhere={!project && !client} /> : tasks && !direct && <EmptyState>No open tasks.</EmptyState>}
        </section>
      ) : !data ? (
        loading && <p className="muted text-sm">Loading…</p>
      ) : (
        <section className="card p-2" aria-label={SECTIONS.find((s) => s.kind === view)?.title}>
          {groups.length ? (
            groups.map((g) => {
              const shut = closedGroups.has(g.label);
              const keys = [...new Set(g.rows.map((a) => a.thread))];
              const picked = keys.filter((k) => sel.has(k)).length;
              return (
                <div key={g.label}>
                  <div className="flex items-center justify-between px-3 pb-1 pt-3">
                    <button
                      type="button"
                      className={`text-[11px] font-semibold uppercase tracking-wider ${g.label === "Overdue" ? "text-red-600 dark:text-red-400" : "text-slate-400"} hover:text-brand-700`}
                      aria-expanded={!shut}
                      onClick={() => setClosedGroups((s) => {
                        const n = new Set(s);
                        if (shut) n.delete(g.label);
                        else n.add(g.label);
                        return n;
                      })}
                    >
                      {shut ? "▸" : "▾"} {g.label} · {g.rows.length}
                    </button>
                    {!shut && keys.length > 1 && (
                      <SelectAll all={picked === keys.length} some={picked > 0 && picked < keys.length} onChange={(on) => sel.setMany(keys, on)} label={`Select all in ${g.label}`} />
                    )}
                  </div>
                  {!shut && (
                    <ul className="divide-y divide-slate-100 dark:divide-slate-700/40">
                      {g.rows.map((a) => (
                        <AskRow key={a.id} a={a} kind={view as Kind} onClose={close} onItem={markItem} onReview={(x) => setReviewing(x.id)} sel={sel} onChanged={refresh} estimates={estimates} />
                      ))}
                    </ul>
                  )}
                </div>
              );
            })
          ) : (
            <div className="p-3">
              <EmptyState>Nothing here.</EmptyState>
            </div>
          )}
          {hidden && (
            <p className="px-3 pb-2 pt-3 text-xs muted" title="Items you've marked yourself. They stay off the list while the conversation is open.">
              {hidden}
            </p>
          )}
          {!!data?.tidied?.[view]?.length && (
            <Tidied rows={data.tidied[view]} onUndone={reload} />
          )}
        </section>
      )}
      <BulkBar keys={sel.keys} onClear={sel.clear} />
    </div>
  );
}
