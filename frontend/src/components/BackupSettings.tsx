/** Settings → Backup: how the daily backup is going, and the things to do with it. */
import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import { ago, dateTime } from "../lib/format";
import {
  BackupFacts, ChangePassphrase, Note, Problem, Progress, RestoreFlow, serviceName, size, TurnOnForm, useBackup, useFolders, type BackupStatus,
} from "./Backup";
import CollapsibleCard from "./CollapsibleCard";
import LoadProblem from "./LoadProblem";

export default function BackupSettings() {
  const [busy, setBusy] = useState(false);
  const { data, error, loadedAt, reload } = useBackup(busy);
  const { data: folders } = useFolders();
  const [open, setOpen] = useState<"passphrase" | "off" | "restore" | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  // The form is much taller than what replaces it, which would leave the answer off the screen.
  const said = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    if (message) said.current?.scrollIntoView({ block: "center" });
  }, [message, data?.enabled]);
  const toggle = (what: NonNullable<typeof open>) => {
    setMessage(null);
    setErr(null);
    setOpen(open === what ? null : what);
  };

  async function send(path: "now" | "disable", done: (s: BackupStatus) => string | null) {
    setBusy(true);
    setErr(null);
    setMessage(null);
    try {
      const s = await api.post<BackupStatus>(`/api/backup/${path}`, {});
      setMessage(done(s));
      setOpen(null);
      await reload();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const where = data?.path ? serviceName(data.path, folders) : null;
  const running = busy || !!data?.progress;
  const summary =
    data &&
    (!data.enabled
      ? "Off"
      : data.error
        ? "On · the last backup didn't finish"
        : `On · ${data.last ? `last backup ${ago(data.last)}` : "no backup yet"}`);
  return (
    <CollapsibleCard id="backup" title="Backup" summary={summary}>
      <div className="max-w-3xl space-y-4 text-sm">
        <LoadProblem error={error} loadedAt={loadedAt} reload={reload} />
        {data && !data.enabled && (
          // Out of the way while restoring, so there's one folder to choose on screen.
          <div className="space-y-4" hidden={open === "restore"}>
            <p>
              Daily backup is <strong>off</strong>. Turn it on to save an encrypted copy of your work once a day in a folder that OneDrive or
              Google Drive already syncs, or any other folder.
            </p>
            <BackupFacts />
            <TurnOnForm
              id="settings-backup"
              onStarted={() => {
                setOpen(null);
                setMessage("Daily backup is on.");
                void reload();
              }}
            />
          </div>
        )}
        {data?.enabled && (
          <>
            <div className="space-y-1">
              <p>
                ✅ Daily backup is on, saved in <strong className="break-all">{where}</strong>.
              </p>
              {where !== data.path && <p className="break-all text-xs muted">{data.path}</p>}
              <p>{data.last ? `Last good backup: ${dateTime(data.last)}, ${size(data.size ?? 0)}.` : "No backup has finished yet."}</p>
            </div>
            {data.error && (
              <Problem>
                <p>{data.error}</p>
                <p className="mt-1">Check the folder is still there and its sync app is running, then choose Back up now.</p>
              </Problem>
            )}
            {data.overdue && !data.error && <Note>There's been no good backup for a few days. Choose Back up now.</Note>}
            <Progress progress={data.progress} />
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                className="btn-primary"
                disabled={running}
                onClick={() => send("now", (s) => (s.error ? null : "Backed up. The backup is saved in the folder."))}
              >
                Back up now
              </button>
              <button type="button" className="btn-secondary" aria-expanded={open === "passphrase"} disabled={running} onClick={() => toggle("passphrase")}>
                Change passphrase
              </button>
              <button type="button" className="btn-secondary" aria-expanded={open === "off"} disabled={running} onClick={() => toggle("off")}>
                Turn off
              </button>
            </div>
          </>
        )}
        {message && <p ref={said} role="status" className="text-teal-700 dark:text-teal-300">{message}</p>}
        <Problem>{err}</Problem>
        {data?.enabled && open === "passphrase" && (
          <ChangePassphrase
            onDone={() => {
              setOpen(null);
              setMessage("Passphrase changed.");
            }}
          />
        )}
        {data?.enabled && open === "off" && (
          <div className="space-y-2 rounded-lg border border-slate-200 p-3 dark:border-slate-700">
            <p className="font-semibold">Turn off daily backup?</p>
            <p>
              The backups you have stay in <span className="break-all">{data.path}</span>. To delete them, delete the folder named{" "}
              <strong>WorkStation backups</strong> there. If other PCs back up to the same place, their backups are in it too.
            </p>
            <div className="flex flex-wrap gap-2">
              <button type="button" className="btn-primary" disabled={running} onClick={() => send("disable", () => "Daily backup is off. Your backups are still in the folder.")}>
                Turn off daily backup
              </button>
              <button type="button" className="btn-secondary" onClick={() => setOpen(null)}>
                Cancel
              </button>
            </div>
          </div>
        )}
        {data && (
          <div className="border-t border-slate-100 pt-4 dark:border-slate-700/60">
            <button type="button" className="btn-secondary" aria-expanded={open === "restore"} disabled={busy} onClick={() => toggle("restore")}>
              Restore…
            </button>
            {/* Stays on the page when closed, so what was entered is kept. */}
            <div className="mt-3" hidden={open !== "restore"}>
              <RestoreFlow backupOn={data.enabled} />
            </div>
          </div>
        )}
      </div>
    </CollapsibleCard>
  );
}
