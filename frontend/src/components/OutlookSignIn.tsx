/** Sign in with Microsoft: the same states in setup and in Settings. */
import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import { connectionChanged, GUIDE, type Outlook, type SignInBody, type SignInFlow, useOutlookSignIn } from "../lib/outlook";
import Waiting from "./Waiting";

const link = "font-medium text-brand-700 underline dark:text-brand-300";

/** The link an administrator opens to approve WorkStation, with Copy. */
function ApprovalLink({ url }: { url: string }) {
  const [copied, setCopied] = useState(false);
  const box = useRef<HTMLInputElement>(null);
  async function copy() {
    try {
      await navigator.clipboard.writeText(url);
      setCopied(true);
    } catch {
      box.current?.select(); // no clipboard: ready to copy by hand
    }
  }
  return (
    <div className="space-y-1">
      <div className="flex flex-wrap gap-2">
        <input ref={box} readOnly value={url} aria-label="Link for your administrator" className="input min-w-0 flex-1 basis-48" onFocus={(e) => e.target.select()} />
        <button type="button" className="btn-secondary" onClick={copy}>
          Copy link
        </button>
      </div>
      <p className="text-xs muted" role="status">
        {copied ? "Link copied. " : ""}After they approve it, their browser may show a page that doesn't load. That's expected.
      </p>
    </div>
  );
}

/** While the browser is open, and what came back when it didn't end in a sign-in. Nothing otherwise. */
export function SignInStatus({ flow, onUseProxy }: { flow: SignInFlow; onUseProxy: () => void }) {
  const { waiting, problem } = flow;
  const result = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (problem) result.current?.focus();
  }, [problem]);

  if (waiting)
    return (
      <div className="space-y-2 rounded-lg border border-slate-200 p-3 dark:border-slate-700">
        <Waiting extras={false} steps={["Finish signing in with Microsoft in your browser, then come back here…"]} />
        <button type="button" className="btn-secondary" autoFocus onClick={flow.cancel}>
          Cancel
        </button>
      </div>
    );
  if (!problem) return null;

  const approvalOnly = !!problem.approval && !problem.error;
  return (
    <div
      ref={result}
      tabIndex={-1}
      role="alert"
      className={`space-y-3 rounded-lg border p-3 ${approvalOnly ? "border-amber-300 bg-amber-50 dark:border-amber-800 dark:bg-amber-950/30" : "border-red-200 bg-red-50 dark:border-red-900 dark:bg-red-950/40"}`}
    >
      {approvalOnly ? (
        <>
          <p className="font-semibold">An administrator has to approve this</p>
          <p>Send this link to your Microsoft 365 administrator. After they've approved it, choose Check again.</p>
        </>
      ) : (
        <p>{problem.error}</p>
      )}
      {problem.approval && !approvalOnly && <p className="font-semibold">Did Microsoft ask for an administrator's approval? Send them this link.</p>}
      {problem.approval && <ApprovalLink url={problem.approval} />}
      <div className="flex flex-wrap gap-2">
        {problem.busy ? (
          <button type="button" className="btn-secondary" onClick={async () => (await flow.cancel(), flow.clear())}>
            Cancel that sign-in
          </button>
        ) : (
          <button type="button" className="btn-secondary" onClick={() => flow.start()}>
            {approvalOnly ? "Check again" : "Try again"}
          </button>
        )}
        <button type="button" className="btn-secondary" onClick={onUseProxy}>
          Use the Logic App instead
        </button>
      </div>
    </div>
  );
}

export type Entry = { client_id?: string; tenant?: string };

/**
 * Connect Outlook: what's needed, signing in, and who's signed in. `entry` holds what was typed, so going to look at the
 * other way and coming back keeps it. `onContinue` (setup) carries on once signed in and in use.
 */
export default function OutlookSignIn({
  outlook,
  entry,
  setEntry,
  onSettled,
  onUseProxy,
  onContinue,
}: {
  outlook: Outlook;
  entry: Entry;
  setEntry: (e: Entry) => void;
  onSettled: () => unknown;
  onUseProxy: () => void;
  onContinue?: () => void;
}) {
  const flow = useOutlookSignIn(onSettled);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const clientId = entry.client_id ?? outlook.client_id;
  const tenant = entry.tenant ?? outlook.tenant;
  const body: SignInBody = outlook.connected ? {} : { client_id: clientId.trim(), tenant: tenant.trim() };
  const who = outlook.account || "your Microsoft account";

  async function use() {
    setBusy(true);
    setErr(null);
    try {
      await api.post("/api/setup/outlook/direct");
      connectionChanged();
      await onSettled();
      onContinue?.();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-3">
      {outlook.connected ? (
        <>
          <p role="status" className="text-teal-700 dark:text-teal-300">
            ✓ Signed in as <strong className="break-all">{who}</strong>
            {outlook.active ? "." : ". Not in use: WorkStation is using your Logic App."}
          </p>
          <div className="flex flex-wrap gap-2">
            {!outlook.active && (
              <button type="button" className="btn-primary" disabled={busy || flow.waiting} onClick={use}>
                Use direct sign-in
              </button>
            )}
            {outlook.active && onContinue && (
              <button type="button" className="btn-primary" disabled={flow.waiting} onClick={onContinue}>
                Continue
              </button>
            )}
            <button type="button" className="btn-secondary" disabled={flow.waiting} onClick={() => flow.start(body)}>
              Sign in again
            </button>
          </div>
        </>
      ) : (
        <form
          className="space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            void flow.start(body);
          }}
        >
          {!outlook.published && (
            <>
              <div className="rounded-lg border border-amber-300 bg-amber-50 p-3 dark:border-amber-800 dark:bg-amber-950/30">
                <p>
                  You need an <strong>Application (client) ID</strong> first. Ask your IT team for one, or{" "}
                  <a className={link} href={GUIDE} target="_blank" rel="noreferrer">
                    register the app yourself with this guide
                  </a>
                  . Can't get one?{" "}
                  <button type="button" className={link} onClick={onUseProxy}>
                    Use the Logic App instead
                  </button>
                  .
                </p>
              </div>
              <div>
                <label className="eyebrow mb-1 block" htmlFor="outlook-client">
                  Application (client) ID
                </label>
                <input id="outlook-client" className="input" autoComplete="off" spellCheck={false} placeholder="00000000-0000-0000-0000-000000000000"
                  value={clientId} disabled={flow.waiting} onChange={(e) => setEntry({ ...entry, client_id: e.target.value })} />
              </div>
              <div>
                <label className="eyebrow mb-1 block" htmlFor="outlook-tenant">
                  Tenant ID or domain (optional)
                </label>
                <input id="outlook-tenant" className="input" autoComplete="off" spellCheck={false} aria-describedby="outlook-tenant-hint"
                  value={tenant} disabled={flow.waiting} onChange={(e) => setEntry({ ...entry, tenant: e.target.value })} />
                <p id="outlook-tenant-hint" className="mt-1 text-xs muted">
                  Needed when the app is registered for one organisation only. Otherwise leave it blank.
                </p>
              </div>
            </>
          )}
          <button className="btn-primary" disabled={flow.waiting || (!outlook.published && !clientId.trim())}>
            Sign in with Microsoft
          </button>
        </form>
      )}
      <SignInStatus flow={flow} onUseProxy={onUseProxy} />
      {err && <p role="alert" className="text-red-600 dark:text-red-400">{err}</p>}
    </div>
  );
}
