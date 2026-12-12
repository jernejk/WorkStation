import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { EmailDraft } from "../api/types";

type Mode = EmailDraft["mode"];
const MODES: [Mode, string][] = [
  ["reply", "Reply"],
  ["reply_all", "Reply all"],
  ["new", "New email"],
];

/**
 * Draft an email for one conversation (#194): say what you want, WorkStation's AI writes it, you edit it. Copy always
 * works; Save to Outlook Drafts only with Settings → Email drafts on. Nothing is ever sent.
 */
export default function DraftEmail({ thread, isMail, about = "", onClose }: { thread: string; isMail: boolean; about?: string; onClose: () => void }) {
  const [mode, setMode] = useState<Mode>(isMail ? "reply" : "new");
  const [ask, setAsk] = useState("");
  const [draft, setDraft] = useState<EmailDraft | null>(null);
  const [busy, setBusy] = useState<"" | "writing" | "saving">("");
  const [err, setErr] = useState<string | null>(null);
  const [saved, setSaved] = useState<{ draft: EmailDraft; url: string } | null>(null);
  const [outdated, setOutdated] = useState(false);
  const current = draft && !outdated && draft.mode === mode;
  const isSaved = current && saved?.draft === draft;
  const [copied, setCopied] = useState(false);

  async function write() {
    setBusy("writing");
    setErr(null);
    setCopied(false);
    try {
      const next = await api.post<EmailDraft>("/api/drafts/write", { thread, mode, ask, about });
      setDraft(next);
      setOutdated(next.mode !== mode);
      setSaved(null);
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy("");
    }
  }

  async function save() {
    if (!current || busy) return;
    setBusy("saving");
    setErr(null);
    try {
      const r = await api.post<{ web_url: string }>("/api/drafts/save", draft);
      setSaved({ draft, url: r.web_url });
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy("");
    }
  }

  async function copy() {
    if (!current || busy) return;
    try {
      await navigator.clipboard.writeText(draft.mode === "new" ? `${draft.subject}\n\n${draft.body}` : draft.body);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      setErr("Couldn't copy. Select the email text and copy it manually.");
    }
  }

  function edit(patch: Partial<EmailDraft>) {
    if (!draft) return;
    setDraft({ ...draft, ...patch });
    setCopied(false);
    setErr(null);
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
              disabled={!!busy}
              onClick={() => {
                if (v === mode) return;
                setMode(v);
                setOutdated(!!draft);
                setCopied(false);
                setErr(null);
              }}
              className={`rounded-full px-3 py-1 text-xs font-medium ${mode === v ? "bg-brand-600 text-white dark:bg-brand-500" : "bg-slate-100 text-slate-600 hover:bg-slate-200 dark:bg-slate-700 dark:text-slate-300"}`}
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
          {busy === "writing" ? "Writing…" : draft ? "Write it again" : "Write it"}
        </button>
        <span className="text-xs muted">Your AI model writes it from this conversation. Nothing is sent.</span>
      </div>

      {draft && (
        <div className="space-y-2 border-t border-slate-100 pt-3 dark:border-slate-700/60">
          {outdated && (
            <p role="status" className="rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:bg-amber-900/30 dark:text-amber-100">
              This draft is out of date. Choose <strong>Write it again</strong> to update the recipients and text for {MODES.find(([v]) => v === mode)?.[1]}.
            </p>
          )}
          {draft.mode === "new" ? (
            <>
              <label className="block text-sm">
                <span className="muted">To</span>
                <input className="input mt-1" readOnly={!current || busy === "writing"} value={draft.to.join(", ")} onChange={(e) => edit({ to: e.target.value.split(/[,;]\s*/).filter(Boolean) })} />
              </label>
              <label className="block text-sm">
                <span className="muted">Subject</span>
                <input className="input mt-1" readOnly={!current || busy === "writing"} value={draft.subject} onChange={(e) => edit({ subject: e.target.value })} />
              </label>
            </>
          ) : (
            <p className="text-sm muted">
              {draft.mode === "reply_all" ? "Reply all" : "Reply"} to {draft.to.join(", ") || "the latest message"} · {draft.subject}
            </p>
          )}
          <textarea className="input min-h-[12rem] font-normal leading-relaxed" readOnly={!current || busy === "writing"} value={draft.body} onChange={(e) => edit({ body: e.target.value })} aria-label="Email" />
          <div className="flex flex-wrap items-center gap-2">
            {draft.can_save && (
              <button type="button" className="btn-primary px-3 py-1.5" onClick={save} disabled={!!busy || !current || !!isSaved}>
                {busy === "saving" ? "Saving…" : isSaved ? "Saved" : saved && current ? "Save changes" : "Save to Outlook Drafts"}
              </button>
            )}
            <button type="button" className="btn-secondary px-3 py-1.5" onClick={copy} disabled={!!busy || !current}>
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
          {saved && current && !isSaved && (
            <p role="status" className="text-sm muted">Unsaved changes. Saving creates a new draft and keeps the earlier one in Outlook.</p>
          )}
          {isSaved && saved && (
            <p role="status" className="text-sm">
              It's in your Outlook Drafts, ready to check and send.{" "}
              <a href={saved.url} target="_blank" rel="noreferrer" className="font-medium text-brand-700 hover:underline dark:text-brand-300">
                Open in Outlook ↗
              </a>
            </p>
          )}
        </div>
      )}
      {err && <p className="text-sm text-red-600 dark:text-red-400">{err}</p>}
    </section>
  );
}
