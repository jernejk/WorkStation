import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode, type Ref } from "react";
import { api } from "../api/client";

type Kind = "working" | "done" | "error";
/** A button on the notice, e.g. Undo. Choosing it closes the notice. */
type Action = { label: string; buttonRef?: Ref<HTMLButtonElement>; run: () => unknown };
type Toast = { id: string; text: string; kind: Kind; action?: Action };
type Notify = (text: string, opts?: { id?: string; kind?: Kind; ms?: number; action?: Action }) => void;

const ToastContext = createContext<Notify>(() => {});

/** Small notices in the bottom corner: "Added", "Saved", "Still working". Same id replaces the earlier one. */
export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const timers = useRef(new Map<string, number>());
  const dismiss = useCallback((id: string) => {
    window.clearTimeout(timers.current.get(id));
    timers.current.delete(id);
    setToasts((ts) => ts.filter((t) => t.id !== id));
  }, []);
  const notify = useCallback<Notify>(
    (text, { id = String(Math.random()), kind = "done", ms, action } = {}) => {
      setToasts((ts) => [...ts.filter((t) => t.id !== id), { id, text, kind, action }]);
      window.clearTimeout(timers.current.get(id));
      const after = ms ?? (kind === "working" ? 0 : kind === "error" ? 8000 : 4000);
      if (after) timers.current.set(id, window.setTimeout(() => dismiss(id), after));
    },
    [dismiss],
  );
  useEffect(() => () => timers.current.forEach((t) => window.clearTimeout(t)), []);
  return (
    <ToastContext.Provider value={notify}>
      {children}
      <div className="pointer-events-none fixed bottom-4 right-4 z-[60] flex w-80 max-w-[calc(100vw-2rem)] flex-col gap-2" role="status" aria-live="polite">
        {toasts.map((t) => (
          <div
            key={t.id}
            className={`pointer-events-auto flex items-start gap-2 rounded-xl border px-4 py-3 text-sm shadow-lg ${
              t.kind === "error"
                ? "border-red-200 bg-red-50 text-red-800 dark:border-red-900 dark:bg-red-950 dark:text-red-200"
                : "border-slate-200 bg-white text-slate-800 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-100"
            }`}
          >
            <span aria-hidden className="mt-0.5">
              {t.kind === "working" ? (
                <span className="inline-block h-3.5 w-3.5 animate-spin rounded-full border-2 border-brand-500 border-t-transparent" />
              ) : t.kind === "error" ? (
                "⚠️"
              ) : (
                "✅"
              )}
            </span>
            <span className="min-w-0 flex-1 break-words">{t.text}</span>
            {t.action && (
              <button
                type="button"
                ref={t.action.buttonRef}
                onClick={() => {
                  dismiss(t.id);
                  t.action?.run();
                }}
                className="shrink-0 font-semibold text-brand-700 hover:underline dark:text-brand-300"
              >
                {t.action.label}
              </button>
            )}
            <button type="button" onClick={() => dismiss(t.id)} aria-label="Close" className="text-slate-400 hover:text-slate-700 dark:hover:text-slate-200">
              ✕
            </button>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast(): Notify {
  return useContext(ToastContext);
}

/**
 * After a client or topic is saved: say so at once, then again when WorkStation has finished matching your
 * conversations to it in the background (#142), and reload whatever shows the result.
 */
let rematchNotice = 0;

export function useAfterTopicChange() {
  const notify = useToast();
  return useCallback(
    async (done: string, reload?: () => unknown) => {
      const id = "rematch";
      const generation = ++rematchNotice;
      notify(`${done} Matching conversations in the background. You can leave this page or edit another topic.`, { id, kind: "working" });
      const until = Date.now() + 3 * 60_000;
      try {
        while (Date.now() < until) {
          await new Promise((r) => setTimeout(r, 1200));
          const state = await api.get<{ running: boolean; error?: boolean }>("/api/config/rematch");
          if (generation !== rematchNotice) return;
          if (!state.running) {
            await reload?.();
            if (generation !== rematchNotice) return;
            notify(state.error ? `${done} Matching did not finish. Save a topic again to retry.` : `${done} Conversations matched.`,
              { id, kind: state.error ? "error" : "done" });
            return;
          }
        }
        if (generation === rematchNotice)
          notify(`${done} Matching is taking longer in the background. You can leave this page or edit another topic.`, { id, kind: "working", ms: 10000 });
      } catch {
        if (generation === rematchNotice)
          notify(`${done} Could not check matching progress. You can leave this page; reload later to check the result.`, { id, kind: "error" });
      }
    },
    [notify],
  );
}
