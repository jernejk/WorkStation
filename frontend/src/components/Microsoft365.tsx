/** Settings → Connection and accounts → Microsoft 365: which way is in use, and switching either way. */
import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import { connectionChanged, type Connection, DIRECT_NOT_CONNECTED, useOutlookSignIn } from "../lib/outlook";
import { SignInStatus } from "./OutlookSignIn";

const link = "font-medium text-brand-700 underline dark:text-brand-300";

export default function Microsoft365({ data, reload }: { data: Connection; reload: () => unknown }) {
  const { outlook, proxy_set, proxy_host } = data;
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [said, setSaid] = useState<React.ReactNode>(null);
  const [confirming, setConfirming] = useState(false);
  const ask = useRef<HTMLDivElement>(null);
  const flow = useOutlookSignIn(reload, () => setSaid("Signed in."));
  useEffect(() => {
    if (confirming) ask.current?.focus();
  }, [confirming]);

  const inUse = outlook.active ? "direct" : proxy_set ? "proxy" : null;
  const who = outlook.account || "your Microsoft account";

  async function act(action: "direct" | "proxy" | "disconnect", done: React.ReactNode) {
    setBusy(true);
    setErr(null);
    setSaid(null);
    flow.clear();
    try {
      await api.post(`/api/setup/outlook/${action}`);
      connectionChanged();
      await reload();
      setSaid(done);
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
      setConfirming(false);
    }
  }
  const locked = busy || flow.waiting;
  const toProxy = () =>
    proxy_set ? act("proxy", "WorkStation now uses your Logic App. Your Microsoft sign-in is kept.") : window.location.assign("/setup?way=proxy");

  return (
    <div className="space-y-2">
      <div className="eyebrow">Microsoft 365</div>
      <p>
        {inUse === "direct" ? (
          <>
            In use: <strong>Sign in with Microsoft</strong>, signed in as <strong className="break-all">{who}</strong>.
          </>
        ) : inUse === "proxy" ? (
          <>
            In use: <strong>Logic App in your Azure subscription</strong> ({proxy_host}).
          </>
        ) : (
          "Not set up: WorkStation isn't collecting from Microsoft 365."
        )}
      </p>
      {inUse === "direct" && (
        <div className="muted">
          <p>Reads your Outlook mail (and the names of attachments), calendar and profile.</p>
          <p>Not connected with direct sign-in: {DIRECT_NOT_CONNECTED}.</p>
        </div>
      )}
      {inUse === "proxy" && <p className="muted">Reads Outlook mail and calendar, Teams, files, tasks and more.</p>}

      <div className="flex flex-wrap gap-2">
        {inUse === "direct" && (
          <>
            <button type="button" className="btn-secondary" disabled={locked} onClick={() => (setSaid(null), flow.start({}))}>
              Sign in again
            </button>
            <button type="button" className="btn-secondary" disabled={locked} onClick={toProxy}>
              Switch to the Logic App
            </button>
          </>
        )}
        {inUse === "proxy" &&
          (outlook.connected ? (
            <button type="button" className="btn-secondary" disabled={locked} onClick={() => act("direct", "WorkStation now uses direct sign-in. Your Logic App is kept.")}>
              Switch to direct sign-in
            </button>
          ) : (
            <a className="btn-secondary" href="/setup?way=direct">
              Switch to direct sign-in
            </a>
          ))}
        {!inUse && (
          <a className="btn-primary" href="/setup">
            Set up Microsoft 365
          </a>
        )}
        {outlook.connected && (
          <button type="button" className="btn-secondary" disabled={locked} aria-expanded={confirming} onClick={() => (setSaid(null), setConfirming(true))}>
            {inUse === "direct" ? "Disconnect" : "Remove the Microsoft sign-in"}
          </button>
        )}
      </div>
      {inUse === "direct" && (
        <p className="text-xs muted">
          Switching to the Logic App {proxy_set ? "uses the one you already set up" : "opens its setup; direct sign-in stays in use until you finish"}. What's
          been collected stays.
        </p>
      )}
      {inUse === "proxy" && (
        <>
          <p className="text-xs muted">
            Direct sign-in needs no Azure subscription and covers Outlook only: Teams, files and tasks stop being collected while you use it. What's been
            collected stays, and so does your Logic App.
          </p>
          {outlook.connected && (
            <p className="text-xs muted">
              A Microsoft sign-in for <span className="break-all">{who}</span> is also saved on this PC.
            </p>
          )}
        </>
      )}

      {confirming && (
        <div ref={ask} tabIndex={-1} role="group" aria-label="Confirm disconnect" className="space-y-2 rounded-lg border border-amber-300 bg-amber-50 p-3 dark:border-amber-800 dark:bg-amber-950/30">
          <p>
            WorkStation removes the saved Microsoft sign-in from this PC. What's been collected stays.{" "}
            {inUse === "direct" && proxy_set && <strong>WorkStation will use your Logic App ({proxy_host}) again.</strong>}
            {inUse === "direct" && !proxy_set && <strong>There's no Logic App set up, so WorkStation stops collecting until you connect again.</strong>}
            {inUse === "proxy" && "Your Logic App stays in use."}
          </p>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              className="btn-primary"
              disabled={busy}
              onClick={() =>
                act(
                  "disconnect",
                  <>
                    Disconnected. To remove WorkStation's access at Microsoft too, open{" "}
                    <a className={link} href="https://myapps.microsoft.com" target="_blank" rel="noreferrer">
                      My Apps
                    </a>{" "}
                    (work account) or{" "}
                    <a className={link} href="https://account.live.com/consent/Manage" target="_blank" rel="noreferrer">
                      your account's app permissions
                    </a>{" "}
                    (personal account).
                  </>,
                )
              }
            >
              Disconnect
            </button>
            <button type="button" className="btn-secondary" disabled={busy} onClick={() => setConfirming(false)}>
              Keep it
            </button>
          </div>
        </div>
      )}
      <SignInStatus flow={flow} onUseProxy={toProxy} />
      {said && (
        <p role="status" className="text-teal-700 dark:text-teal-300">
          {said}
        </p>
      )}
      {err && (
        <p role="alert" className="text-red-600 dark:text-red-400">
          {err}
        </p>
      )}
    </div>
  );
}
