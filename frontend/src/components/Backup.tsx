/**
 * Backup and restore, shared by setup and Settings → Backup: choosing the folder, the recovery passphrase, turning the
 * daily backup on, and restoring.
 */
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { api } from "../api/client";
import { dateTime } from "../lib/format";
import { LOCALE } from "../lib/locale";
import { useApi } from "../lib/useApi";
import Waiting from "./Waiting";

export type BackupStatus = {
  enabled: boolean;
  progress: "waiting" | "backing_up" | "checking" | "restoring" | null;
  path?: string;
  last?: string | null;
  size?: number | null;
  error?: string | null;
  overdue?: boolean;
};
export type Reconnect = { step: "microsoft365" | "model" | "browser" | "github" | "backup"; text: string };
type Folder = { label: string; path: string };
type Copy = { id: string; index: string; machine: string; at: string; size: number; version: string };

/** The restore someone is reconnecting after: kept until setup is finished, even if the window is closed. */
export const RESTORED_KEY = "saw_setup_restore";
/** A restore replaces the settings and signs everything out, so setup starts from a fresh page. */
function restored(reconnect: Reconnect[]) {
  localStorage.setItem(RESTORED_KEY, JSON.stringify({ reconnect }));
  window.location.assign("/setup");
}

const OTHER = "other";
export type Chosen = { pick: string; typed: string };
export const NOTHING_CHOSEN: Chosen = { pick: "", typed: "" };
const pathOf = (c: Chosen) => (c.pick === OTHER ? c.typed.trim() : c.pick);

/** OneDrive and Google Drive by their names; any other folder is just its path. */
export const serviceName = (path: string, folders: Folder[] | null) => folders?.find((f) => f.path === path)?.label ?? path;
export const useFolders = () => useApi<Folder[]>("/api/backup/folders");

/** The backup's state; asked every second or two while something is running. */
export function useBackup(busy = false) {
  const [running, setRunning] = useState(false);
  const state = useApi<BackupStatus>("/api/backup", busy || running ? 1500 : 30000);
  useEffect(() => setRunning(!!state.data?.progress), [state.data?.progress]);
  return state;
}

export const size = (bytes: number) =>
  bytes < 100_000 ? "under 0.1 MB" : `${(bytes / 1_000_000).toLocaleString(LOCALE, { maximumFractionDigits: 1 })} MB`;

export function Problem({ children }: { children: ReactNode }) {
  return children ? (
    <div role="alert" className="break-words rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-900/30 dark:text-red-300">
      {children}
    </div>
  ) : null;
}

export function Note({ children }: { children: ReactNode }) {
  return (
    <div className="rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-100">
      {children}
    </div>
  );
}

const PROGRESS = {
  waiting: "Waiting for a collection to finish. This can take up to 5 minutes…",
  backing_up: "Making the backup…",
  checking: "Checking the backup, before anything changes…",
  restoring: "Restoring. Keep WorkStation open…",
};

export function Progress({ progress, otherwise }: { progress: BackupStatus["progress"] | undefined; otherwise?: string }) {
  const line = progress ? PROGRESS[progress] : otherwise;
  return line ? <Waiting key={line} extras={false} steps={[line]} /> : null;
}

export function BackupFacts() {
  return (
    <ul className="list-disc space-y-1 pl-5 text-sm">
      <li>
        <strong>Backed up:</strong> what WorkStation has collected and what you've added, including mail, Teams chats, meetings, the files list,
        browsing history, Ask conversations, notes, your Profile and your settings.
      </li>
      <li>
        <strong>Not backed up:</strong> sign-ins and keys, which you reconnect after restoring. Photos and icons come back by themselves.
      </li>
      <li>Encrypted before it leaves WorkStation. Keeps 30 daily backups and up to a year of monthly ones.</li>
      <li>On a work PC, check your organisation allows a copy of work data in a personal cloud drive.</li>
    </ul>
  );
}

const card = (on: boolean) =>
  `flex cursor-pointer items-start gap-3 rounded-lg border p-3 ${
    on ? "border-brand-600 ring-1 ring-brand-600 dark:border-brand-400 dark:ring-brand-400" : "border-slate-200 dark:border-slate-700"
  }`;

/** A radio button drawn as a card, so the chosen one is clear without relying on colour. */
export function ChoiceCard({ name, checked, onChange, title, autoFocus, children }: {
  name: string; checked: boolean; onChange: () => void; title: string; autoFocus?: boolean; children?: ReactNode;
}) {
  return (
    <label className={card(checked)}>
      <input type="radio" name={name} className="mt-1" checked={checked} autoFocus={autoFocus} onChange={onChange} />
      <span className="min-w-0">
        <span className="block font-medium">{title}</span>
        {children && <span className="block break-words text-xs muted">{children}</span>}
      </span>
    </label>
  );
}

/** Folders found on this PC, offered by name, or any other folder by its full path. */
function FolderChooser({ name, folder, onChange }: { name: string; folder: Chosen; onChange: (c: Chosen) => void }) {
  const { data, error } = useFolders();
  const [found, setFound] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    if (!folder.pick && (data || error)) onChange({ ...folder, pick: data?.[0]?.path ?? OTHER });
  }, [data, error, folder, onChange]);
  async function check() {
    setFound(null);
    setProblem(null);
    try {
      const r = await api.post<{ has_backups: boolean; writable: boolean }>("/api/backup/check", { path: pathOf(folder) });
      setFound(`${r.has_backups ? "There are WorkStation backups here." : "No WorkStation backups here yet."}${r.writable ? "" : " WorkStation can't write to this folder."}`);
    } catch (e) {
      setProblem((e as Error).message);
    }
  }
  if (!data && !error) return <p className="muted">Looking for OneDrive and Google Drive folders…</p>;
  return (
    <fieldset className="space-y-2">
      <legend className="mb-1 font-semibold">Folder</legend>
      {data && !data.length && <p className="muted">WorkStation didn't find a OneDrive or Google Drive folder on this PC. Type a folder below.</p>}
      {data?.map((f) => (
        <ChoiceCard key={f.path} name={name} title={f.label} checked={folder.pick === f.path} onChange={() => onChange({ ...folder, pick: f.path })}>
          {f.path}
        </ChoiceCard>
      ))}
      <ChoiceCard name={name} title="Another folder" checked={folder.pick === OTHER} onChange={() => onChange({ ...folder, pick: OTHER })}>
        A USB disk, a network drive or any folder on this PC
      </ChoiceCard>
      {folder.pick === OTHER && (
        <div>
          <div className="flex gap-2">
            <input
              className="input"
              aria-label="Full path of the folder"
              placeholder="Full path, e.g. E:\Backups"
              value={folder.typed}
              onChange={(e) => {
                setFound(null);
                setProblem(null);
                onChange({ ...folder, typed: e.target.value });
              }}
            />
            <button type="button" className="btn-secondary" disabled={!folder.typed.trim()} onClick={check}>
              Check
            </button>
          </div>
          {found && <p role="status" className="mt-1">{found}</p>}
          <div className="mt-1">
            <Problem>{problem}</Problem>
          </div>
        </div>
      )}
    </fieldset>
  );
}

function PassphraseInput({ id, label, value, show, onChange, autoFocus, existing = false }: {
  id: string; label: string; value: string; show: boolean; onChange: (v: string) => void; autoFocus?: boolean; existing?: boolean;
}) {
  return (
    <div>
      <label className="eyebrow mb-1 block" htmlFor={id}>
        {label}
      </label>
      <input
        id={id}
        className="input"
        type={show ? "text" : "password"}
        autoComplete={existing ? "current-password" : "new-password"}
        spellCheck={false}
        autoFocus={autoFocus}
        value={value}
        onChange={(e) => onChange(e.target.value)}
      />
    </div>
  );
}

function ShowPassphrase({ show, onChange }: { show: boolean; onChange: (v: boolean) => void }) {
  return (
    <label className="flex items-center gap-2 text-sm">
      <input type="checkbox" checked={show} onChange={(e) => onChange(e.target.checked)} /> Show passphrase
    </label>
  );
}

export type Pair = { phrase: string; repeat: string };
export const NO_PAIR: Pair = { phrase: "", repeat: "" };
const wrongPair = (p: Pair) =>
  p.phrase.trim().length < 12 ? "Use at least 12 characters for the recovery passphrase." : p.phrase !== p.repeat ? "The passphrases don't match." : null;

function PassphrasePair({ id, pair, onChange }: { id: string; pair: Pair; onChange: (p: Pair) => void }) {
  const [show, setShow] = useState(false);
  return (
    <div className="space-y-2">
      <Note>
        <strong>Keep this passphrase somewhere safe</strong>, such as a password manager. You need it to restore, and nobody can recover it if it's
        lost.
      </Note>
      <PassphraseInput id={`${id}-phrase`} label="Recovery passphrase (at least 12 characters)" value={pair.phrase} show={show} onChange={(phrase) => onChange({ ...pair, phrase })} />
      <PassphraseInput id={`${id}-repeat`} label="The same passphrase again" value={pair.repeat} show={show} onChange={(repeat) => onChange({ ...pair, repeat })} />
      <ShowPassphrase show={show} onChange={setShow} />
    </div>
  );
}

/**
 * Turn the daily backup on. The first backup is made by the same request, so `onStarted` is called as soon as WorkStation
 * says backup is on (or the person chooses to carry on while it waits), and `onFailed` hears if it then didn't work.
 */
export function TurnOnForm({ id, onStarted, onFailed, notNow }: {
  id: string; onStarted: () => void; onFailed?: (why: string) => void; notNow?: ReactNode;
}) {
  const [folder, setFolder] = useState(NOTHING_CHOSEN);
  const [pair, setPair] = useState(NO_PAIR);
  const [sending, setSending] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const { data } = useBackup(sending);
  const moved = useRef(false);
  const started = () => {
    if (moved.current) return;
    moved.current = true;
    onStarted();
  };
  useEffect(() => {
    if (sending && data?.enabled) started();
  });

  async function submit(e: FormEvent) {
    e.preventDefault();
    const wrong = !pathOf(folder) ? "Choose a folder first." : wrongPair(pair);
    setErr(wrong);
    if (wrong) return;
    setSending(true);
    try {
      const path = pathOf(folder);
      const { writable } = await api.post<{ writable: boolean }>("/api/backup/check", { path });
      if (!writable) throw new Error("WorkStation can't write to that folder. Choose another one.");
      await api.post("/api/backup/configure", { path, ...pair });
      started();
    } catch (x) {
      onFailed?.((x as Error).message);
      setErr((x as Error).message);
    } finally {
      setSending(false);
    }
  }

  return (
    <form className="space-y-4" onSubmit={submit}>
      <FolderChooser name={`${id}-folder`} folder={folder} onChange={setFolder} />
      <PassphrasePair id={id} pair={pair} onChange={setPair} />
      <Problem>{err}</Problem>
      {sending && <Progress progress={data?.progress} otherwise="Turning on daily backup…" />}
      <div className="flex flex-wrap gap-2">
        <button className="btn-primary" disabled={sending}>
          Turn on daily backup
        </button>
        {sending && data?.progress === "waiting" && onFailed ? (
          <button type="button" className="btn-secondary" onClick={started}>
            Carry on while it waits
          </button>
        ) : (
          !sending && notNow
        )}
      </div>
    </form>
  );
}

export function ChangePassphrase({ onDone }: { onDone: () => void }) {
  const [current, setCurrent] = useState("");
  const [pair, setPair] = useState(NO_PAIR);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  async function submit(e: FormEvent) {
    e.preventDefault();
    const wrong = wrongPair(pair);
    setErr(wrong);
    if (wrong) return;
    setBusy(true);
    try {
      await api.post("/api/backup/phrase", { current, ...pair });
      onDone();
    } catch (x) {
      setErr((x as Error).message);
      setBusy(false);
    }
  }
  return (
    <form className="space-y-3" onSubmit={submit}>
      <p>The new passphrase opens all of this PC's backups, old and new. The old one stops working for them.</p>
      <PassphraseInput id="backup-current" label="Current passphrase" value={current} show={false} onChange={setCurrent} existing autoFocus />
      <PassphrasePair id="backup-new" pair={pair} onChange={setPair} />
      <Problem>{err}</Problem>
      <button className="btn-primary" disabled={busy || !current}>
        {busy ? "Changing…" : "Change passphrase"}
      </button>
    </form>
  );
}

/**
 * Choose the folder, unlock it, pick a backup and restore it. `hasData`: there's something on this PC it would replace, so
 * that has to be confirmed. Each step keeps what was entered, so going back loses nothing.
 */
export function RestoreFlow({ hasData, backupOn = false }: { hasData: boolean; backupOn?: boolean }) {
  const [stage, setStage] = useState<"folder" | "phrase" | "pick">("folder");
  const [folder, setFolder] = useState(NOTHING_CHOSEN);
  const [phrase, setPhrase] = useState("");
  const [show, setShow] = useState(false);
  const [list, setList] = useState<{ copies: Copy[]; warnings: string[] } | null>(null);
  const [chosen, setChosen] = useState("");
  const [sure, setSure] = useState(false);
  const [busy, setBusy] = useState<"checking" | "listing" | "backing-up" | "restoring" | null>(null);
  const [saved, setSaved] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const { data: backup } = useBackup(busy === "restoring" || busy === "backing-up");
  const path = pathOf(folder);
  const copy = list?.copies.find((c) => `${c.id}/${c.index}` === chosen);

  // Closing or reloading now would lose the list of what to reconnect.
  const done = useRef(false);
  useEffect(() => {
    if (busy !== "restoring") return;
    const stay = (e: BeforeUnloadEvent) => done.current || e.preventDefault();
    window.addEventListener("beforeunload", stay);
    return () => window.removeEventListener("beforeunload", stay);
  }, [busy]);

  async function run(what: NonNullable<typeof busy>, fn: () => Promise<void>) {
    setBusy(what);
    setErr(null);
    try {
      await fn();
    } catch (e) {
      setErr((e as Error).message);
    }
    setBusy(null);
  }
  const back = (to: "folder" | "phrase") => {
    setErr(null);
    setSure(false);
    setStage(to);
  };

  const unlock = (e: FormEvent) => {
    e.preventDefault();
    if (!path) return setErr("Choose a folder first.");
    if (stage === "folder")
      return run("checking", async () => {
        const r = await api.post<{ has_backups: boolean }>("/api/backup/check", { path });
        if (!r.has_backups) throw new Error("No WorkStation backups found. Choose the folder that contains “WorkStation backups”.");
        setStage("phrase");
      });
    return run("listing", async () => {
      const found = await api.post<{ copies: Copy[]; warnings: string[] }>("/api/backup/list", { path, phrase });
      setList(found);
      setChosen(`${found.copies[0].id}/${found.copies[0].index}`);
      setStage("pick");
    });
  };

  if (stage !== "pick" || !list)
    return (
      <form className="space-y-3 text-sm" onSubmit={unlock}>
        {stage === "folder" ? (
          <FolderChooser name="restore-folder" folder={folder} onChange={setFolder} />
        ) : (
          <>
            <p className="break-words muted">Backups in {path}</p>
            <PassphraseInput id="restore-phrase" label="Recovery passphrase" value={phrase} show={show} onChange={setPhrase} existing autoFocus />
            <ShowPassphrase show={show} onChange={setShow} />
          </>
        )}
        <Problem>{err}</Problem>
        {busy === "listing" && <Waiting extras={false} steps={["Unlocking the backups…", "Reading the list. Files kept online may need to download first…"]} />}
        <div className="flex flex-wrap gap-2">
          <button className="btn-primary" disabled={!!busy || (stage === "phrase" && !phrase)}>
            {stage === "folder" ? "Continue" : "Find backups"}
          </button>
          {stage === "phrase" && (
            <button type="button" className="btn-secondary" disabled={!!busy} onClick={() => back("folder")}>
              Back
            </button>
          )}
        </div>
      </form>
    );

  return (
    <div className="space-y-3 text-sm">
      <fieldset className="space-y-2" disabled={!!busy}>
        <legend className="mb-1 font-semibold">Choose a backup</legend>
        <div className="max-h-72 space-y-2 overflow-y-auto p-0.5">
          {list.copies.map((c, i) => (
            <ChoiceCard
              key={`${c.id}/${c.index}`}
              autoFocus={!i}
              name="restore-copy"
              title={`${c.machine}, ${dateTime(c.at)}`}
              checked={chosen === `${c.id}/${c.index}`}
              onChange={() => setChosen(`${c.id}/${c.index}`)}
            >
              {size(c.size)} · WorkStation {c.version}
            </ChoiceCard>
          ))}
        </div>
      </fieldset>
      {list.warnings.length > 0 && <Note>Some backups here couldn't be read, so they aren't listed. {list.warnings.join(" ")}</Note>}
      {hasData && (
        <Note>
          <label className="flex items-start gap-2">
            <input type="checkbox" className="mt-1" checked={sure} disabled={!!busy} onChange={(e) => setSure(e.target.checked)} />
            <span>
              <strong>Replace everything</strong> WorkStation has on this PC (collected data, notes and settings) with this backup; this can't be
              undone.
            </span>
          </label>
          {backupOn && (
            <div className="mt-2 flex flex-wrap items-center gap-3 pl-6">
              <button
                type="button"
                className="btn-secondary bg-white dark:bg-slate-800"
                disabled={!!busy}
                onClick={() =>
                  run("backing-up", async () => {
                    setSaved(false);
                    const r = await api.post<BackupStatus>("/api/backup/now", {});
                    if (r.error) throw new Error(r.error);
                    setSaved(true);
                  })
                }
              >
                Back up now first
              </button>
              {saved && <span role="status">Backed up.</span>}
            </div>
          )}
        </Note>
      )}
      <Problem>{err}</Problem>
      {busy && <Progress progress={backup?.progress} otherwise={busy === "restoring" ? PROGRESS.checking : PROGRESS.backing_up} />}
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          className="btn-primary"
          disabled={!!busy || !copy || (hasData && !sure)}
          onClick={() =>
            run("restoring", async () => {
              const r = await api.post<{ reconnect: Reconnect[] }>("/api/backup/restore", { path, phrase, id: copy!.id, index: copy!.index, replace: true });
              done.current = true; // our own reload isn't one to warn about
              restored(r.reconnect);
              await new Promise(() => {}); // stay busy until the page has gone
            })
          }
        >
          Restore this backup
        </button>
        <button type="button" className="btn-secondary" disabled={!!busy} onClick={() => back("phrase")}>
          Back
        </button>
      </div>
    </div>
  );
}
