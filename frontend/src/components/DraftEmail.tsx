import { useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { EmailDraft } from "../api/types";

type Mode = EmailDraft["mode"];
const MODES: [Mode, string][] = [
  ["reply", "Reply"],
  ["reply_all", "Reply all"],
  ["new", "New email"],
];

function sameDraft(a: EmailDraft, b: EmailDraft) {
  return (
    a.thread === b.thread && a.mode === b.mode && a.reply_to === b.reply_to &&
    a.subject === b.subject && a.body === b.body &&
    a.to.length === b.to.length && a.to.every((address, i) => address === b.to[i])
  );
}

/**
 * Draft an email for one conversation (#194). Each save makes a separate draft in Outlook. Nothing is sent.
 */
export default function DraftEmail({ thread, isMail, about = "", onClose }: { thread: string; isMail: boolean; about?: string; onClose: () => void }) {
  const [mode, setMode] = useState<Mode>(isMail ? "reply" : "new");
  const [ask, setAsk] = useState("");
  const [draft, setDraft] = useState<EmailDraft | null>(null);
  // Keep separators while someone is typing the next address. Only the saved list needs parsing.
  const [toText, setToText] = useState("");
  const outOfDate = !!draft && draft.mode !== mode;
  const [edited, setEdited] = useState(false);
  const [busy, setBusy] = useState<"" | "writing" | "saving">("");
  const [err, setErr] = useState<string | null>(null);
  const [saved, setSaved] = useState<{ draft: EmailDraft; url: string } | null>(null);
  const [copied, setCopied] = useState(false);
  const revision = useRef(0);
  const isSaved = !!saved && !!draft && sameDraft(saved.draft, draft);
  const saveLabel = saved?.draft.mode === mode ? "Save as new draft" : "Save to Outlook Drafts";
  const writing = busy === "writing";

  function changeMode(next: Mode) {
    if (next === mode || busy === "saving") return;
    // A pending write belongs to the old selection, even if we switch back before it finishes.
    revision.current++;
    setBusy("");
    setMode(next);
    setErr(null);
    setCopied(false);
  }

  async function write() {
    if (busy) return;
    if (edited && !isSaved && !window.confirm("Write again and replace your unsaved edits?")) return;
    const request = ++revision.current;
    setBusy("writing");
    setErr(null);
    setCopied(false);
    try {
      const next = await api.post<EmailDraft>("/api/drafts/write", { thread, mode, ask, about });
      if (request !== revision.current) return;
      if (next.mode !== mode || next.thread !== thread) {
        setErr("This draft doesn't match your selection. Choose New email to start a separate email.");
        return;
      }
      setDraft(next);
      setToText(next.to.join(", "));
      // Keep a matching saved copy, but don't attribute a previous draft's edits to a fresh one.
      setSaved(previous => previous && sameDraft(previous.draft, next) ? previous : null);
      setEdited(false);
    } catch (e) {
      if (request === revision.current) setErr((e as Error).message);
    } finally {
      if (request === revision.current) setBusy("");
    }
  }

  async function save() {
    if (!draft?.can_save || outOfDate || busy || isSaved) return;
    // drafts.save takes only the first 20 recipients and 200 subject characters of a new email.
    if (draft.mode === "new") {
      if (draft.to.length > 20) return setErr("Keep the To list to 20 people or fewer.");
      if (Array.from(draft.subject.trim()).length > 200) return setErr("Keep the subject to 200 characters or fewer.");
    }
    setBusy("saving");
    setErr(null);
    try {
      const r = await api.post<{ web_url: string }>("/api/drafts/save", draft);
      // The editor stays open while saving. Only this snapshot went to Outlook.
      setSaved({ draft, url: r.web_url });
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy("");
    }
  }

  async function copy() {
    if (!draft || outOfDate || writing) return;
    const request = ++revision.current;
    setCopied(false);
    setErr(null);
    try {
      await navigator.clipboard.writeText(draft.mode === "new" ? `${draft.subject}\n\n${draft.body}` : draft.body);
    } catch {
      if (request === revision.current) setErr("Couldn't copy the email. Select the text and copy it yourself.");
      return;
    }
    if (request !== revision.current) return;
    setCopied(true);
    window.setTimeout(() => {
      if (request === revision.current) setCopied(false);
    }, 2000);
  }

  function edit(patch: Partial<EmailDraft>) {
    if (!draft || outOfDate || writing) return;
    revision.current++;
    setCopied(false);
    setErr(null);
    setEdited(true);
    setDraft({ ...draft, ...patch });
  }

  return (
    <section className="card space-y-3 p-4" aria-label="Draft an email">
      <div className="flex items-center justify-between gap-2">
        <h3 className="font-semibold">Draft an email</h3>
        <button type="button" className="text-slate-400 hover:text-slate-700 dark:hover:text-slate-200" onClick={onClose} aria-label="Close" title="Close">
          ✕
        </button>
      </div>
      {about && <p className="-mt-2 text-sm muted">About: {about}</p>}
      {isMail && (
        <div role="radiogroup" aria-label="Kind of email" className="flex flex-wrap gap-1">
          {MODES.map(([v, label]) => (
            <button
              key={v}
              type="button"
              role="radio"
              aria-checked={mode === v}
              disabled={busy === "saving"}
              onClick={() => changeMode(v)}
              className={`rounded-full px-3 py-1 text-xs font-medium disabled:opacity-60 ${mode === v ? "bg-brand-600 text-white dark:bg-brand-500" : "bg-slate-100 text-slate-600 hover:bg-slate-200 dark:bg-slate-700 dark:text-slate-300"}`}
            >
              {label}
            </button>
          ))}
        </div>
      )}
      <label className="block text-sm">
        <span className="muted">What do you want to say?</span>
        <textarea
          className="input mt-1 min-h-[3.5rem]"
          value={ask}
          onChange={(e) => setAsk(e.target.value)}
          placeholder="For example: thank them, and say I'll send the deck by Friday. Leave it empty for the reply the conversation needs."
        />
      </label>
      <div className="flex items-center gap-2">
        <button type="button" className="btn-primary px-3 py-1.5" onClick={write} disabled={!!busy}>
          {writing ? "Writing…" : draft || outOfDate ? "Write again" : "Write it"}
        </button>
        <span className="text-xs muted">Your AI model writes it from this conversation. Nothing is sent.</span>
      </div>

      {outOfDate && !writing && (
        <p role="status" className="text-sm">
          This draft is out of date. Write again to update the recipients and text.{" "}
          {draft && (
            <button type="button" className="underline" onClick={() => {
              setMode(draft.mode);
              setErr(null);
            }}>
              Restore previous draft
            </button>
          )}
        </p>
      )}

      {draft && !outOfDate && (
        <div className="space-y-2 border-t border-slate-100 pt-3 dark:border-slate-700/60">
          {draft.mode === "new" ? (
            <>
              <label className="block text-sm">
                <span className="muted">To</span>
                <input
                  className="input mt-1"
                  readOnly={writing}
                  value={toText}
                  onChange={(e) => {
                    setToText(e.target.value);
                    edit({ to: e.target.value.split(/[,;]/).map((address) => address.trim()).filter(Boolean) });
                  }}
                />
              </label>
              <label className="block text-sm">
                <span className="muted">Subject</span>
                <input className="input mt-1" readOnly={writing} value={draft.subject} onChange={(e) => edit({ subject: e.target.value })} />
              </label>
            </>
          ) : (
            <p className="text-sm muted">
              {draft.mode === "reply_all" ? "Reply all" : "Reply"} to {draft.to.join(", ") || "the latest message"} · {draft.subject}
            </p>
          )}
          <textarea className="input min-h-[12rem] font-normal leading-relaxed" readOnly={writing} value={draft.body} onChange={(e) => edit({ body: e.target.value })} aria-label="Email" />
          {draft.can_save && saved && !isSaved && (
            <p role="status" className="text-sm">
              Your changes aren't saved. Saving creates a new draft in Outlook and keeps the earlier one.
            </p>
          )}
          <div className="flex flex-wrap items-center gap-2">
            {draft.can_save && (
              <button type="button" className="btn-primary px-3 py-1.5" onClick={save} disabled={!!busy || isSaved}>
                {busy === "saving" ? "Saving…" : isSaved ? "Saved" : saveLabel}
              </button>
            )}
            <button type="button" className="btn-secondary px-3 py-1.5" onClick={copy} disabled={writing}>
              {copied ? "Copied" : "Copy"}
            </button>
            {!draft.can_save && (
              <span className="text-xs muted">
                To save it straight to your Outlook Drafts, turn on{" "}
                <Link to="/settings#email-drafts" className="underline">
                  Email drafts
                </Link>
                .
              </span>
            )}
          </div>
          {saved && isSaved && (
            <p role="status" className="text-sm">
              It's in your Outlook Drafts, ready to check and send.{" "}
              <a href={saved.url} target="_blank" rel="noreferrer" className="font-medium text-brand-700 hover:underline dark:text-brand-300">
                Open in Outlook ↗
              </a>
            </p>
          )}
        </div>
      )}
      {err && <p role="alert" className="text-sm text-red-600 dark:text-red-400">{err}</p>}
    </section>
  );
}
