import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { EmailDraft, TeamsPosted } from "../api/types";
import { useDirectOutlook } from "../lib/outlook";

/** "↩ Reply" chip on a list row, next to ✨ Copilot. */
export function ReplyChip({ onClick, title = "Reply: WorkStation drafts it, you check it" }: { onClick: () => void; title?: string }) {
  return (
    <button
      type="button"
      tabIndex={-1}
      onClick={(e) => {
        e.stopPropagation();
        onClick();
      }}
      title={title}
      className="shrink-0 rounded-full bg-sky-50 px-2 py-0.5 text-[11px] font-medium text-sky-700 hover:bg-sky-100 dark:bg-sky-900/40 dark:text-sky-200"
    >
      ↩ Reply
    </button>
  );
}

const time = (iso: string) => new Date(iso).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });

/**
 * Reply in a Teams chat: WorkStation's AI writes the next message, you edit it, then Post (with Settings → Teams
 * replies on) or Copy. Posting sends exactly what's in the box, to this chat only; Undo takes it back for a few minutes.
 */
export function TeamsReply({ thread, title, about, webUrl, onClose }: { thread: string; title: string; about?: string; webUrl?: string | null; onClose: () => void }) {
  const [draft, setDraft] = useState<EmailDraft | null>(null);
  const [body, setBody] = useState("");
  const [ask, setAsk] = useState("");
  const [n, setN] = useState(0);
  const [busy, setBusy] = useState<"" | "writing" | "posting" | "undoing">("writing");
  const [err, setErr] = useState<string | null>(null);
  const [posted, setPosted] = useState<TeamsPosted | null>(null);
  const [undone, setUndone] = useState(false);
  const [copied, setCopied] = useState(false);
  const direct = useDirectOutlook();

  useEffect(() => {
    let live = true;
    setBusy("writing");
    setErr(null);
    api
      .post<EmailDraft>("/api/drafts/write", { thread, mode: "teams", ask, about: about ?? "" })
      .then((d) => live && (setDraft(d), setBody(d.body)))
      .catch((e) => live && setErr((e as Error).message))
      .finally(() => live && setBusy(""));
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [thread, n]);

  useEffect(() => {
    const esc = (e: KeyboardEvent) => e.key === "Escape" && !busy && onClose();
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [onClose, busy]);

  async function post() {
    setBusy("posting");
    setErr(null);
    try {
      setPosted(await api.post<TeamsPosted>("/api/teams/post", { thread, body, about: about ?? "" }));
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy("");
    }
  }

  async function undo() {
    if (!posted) return;
    setBusy("undoing");
    setErr(null);
    try {
      await api.post(`/api/teams/post/${posted.action_id}/undo`);
      setUndone(true);
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy("");
    }
  }

  async function copy() {
    await navigator.clipboard.writeText(body);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 2000);
  }

  const canUndo = posted?.undo_until && !undone && new Date(posted.undo_until) > new Date();

  return createPortal(
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4" onMouseDown={() => !busy && onClose()}>
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="teams-reply-h"
        className="w-full max-w-xl space-y-3 rounded-xl border border-slate-200 bg-white p-5 shadow-2xl dark:border-slate-600 dark:bg-slate-800"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <h2 id="teams-reply-h" className="text-lg font-semibold">
              ↩ Reply in Teams
            </h2>
            <p className="mt-0.5 truncate text-sm muted">
              {title}
              {about ? ` · ${about}` : ""}
            </p>
          </div>
          <button type="button" className="text-slate-400 hover:text-slate-700 dark:hover:text-slate-200" onClick={onClose} aria-label="Close" disabled={!!busy}>
            ✕
          </button>
        </div>

        {posted ? (
          <div role="status" className="space-y-2 rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-900 dark:bg-emerald-900/30 dark:text-emerald-100">
            <p className="font-medium">{undone ? "Taken back: it's been deleted from the chat." : "Posted in the chat."}</p>
            {!undone && <p className="whitespace-pre-wrap">{body}</p>}
            <div className="flex flex-wrap items-center gap-3">
              {canUndo && (
                <button type="button" className="btn-secondary px-3 py-1 text-xs" onClick={undo} disabled={!!busy}>
                  {busy === "undoing" ? "Taking it back…" : `Undo (until ${time(posted.undo_until!)})`}
                </button>
              )}
              {!undone && posted.web_url && (
                <a href={posted.web_url} target="_blank" rel="noreferrer" className="text-xs font-medium hover:underline">
                  Open in Teams ↗
                </a>
              )}
              <button type="button" className="text-xs hover:underline" onClick={onClose}>
                Close
              </button>
            </div>
          </div>
        ) : (
          <>
            {busy === "writing" && !draft && <p className="text-sm muted">Reading the chat and writing a reply…</p>}
            {draft && (
              <>
                <label className="block text-xs font-semibold uppercase tracking-wider text-slate-400" htmlFor="teams-reply-body">
                  Your reply (edit it before you {direct ? "copy it" : "post"})
                </label>
                <textarea id="teams-reply-body" className="input min-h-[8rem] w-full leading-relaxed" value={body} onChange={(e) => setBody(e.target.value)} />
                <div className="flex items-center gap-2">
                  <input
                    className="input flex-1 py-1 text-sm"
                    value={ask}
                    onChange={(e) => setAsk(e.target.value)}
                    onKeyDown={(e) => e.key === "Enter" && !busy && setN((x) => x + 1)}
                    placeholder="Not quite? Say what you want, e.g. say yes but not before Friday"
                    aria-label="What you want to say"
                  />
                  <button type="button" className="btn-secondary px-3 py-1 text-xs" onClick={() => setN((x) => x + 1)} disabled={!!busy}>
                    {busy === "writing" ? "Writing…" : "Write it again"}
                  </button>
                </div>
                <div className="flex flex-wrap items-center gap-2 pt-1">
                  {draft.can_post && !direct && (
                    <button type="button" className="btn-primary" onClick={post} disabled={!!busy || !body.trim()}>
                      {busy === "posting" ? "Posting…" : "Post"}
                    </button>
                  )}
                  <button type="button" className="btn-secondary" onClick={copy}>
                    {copied ? "✓ Copied" : "Copy"}
                  </button>
                  {webUrl && (
                    <a href={webUrl} target="_blank" rel="noreferrer" className="text-sm text-brand-700 hover:underline dark:text-brand-300">
                      Open the chat ↗
                    </a>
                  )}
                </div>
                <p className="text-xs muted">
                  {direct ? (
                    "Posting to Teams is not connected with direct sign-in. Copy it into the chat."
                  ) : draft.can_post ? (
                    "Post sends exactly what's in the box to this chat, as you. You can take it back for a few minutes."
                  ) : (
                    <>
                      Copy it into the chat, or turn on{" "}
                      <Link to="/settings#teams-replies" className="underline" onClick={onClose}>
                        Teams replies
                      </Link>{" "}
                      to post it from here.
                    </>
                  )}
                </p>
              </>
            )}
          </>
        )}
        {err && <p className="text-sm text-red-600 dark:text-red-400">{err}</p>}
      </div>
    </div>,
    document.body,
  );
}
