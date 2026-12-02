import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { api } from "../api/client";
import type { AskRef, Evidence } from "../api/types";
import { LOCALE } from "../lib/locale";
import { useDrawer } from "./ThreadDrawer";
import { useToast } from "./Toast";

export type Answer = "done" | "not_needed" | "on_hold" | "not_yet" | "same" | "different";

/** The tag shown on a list row, faded for what the evidence suggests, solid for a question. */
export const PROPOSAL_TAG: Record<string, string> = {
  overdue: "Overdue: done or still needed?",
  did_it_happen: "Did this happen?",
  done: "Looks done",
  not_needed: "Looks not needed",
  on_hold: "On hold?",
  duplicate_of: "Same as …",
};
export const SUGGESTED = new Set(["done", "not_needed", "on_hold", "duplicate_of"]);

/** What each list item counts as on the review card. */
export function bucket(verdict?: string): "done" | "overdue" | "check" | null {
  if (verdict === "done" || verdict === "not_needed") return "done";
  if (verdict === "overdue") return "overdue";
  if (verdict === "did_it_happen" || verdict === "on_hold" || verdict === "duplicate_of") return "check";
  return null;
}

const clip = (t: string, n = 80) => (t.length > n ? `${t.slice(0, n - 1)}…` : t);

function headline(a: AskRef): string {
  const p = a.proposal!;
  switch (p.verdict) {
    case "done":
      return "This looks done.";
    case "not_needed":
      return "This looks like it's no longer needed.";
    case "on_hold":
      return p.condition ? `This looks on hold ${p.condition.replace(/^(on hold\s*)/i, "")}.` : "This looks on hold.";
    case "duplicate_of":
      return `This looks like the same thing as “${clip(p.duplicate_text ?? "another item", 120)}”.`;
    case "overdue":
      return "This is overdue. Is it done, or still needed?";
    case "did_it_happen":
      return "Did this happen?";
    default:
      return "WorkStation has a question about this.";
  }
}

function when(e: Evidence): string {
  const t = e.when ?? e.ts;
  if (!t) return "";
  const d = new Date(t);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleDateString(LOCALE, { weekday: "short", day: "numeric", month: "short" });
}

type Btn = { answer: Answer; label: string; key: string; tip: string; said: string };
const ANSWERS: Btn[] = [
  { answer: "done", label: "✓ Done", key: "c", tip: "Yes, it's done (c)", said: "Done" },
  { answer: "not_yet", label: "Not yet", key: "s", tip: "Keep it on the list. WorkStation only asks again if something new turns up (s).", said: "Not yet" },
  { answer: "not_needed", label: "No longer needed", key: "n", tip: "It doesn't need doing any more (n)", said: "No longer needed" },
  { answer: "on_hold", label: "On hold", key: "h", tip: "Put it aside for now (h)", said: "On hold" },
];
const SAME: Btn[] = [
  { answer: "same", label: "Yes, same thing", key: "y", tip: "Fold it into the other item (y)", said: "Same thing" },
  { answer: "different", label: "No, different", key: "n", tip: "Keep both. WorkStation won't suggest this pair again (n).", said: "Kept separate" },
];

/** Steps through the items WorkStation has a suggestion or question about, with the evidence, one at a time.
 * `sure`: the confidences Done all takes (high, or medium as well when the check is set to Keen). */
export default function ReviewProposals({ items, start, onClose, onChanged, sure: confident = ["high"] }: { items: AskRef[]; start?: number | null; onClose: () => void; onChanged: () => void; sure?: string[] }) {
  const { open } = useDrawer();
  const notify = useToast();
  const ref = useRef<HTMLElement>(null);
  const [answered, setAnswered] = useState<Set<number>>(new Set());
  const left = items.filter((a) => !answered.has(a.id));
  const [at, setAt] = useState<number | null>(start ?? null);
  const idx = Math.max(0, left.findIndex((a) => a.id === at));
  const a = left[idx];
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (start != null) setAt(start);
    ref.current?.focus();
  }, [start]);

  async function answer(b: Btn) {
    if (!a || busy) return;
    setBusy(true);
    try {
      const r = await api.post<{ action_id: number | null }>(`/api/followups/${a.id}/review`, { answer: b.answer });
      setAnswered((s) => new Set(s).add(a.id));
      setAt(left[idx + 1]?.id ?? left[idx - 1]?.id ?? null);
      onChanged();
      notify(`${b.said}: ${clip(a.text)}`, {
        id: `item-${a.id}`,
        ms: 8000,
        action: r.action_id === null ? undefined : {
          label: "Undo",
          run: async () => {
            try {
              await api.post(`/api/actions/${r.action_id}/undo`);
              setAnswered((s) => {
                const n = new Set(s);
                n.delete(a.id);
                return n;
              });
              onChanged();
            } catch (e) {
              notify(`Couldn't undo that. ${(e as Error).message}`, { kind: "error" });
            }
          },
        },
      });
    } catch (e) {
      notify(`Couldn't save that. ${(e as Error).message}`, { kind: "error" });
    } finally {
      setBusy(false);
      ref.current?.focus();
    }
  }

  const sure = left.filter((x) => x.proposal?.verdict === "done" && confident.includes(x.proposal.confidence ?? ""));
  async function doneAll() {
    if (!sure.length || !window.confirm(`Mark ${sure.length} item${sure.length === 1 ? "" : "s"} as done? These are the ones the evidence shows most clearly. You can undo them here or in Done for you.`)) return;
    try {
      const r = await api.post<{ count: number; action_ids: number[]; ids: number[] }>("/api/followups/done-all", { ids: sure.map((x) => x.id) });
      setAnswered((s) => new Set([...s, ...r.ids]));
      onChanged();
      notify(`Marked ${r.count} as done.`, {
        id: "done-all",
        ms: 10000,
        action: r.action_ids.length ? {
          label: "Undo all",
          run: async () => {
            for (const id of r.action_ids) await api.post(`/api/actions/${id}/undo`).catch(() => undefined);
            setAnswered((s) => new Set([...s].filter((x) => !r.ids.includes(x))));
            onChanged();
          },
        } : undefined,
      });
    } catch (e) {
      notify(`Couldn't do that. ${(e as Error).message}`, { kind: "error" });
    }
  }

  const buttons = a?.proposal?.verdict === "duplicate_of" ? SAME : ANSWERS;
  const onKey = (e: KeyboardEvent<HTMLElement>) => {
    if (e.ctrlKey || e.metaKey || e.altKey || (e.target as HTMLElement).tagName === "INPUT") return;
    const move = (d: number) => setAt(left[Math.min(left.length - 1, Math.max(0, idx + d))]?.id ?? null);
    const b = buttons.find((x) => x.key === e.key);
    const act: Record<string, () => void> = {
      j: () => move(1),
      ArrowRight: () => move(1),
      k: () => move(-1),
      ArrowLeft: () => move(-1),
      o: () => a && open(a.thread),
      Escape: onClose,
    };
    if (b) {
      e.preventDefault();
      answer(b);
    } else if (act[e.key]) {
      e.preventDefault();
      act[e.key]();
    }
  };

  return (
    <section ref={ref} tabIndex={-1} onKeyDown={onKey} aria-label="Review" className="card space-y-3 p-4 outline-none">
      <div className="flex items-center justify-between gap-3">
        <h2 className="text-base font-semibold">
          Review {left.length ? <span className="text-sm font-normal muted">· {idx + 1} of {left.length}</span> : null}
        </h2>
        <span className="flex items-center gap-2">
          {sure.length > 1 && (
            <button className="btn-secondary px-2.5 py-0.5 text-xs" title="Mark every item that clearly looks done as done, after you confirm" onClick={doneAll}>
              Done all ({sure.length})
            </button>
          )}
          <button type="button" className="text-slate-400 hover:text-slate-700 dark:hover:text-slate-200" onClick={onClose} aria-label="Close review" title="Close (Esc)">
            ✕
          </button>
        </span>
      </div>
      {!a ? (
        <p className="text-sm muted">Nothing left to review.</p>
      ) : (
        <>
          <div>
            <div className="font-medium text-slate-900 dark:text-white">{a.text}</div>
            <div className="text-xs muted">
              {a.from || a.who ? `${a.from || a.who} in ` : "In "}
              <button type="button" className="text-brand-700 hover:underline dark:text-brand-300" onClick={() => open(a.thread)} title="Open the conversation (o)">
                {a.title || "the conversation"}
              </button>
            </div>
          </div>
          <div className="rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:bg-amber-900/30 dark:text-amber-100">
            <div className="font-medium">{headline(a)}</div>
            {a.proposal?.reason && <div className="mt-0.5">{a.proposal.reason}</div>}
          </div>
          {!!a.proposal?.evidence?.length && (
            <ul className="space-y-1.5 text-sm">
              {a.proposal.evidence.map((e, i) => (
                <li key={i} className="border-l-2 border-slate-200 pl-2 dark:border-slate-600">
                  <div className="text-xs muted">
                    {[e.kind === "meeting" ? "Meeting" : e.who, when(e)].filter(Boolean).join(" · ")}
                    {e.thread_key && (
                      <>
                        {" · "}
                        <button type="button" className="text-brand-700 hover:underline dark:text-brand-300" onClick={() => open(e.thread_key!)}>
                          {e.title || "open the conversation"}
                        </button>
                      </>
                    )}
                  </div>
                  <div className="whitespace-pre-line text-slate-700 dark:text-slate-200">“{e.quote}”</div>
                </li>
              ))}
            </ul>
          )}
          <div className="flex flex-wrap items-center gap-1.5">
            {buttons.map((b) => (
              <button key={b.answer} className="btn-secondary px-2.5 py-1 text-xs" disabled={busy} title={b.tip} onClick={() => answer(b)}>
                {b.label}
              </button>
            ))}
            <span className="flex-1" />
            <span className="text-xs muted">j / k to move · Esc to close</span>
          </div>
        </>
      )}
    </section>
  );
}
