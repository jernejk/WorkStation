import { CopilotChip, StartInCopilot, type CopilotTask } from "../components/CopilotStart";
import { createRef, useEffect, useRef, useState, type KeyboardEvent, type RefObject } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, threadPath, topicPatch } from "../api/client";
import type { AskRef, AsksResponse, FollowupCheckJob, HiddenCounts, ItemState, ScheduleSettings, TaskItem, TidiedRef } from "../api/types";
import EmptyState from "../components/EmptyState";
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
import { CheckEvidence, CheckNotice } from "../components/CheckEvidence";
import ReviewProposals, { PROPOSAL_TAG, SUGGESTED, bucket as reviewBucket } from "../components/ReviewProposals";
import { ReplyChip, TeamsReply } from "../components/TeamsReply";
import Schedule, { type ScheduleMode } from "../components/Schedule";
import { minutesLabel } from "../lib/schedule";

type Kind = "asks" | "mine" | "theirs";

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

/** What a Check what I've done run found, in a sentence or two. */
function checkedText(o: NonNullable<FollowupCheckJob["outcome"]>): { text: string; bad: boolean } {
  if (o.error && !o.checked && !o.invalid && o.failed) return { text: `The AI model didn't answer: ${o.error}. Try again in a few minutes.`, bad: true };
  const r = o.rules ?? {};
  const asked = (r.overdue ?? 0) + (r.did_it_happen ?? 0);
  const parts = [
    o.no_model
      ? "Without an AI model, WorkStation can only tidy by rule."
      : o.checked
        ? `Checked ${plural(o.checked, "item")}. ${o.proposed + o.duplicates ? `${o.proposed + o.duplicates} to review.` : "No new suggestions."}`
        : o.invalid || o.failed ? "" : "Nothing new to check.",
    o.invalid ? `${plural(o.invalid, "incomplete check")}. The AI reply was missing or unusable. Try again with Check what I've done.` : "",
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
      mine.current = j.status === "running";
      setJob(j);
      if (!mine.current && j.outcome) finished.current(checkedText(j.outcome));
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

const DONE_ITEM = { state: "done" as const, label: "Mark item done", tip: "Mark this item done (c)", said: "Item marked done" };
const ITEM_ACTIONS: { state: ItemState; label: string; tip: string; said: string }[] = [
  { state: "not_needed", label: "No longer needed", tip: "Mark this item no longer needed (n)", said: "Item marked no longer needed" },
  { state: "on_hold", label: "On hold", tip: "Put this item on hold (h)", said: "Item put on hold" },
];
const STILL_NEEDED = { state: "open" as const, label: "Still needed", tip: "Keep this item on the list and stop asking (s)", said: "Item kept on the list" };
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

function AskRow({ a, kind, onClose, onItem, onReview, onChanged, estimates }: { a: AskRef; kind: Kind; onClose: (key: string, status: string) => void; onItem: (a: AskRef, state: ItemState) => void; onReview: (a: AskRef) => void; onChanged: () => void; estimates: boolean }) {
  const { open } = useDrawer();
  const row = useRef<HTMLLIElement>(null);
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
  function focusAfterRemoval(wholeConversation: boolean) {
    const el = row.current;
    const list = el?.closest("section");
    if (!el || !list || !el.contains(document.activeElement)) return;
    // There may be several asks from this conversation, even in different groups.
    const rows = Array.from(list.querySelectorAll<HTMLElement>("[data-row]"));
    const i = rows.indexOf(el);
    const stays = (other: HTMLElement) => !wholeConversation || other.dataset.thread !== a.thread;
    const next = rows.slice(i + 1).find(stays) ?? rows.slice(0, i).reverse().find(stays);
    (next ?? list).focus({ preventScroll: !next });
  }
  function changeItem(state: ItemState) {
    if (state !== "open") focusAfterRemoval(false);
    onItem(a, state);
  }
  function closeConversation(status: string) {
    focusAfterRemoval(true);
    onClose(a.thread, status);
  }
  const onKey = (e: KeyboardEvent<HTMLLIElement>) => {
    if (e.target !== e.currentTarget || e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.repeat && ["c", "n", "h", "s"].includes(e.key)) return;
    const row = e.currentTarget;
    const act: Record<string, () => void> = {
      j: () => moveFocus(row, 1),
      ArrowDown: () => moveFocus(row, 1),
      k: () => moveFocus(row, -1),
      ArrowUp: () => moveFocus(row, -1),
      Enter: () => setExpanded((v) => !v),
      o: () => open(a.thread),
      c: () => changeItem("done"),
      n: () => changeItem("not_needed"),
      h: () => changeItem("on_hold"),
      s: () => a.proposal && changeItem("open"),
      r: () => a.proposal && onReview(a),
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
    <li ref={row} data-row data-thread={a.thread} tabIndex={0} onKeyDown={onKey} className={`group rounded-lg outline-none focus-visible:ring-2 focus-visible:ring-brand-400 ${expanded ? "bg-slate-50 dark:bg-slate-700/40" : "hover:bg-slate-50 dark:hover:bg-slate-700/40"}`}>
      <HoverCard content={() => <AskDetail a={a} who={who} />}>
        <div className="grid min-h-[2.4rem] grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 gap-y-1 py-1.5 pl-1 pr-2 xl:grid-cols-[minmax(0,1fr)_auto_auto]">
          <div className="flex min-w-0 items-center gap-2">
            <span className={`w-[3px] shrink-0 self-stretch rounded ${edge}`} aria-hidden />
            <SourceIcon source={a.source} className="h-3.5 w-3.5 shrink-0" />
            <button
              id={`ask-${a.id}`}
              type="button"
              aria-expanded={expanded}
              className={`min-w-0 flex-1 break-words text-left text-sm font-medium text-slate-900 group-hover:text-brand-700 dark:text-slate-100 dark:group-hover:text-brand-300 ${expanded || a.check_notice ? "" : "sm:truncate"}`}
              onClick={() => setExpanded((v) => !v)}
            >
              {a.text}
            </button>
          </div>
          <button
            type="button"
            aria-describedby={`ask-${a.id}`}
            className="btn-secondary px-2.5 py-1 text-xs xl:col-start-3 xl:row-start-1"
            title={DONE_ITEM.tip}
            onClick={() => changeItem("done")}
          >
            {DONE_ITEM.label}
          </button>
          <span className="col-span-2 flex min-w-0 flex-wrap items-center gap-1.5 sm:pl-8 xl:col-span-1 xl:col-start-2 xl:row-start-1 xl:max-w-xl xl:justify-end xl:pl-0">
            {estimates && !!a.minutes && <Estimate minutes={a.minutes} focus={a.focus} />}
            {a.proposal && PROPOSAL_TAG[a.proposal.verdict] && (
              <button
                type="button"
                onClick={() => onReview(a)}
                className={`shrink-0 rounded-full px-2 py-0.5 text-[11px] font-medium hover:ring-1 hover:ring-amber-400 ${SUGGESTED.has(a.proposal.verdict) ? "bg-amber-50 text-amber-700/80 dark:bg-amber-900/20 dark:text-amber-200/70" : "bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-200"}`}
                title={`${a.proposal.verdict === "duplicate_of" && a.proposal.duplicate_text ? `Same as “${a.proposal.duplicate_text}”. ` : ""}${a.proposal.reason} Click to review (r).`}
              >
                {PROPOSAL_TAG[a.proposal.verdict]}
              </button>
            )}
            {!!a.similar?.length && (
              <button type="button" className="shrink-0 rounded-full bg-slate-100 px-2 py-0.5 text-[11px] text-slate-600 hover:bg-slate-200 dark:bg-slate-700 dark:text-slate-300" title="The same thing was said elsewhere too. Click to see where." onClick={() => setExpanded(true)}>
                +{a.similar.length} similar
              </button>
            )}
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
              maxW="max-w-full sm:max-w-[18rem]"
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
        <div className="flex flex-wrap items-center gap-1.5 px-3 pb-3 text-xs sm:pl-8">
          <span className="min-w-0 break-words muted">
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
      {a.check_notice && !(expanded && reviewBucket(a.proposal?.verdict) === "done") && (
        <div className="px-3 pb-2 sm:pl-8"><CheckNotice notice={a.check_notice} /></div>
      )}
      {expanded && a.proposal && (
        <div className="px-3 pb-2 sm:pl-8">
          {a.proposal.verdict === "done" || a.proposal.verdict === "not_needed"
            ? <CheckEvidence item={a} />
            : <p className="text-xs text-amber-800 dark:text-amber-200">{a.proposal.reason}</p>}
        </div>
      )}
      {expanded && !!a.similar?.length && (
        <div className="px-3 pb-2 text-xs muted sm:pl-8">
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
        <div className="space-y-2 px-3 pb-3 text-xs sm:pl-8">
          <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="This item">
            {itemActions(a).map((x) => (
              <button key={x.state} className="btn-secondary px-2.5 py-0.5 text-xs" title={x.tip} onClick={() => changeItem(x.state)}>
                {x.label}
              </button>
            ))}
          </div>
          <details>
            <summary className="w-fit cursor-pointer font-medium muted hover:text-brand-700">Conversation actions</summary>
            <p className="mb-1.5 mt-1 muted">These actions clear all this conversation’s items from your lists.</p>
            <div className="flex flex-wrap gap-1.5">
              <button className="btn-secondary px-2.5 py-0.5 text-xs" title={CLOSE_HINT.done} onClick={() => closeConversation("done")}>Mark conversation done</button>
              <button className="btn-secondary px-2.5 py-0.5 text-xs" title={CLOSE_HINT.acknowledged} onClick={() => closeConversation("acknowledged")}>Acknowledge conversation</button>
              <button className="btn-secondary px-2.5 py-0.5 text-xs" title={CLOSE_HINT.dismissed} onClick={() => closeConversation("dismissed")}>Dismiss conversation</button>
            </div>
          </details>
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
      className={`max-w-full overflow-hidden rounded-lg border dark:border-slate-600 ${big ? "grid grid-cols-2 border-slate-300 text-sm font-medium shadow-sm sm:inline-flex sm:flex-wrap" : "inline-flex flex-wrap border-slate-200 text-xs"}`}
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
          className={`inline-flex items-center gap-2 text-left focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-brand-400 ${big ? "px-3 py-2 sm:px-4" : "px-2.5 py-1"} ${value === v ? "bg-brand-600 text-white dark:bg-brand-500" : "text-slate-700 hover:bg-slate-100 dark:text-slate-200 dark:hover:bg-slate-700"}`}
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
  const { data, error, loading, reload } = useApi<AsksResponse>(path);
  const { topics, clients } = useTopics();
  const taskPath = `/api/tasks${client ? `?client_id=${client}` : project !== "" ? `?project_id=${project}` : ""}`;
  const { data: tasks, loading: tasksLoading, error: tasksError, reload: reloadTasks } = useApi<TaskItem[]>(taskPath);
  const { data: app } = useApi<{ schedule?: ScheduleSettings }>("/api/settings/app");
  const estimates = !!app?.schedule?.time_estimates;
  const requested = params.get("view") ?? localStorage.getItem("saw_asks_view");
  const view: View = requested === "mine" || requested === "theirs" || requested === "tasks" ? requested : "asks";
  const setView = (v: View) => {
    setClosedGroups(new Set());
    const next = new URLSearchParams(params);
    next.set("view", v);
    setParams(next, { replace: true });
  };
  const [groupBy, setGroupBy0] = useState<Group>(() => (localStorage.getItem("saw_asks_group") as Group) || "due");
  const setGroupBy = (g: Group) => (localStorage.setItem("saw_asks_group", g), setGroupBy0(g));
  useEffect(() => localStorage.setItem("saw_asks_view", view), [view]);

  // useApi already loads on mount and filter changes.
  const lastVersion = useRef(version);
  useEffect(() => {
    if (version !== lastVersion.current) {
      lastVersion.current = version;
      reload();
    }
  }, [version, reload]);

  const notify = useToast();
  async function close(key: string, status: string) {
    try {
      await api.patch(threadPath(key), { status });
      refresh();
    } catch {
      notify("Couldn't update the conversation. Try again.", { kind: "error" });
    }
  }

  // Items I've just marked, hidden straight away rather than waiting for the reload.
  const [marked, setMarked] = useState<Set<number>>(new Set());
  const unmark = (id: number) => setMarked((m) => {
    const n = new Set(m);
    n.delete(id);
    return n;
  });
  // Use the notice's actual button so dismissal and expiry also retire the shortcut.
  const latestUndo = useRef<RefObject<HTMLButtonElement> | null>(null);
  function undoKey(e: KeyboardEvent<HTMLElement>) {
    if (e.key !== "u" || e.repeat || e.ctrlKey || e.altKey || e.metaKey) return;
    if (e.target !== e.currentTarget && !(e.target as HTMLElement).matches("[data-row]")) return;
    latestUndo.current?.current?.click();
  }
  async function markItem(a: AskRef, state: ItemState) {
    // Replies can arrive out of order. Never redirect u to a previous action.
    const undo = createRef<HTMLButtonElement>();
    latestUndo.current = undo;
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
    const said = [DONE_ITEM, STILL_NEEDED, ...ITEM_ACTIONS].find((x) => x.state === state)?.said;
    notify(`${said}: ${a.text.length > 80 ? `${a.text.slice(0, 79)}…` : a.text}`, {
      id: `item-${a.id}`,
      ms: 12000,
      action: action === null ? undefined : {
        label: "Undo",
        buttonRef: undo,
        // Same undo as on Done for you, so the log shows it too.
        run: async () => {
          try {
            await api.post(`/api/actions/${action}/undo`);
            unmark(a.id);
            refresh();
            notify("Item restored", { id: `item-${a.id}` });
          } catch (e) {
            notify(`Couldn't undo that. ${(e as Error).message}`, { kind: "error" });
          }
        },
      },
    });
  }

  const shown = (rows: AskRef[] = []) => rows.filter((a) => !marked.has(a.id));
  const counts = {
    asks: data ? shown(data.asks).length : undefined,
    mine: data ? shown(data.mine).length : undefined,
    theirs: data ? shown(data.theirs).length : undefined,
    tasks: tasksLoading || tasksError ? undefined : tasks?.length,
  };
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
  const [closedGroups, setClosedGroups] = useState<Set<string>>(new Set());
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
  const tally = { done: 0, not_needed: 0, overdue: 0, check: 0 };
  for (const a of proposed) {
    const v = a.proposal!.verdict;
    tally[v === "not_needed" ? v : reviewBucket(v)!] += 1;
  }
  const preview = proposed.find((a) => reviewBucket(a.proposal?.verdict) === "done");
  const incomplete = data ? SECTIONS.flatMap((s) => shown(data[s.kind])).filter((a) => a.check_notice?.kind === "invalid") : [];
  const tallyLine = [
    tally.done ? `${tally.done} look${tally.done === 1 ? "s" : ""} done` : "",
    tally.not_needed ? `${tally.not_needed} may no longer be needed` : "",
    tally.overdue ? `${tally.overdue} overdue` : "",
    tally.check ? `${tally.check} to check` : "",
  ].filter(Boolean).join(", ");

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900 dark:text-slate-100">Asked of me</h1>
          <p className="muted text-sm">
            Requests, promises and waiting items from the last 30 days · All open tasks
          </p>
        </div>
        <div className="flex min-w-0 max-w-full flex-wrap items-center gap-2">
          <CheckDone onFinished={(said) => (setChecked(said), said && refresh())} />
          <select
            className="input h-8 w-auto max-w-full py-0 text-sm"
            aria-label="Client or topic"
            value={client ? `c${client}` : project}
            onChange={(e) => {
              const v = e.target.value;
              setClosedGroups(new Set());
              setParams(!v ? { view } : v.startsWith("c") ? { view, client: v.slice(1) } : { view, project: v });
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
            ["asks", "Requests", counts.asks, "Requests people have made of you that you haven't answered yet"],
            ["mine", "My promises", counts.mine, "Things you said you'd do, from your own messages"],
            ["theirs", "Waiting on others · items", counts.theirs, "Things others said they'd do, or you asked for and haven't had"],
            ["tasks", "Tasks", counts.tasks, "Your Planner tasks and To Do items, soonest due first"],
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
        <section aria-label="Review suggestions" className="card space-y-3 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
              <h2 className="font-semibold">Ready for review</h2>
              <span className="text-sm muted">{tallyLine}</span>
            </div>
            <button className="btn-primary px-4 py-1.5 text-sm" onClick={() => setReview({ start: preview?.id ?? null })}>
              Review
            </button>
          </div>
          {preview && (
            <div className="space-y-2">
              <div className="text-sm font-medium [overflow-wrap:anywhere]">{preview.text}</div>
              <CheckEvidence item={preview} />
            </div>
          )}
          <p className="text-xs muted">These items stay on your lists until you decide.</p>
        </section>
      )}
      {incomplete.length > 0 && !review && (
        <details className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-2 text-sm text-amber-900 dark:border-amber-900 dark:bg-amber-900/20 dark:text-amber-100">
          <summary className="cursor-pointer font-medium">{plural(incomplete.length, "incomplete check")} · Still open</summary>
          <p className="mt-2">The AI reply was missing or unusable. Use <strong>Check what I've done</strong> to try again.</p>
          <ul className="mt-1 list-disc pl-5 [overflow-wrap:anywhere]">{incomplete.map((a) => <li key={a.id}>{a.text}</li>)}</ul>
        </details>
      )}
      {view !== "tasks" && error && (
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <p role="alert" className="text-red-700 dark:text-red-300">{data ? "Couldn't refresh your lists." : "Couldn't load your lists."}</p>
          <button type="button" className="btn-secondary px-2.5 py-1 text-xs" onClick={reload}>Retry</button>
        </div>
      )}
      {view === "tasks" ? (
        <section className="card p-4" aria-label="Tasks">
          <p className="mb-1 text-sm muted">Planner tasks assigned to me and my To Do tasks, soonest due first.</p>
          {tasksLoading ? (
            <p role="status" className="py-3 text-sm muted">Loading tasks…</p>
          ) : tasksError ? (
            <div className="flex flex-wrap items-center gap-2 py-3 text-sm">
              <p role="alert" className="text-red-700 dark:text-red-300">Couldn't load tasks.</p>
              <button type="button" className="btn-secondary px-2.5 py-1 text-xs" onClick={reloadTasks}>Retry</button>
            </div>
          ) : tasks?.length ? (
            <TaskList tasks={tasks} showWhere={!project && !client} />
          ) : (
            tasks && <EmptyState>No open tasks.</EmptyState>
          )}
        </section>
      ) : !data ? (
        loading && <p role="status" className="muted text-sm">Loading…</p>
      ) : (
        <section className="card p-2" tabIndex={-1} onKeyDown={undoKey} aria-label={SECTIONS.find((s) => s.kind === view)?.title}>
          {groups.length ? (
            groups.map((g) => {
              const shut = closedGroups.has(g.label);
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
                  </div>
                  {!shut && (
                    <ul className="divide-y divide-slate-100 dark:divide-slate-700/40">
                      {g.rows.map((a) => (
                        <AskRow key={a.id} a={a} kind={view as Kind} onClose={close} onItem={markItem} onReview={(x) => setReviewing(x.id)} onChanged={refresh} estimates={estimates} />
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
    </div>
  );
}
