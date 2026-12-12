import { createRef, useRef, useState, type KeyboardEvent, type RefObject } from "react";
import { api } from "../api/client";
import type { AskRef, ItemState } from "../api/types";
import { CheckEvidence, CheckNotice } from "./CheckEvidence";
import { useDrawer } from "./ThreadDrawer";
import { useToast } from "./Toast";

export const DONE_ITEM = { state: "done" as const, label: "Mark item done", tip: "Mark this item done (c)", said: "Item marked done" };
const ITEM_ACTIONS: { state: ItemState; label: string; tip: string; said: string }[] = [
  { state: "not_needed", label: "No longer needed", tip: "Mark this item no longer needed (n)", said: "Item marked no longer needed" },
  { state: "on_hold", label: "On hold", tip: "Put this item on hold (h)", said: "Item put on hold" },
];
const STILL_NEEDED = { state: "open" as const, label: "Still needed", tip: "Keep this item on the list and stop asking (s)", said: "Item kept on the list" };
const itemActions = (a: AskRef) => (a.proposal ? [STILL_NEEDED, ...ITEM_ACTIONS] : ITEM_ACTIONS);

export function ItemActions({ item, onChange, includeDone = false }: {
  item: AskRef;
  onChange: (state: ItemState) => void;
  includeDone?: boolean;
}) {
  const actions = itemActions(item);
  return (
    <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="This item">
      {(includeDone ? [DONE_ITEM, ...actions] : actions).map((x) => (
        <button key={x.state} type="button" className="btn-secondary px-2.5 py-0.5 text-xs" title={x.tip} onClick={() => onChange(x.state)}>
          {x.label}
        </button>
      ))}
    </div>
  );
}

export function ItemEvidence({ item, expanded }: { item: AskRef; expanded: boolean }) {
  const proposal = expanded && item.proposal;
  const showQuote = proposal && (proposal.verdict === "done" || proposal.verdict === "not_needed");
  return (
    <>
      {item.check_notice && !showQuote && (
        <div className="px-3 pb-2 sm:pl-8"><CheckNotice notice={item.check_notice} /></div>
      )}
      {proposal && (
        <div className="px-3 pb-2 sm:pl-8">
          {showQuote ? <CheckEvidence item={item} />
            : <p className="text-xs text-amber-800 dark:text-amber-200">{proposal.reason}</p>}
        </div>
      )}
    </>
  );
}

export function useItemActions(reload: () => void) {
  const notify = useToast();
  const { refresh } = useDrawer();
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
  return { shown, markItem, undoKey };
}
