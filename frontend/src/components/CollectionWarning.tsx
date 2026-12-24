import { useState } from "react";
import { NavLink } from "react-router-dom";
import { api } from "../api/client";
import type { CollectionHealth } from "../api/types";
import { ago, dateTime } from "../lib/format";

/**
 * On every page while collection isn't working (GH#27): what's wrong, since when, and how to fix it. It stays until a
 * collection works again; Check again runs one now.
 */
export default function CollectionWarning({ h, onChecked }: { h: CollectionHealth; onChecked: () => unknown }) {
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const since = h.last_success ? `since ${dateTime(h.last_success)} (${ago(h.last_success)})` : "yet";
  const check = async () => {
    setBusy(true);
    setNote(null);
    try {
      await api.post("/api/run");
      setNote("Checking. This goes away once a collection works.");
      await onChecked();
    } catch (e) {
      setNote((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div role="alert" className="border-b border-red-200 bg-red-50 px-8 py-3 text-sm text-red-900 dark:border-red-900 dark:bg-red-950 dark:text-red-100">
      <div className="mx-auto flex w-full max-w-[1600px] flex-wrap items-start gap-x-6 gap-y-2">
        <div className="min-w-0 flex-1">
          <div className="font-semibold">
            {h.direct ? "Outlook needs you to sign in again" : h.kind === "signin" ? "Microsoft 365 needs signing in again" : "WorkStation isn't collecting"}
          </div>
          {h.direct ? (
            <p className="mt-0.5">
              Nothing new has been collected {since}. That usually follows a password change, or your organisation asking you to sign in again.
            </p>
          ) : h.kind === "signin" ? (
            <>
              <p className="mt-0.5">
                Nothing new has been collected {since}: your Logic App's connections to Microsoft 365 have lost their sign-in.
                That usually follows a password change, or your organisation asking you to sign in again.
              </p>
              <p className="mt-1">
                In the Azure portal, open{" "}
                <a href={h.portal ?? "https://portal.azure.com"} target="_blank" rel="noreferrer" className="font-semibold underline">
                  your WorkStation resources
                </a>
                . For each API connection showing <strong>Error</strong>: <strong>Edit API connection</strong>, then{" "}
                <strong>Authorize</strong>, sign in, and <strong>Save</strong>. Then check again. (Or{" "}
                <a href="/setup?again=1" className="underline">
                  run setup again
                </a>
                , which shows which ones need it.)
              </p>
            </>
          ) : (
            <p className="mt-0.5">
              Nothing new has been collected {since}. The last {h.failed_runs} tries failed: <span className="break-words">{h.error}</span>
            </p>
          )}
          {note && <p className="mt-1 text-xs">{note}</p>}
        </div>
        <div className="flex shrink-0 items-center gap-3">
          {h.direct && (
            <NavLink to="/settings#connection" className="btn-primary px-3 py-1.5">
              Sign in again
            </NavLink>
          )}
          <button className={`${h.direct ? "btn-secondary" : "btn-primary"} px-3 py-1.5`} onClick={check} disabled={busy}>
            {busy ? "Starting…" : "Check again"}
          </button>
          <NavLink to="/settings?tab=past#runs" className="underline">
            Details
          </NavLink>
        </div>
      </div>
    </div>
  );
}
