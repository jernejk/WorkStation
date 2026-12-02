import { useEffect, useRef, useState } from "react";
import { NavLink } from "react-router-dom";
import { api } from "../api/client";
import type { StatusInfo, UpdateInfo } from "../api/types";
import { LOCALE } from "../lib/locale";
import ReleaseNotes from "./ReleaseNotes";
import { day } from "../lib/format";

const mb = (bytes: number) =>
  bytes < 100_000 ? "under 0.1 MB" : `${(bytes / 1_000_000).toLocaleString(LOCALE, { maximumFractionDigits: 1 })} MB`;
const link = "text-brand-700 underline dark:text-brand-300";

/** The update check and Update now's progress: every 2 seconds while it downloads, otherwise every minute. */
export function useUpdates(): [UpdateInfo | null, () => Promise<void>, (u: UpdateInfo) => void] {
  const [u, setU] = useState<UpdateInfo | null>(null);
  const load = async () => {
    try {
      setU(await api.get<UpdateInfo>("/api/updates"));
    } catch {
      /* WorkStation restarting, say: keep what's shown */
    }
  };
  const downloading = u?.download?.state === "downloading";
  useEffect(() => {
    load();
    const t = setInterval(load, downloading ? 2000 : 60000);
    return () => clearInterval(t);
  }, [downloading]);
  return [u, load, setU];
}

/** What Update now can do with the latest version: "ready", "downloading", "error", or "installer" (use the installer). */
export function updateMode(u: UpdateInfo | null): "ready" | "downloading" | "error" | "installer" | null {
  if (!u?.available || !u.latest) return null;
  if (u.update_now) return "installer";
  if (u.ready) return "ready";
  if (u.download?.state === "error") return "error";
  return "downloading";
}

function Progress({ u }: { u: UpdateInfo }) {
  const d = u.download;
  const pct = d && d.total ? Math.min(100, Math.round((100 * d.done) / d.total)) : null;
  return (
    <div className="space-y-1">
      <div className="h-1.5 w-full overflow-hidden rounded-full bg-brand-100 dark:bg-brand-900">
        <div className={`h-full bg-brand-500 ${pct == null ? "w-1/3 animate-pulse" : ""}`} style={pct == null ? undefined : { width: `${pct}%` }} />
      </div>
      <div className="text-xs muted">{d && d.total ? `${mb(d.done)} of ${mb(d.total)}` : "Working out what's changed…"}</div>
    </div>
  );
}

/** A failed Update now in plain words, what to do next, and the technical detail folded away for reporting. */
function Failure({ u }: { u: UpdateInfo }) {
  const f = u.failure;
  if (!f) return null;
  return (
    <div className="mt-3 rounded-lg border border-amber-300 bg-amber-50 p-3 text-amber-900 dark:border-amber-700 dark:bg-amber-950/40 dark:text-amber-100">
      <div className="font-semibold">{f.retry ? "The last update didn't finish" : "Update now couldn't install this version"}</div>
      <p className="mt-1">{f.message}</p>
      {!f.retry && u.folder_url && (
        <a href={u.folder_url} target="_blank" rel="noreferrer" className={`mt-1 inline-block font-semibold ${link}`}>
          Open the releases page ↗
        </a>
      )}
      {f.detail && (
        <details className="mt-2 text-xs">
          <summary className="cursor-pointer">Details, if you report it</summary>
          <code className="mt-1 block whitespace-pre-wrap break-all">{f.detail}</code>
        </details>
      )}
    </div>
  );
}

/**
 * Update now, once pressed: WorkStation stops, swaps the new version's files in and starts again on it, which takes about
 * a minute. This waits for it to answer with the new version and reloads; if it comes back on the old one, it says why.
 */
function Updating({ version, current }: { version: string; current: string }) {
  const [back, setBack] = useState<UpdateInfo | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const started = useRef(Date.now());
  useEffect(() => {
    let wentDown = false;
    const t = setInterval(async () => {
      try {
        const s = await api.get<StatusInfo>("/api/status");
        if (s.version === version) {
          window.location.reload();
          return;
        }
        if (wentDown && s.version === current && s.update?.result?.ok === false) {
          setBack(s.update);
          setMsg(s.update.failure?.message ?? s.update.result.error ?? "The update didn't work, so WorkStation went back to the version you had.");
          clearInterval(t);
        }
      } catch {
        wentDown = true;
      }
      if (Date.now() - started.current > 5 * 60_000) {
        setMsg("This is taking longer than it should. If WorkStation doesn't come back, open it from the Start menu.");
        clearInterval(t);
      }
    }, 2000);
    return () => clearInterval(t);
  }, [version, current]);
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4" role="dialog" aria-modal="true" aria-live="polite">
      <div className="card max-w-md space-y-3 p-6 text-sm">
        <img src="/station-masters.png" alt="" className="mx-auto h-24 w-24 object-contain" />
        <h2 className="text-center text-lg font-semibold">{msg ? "The update didn't work" : `Updating to ${version}`}</h2>
        {msg ? (
          <>
            {back?.failure ? <Failure u={back} /> : <p>{msg}</p>}
            <button className="btn-primary w-full" onClick={() => window.location.reload()}>
              OK
            </button>
          </>
        ) : (
          <p className="text-center muted">WorkStation closes, puts the new version in place and opens again. It takes about a minute; this window reloads by itself.</p>
        )}
      </div>
    </div>
  );
}

function useApply(u: UpdateInfo | null) {
  const [updating, setUpdating] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  async function apply() {
    setErr(null);
    try {
      const r = await api.post<{ version: string }>("/api/updates/apply");
      setUpdating(r.version);
    } catch (e) {
      setErr((e as Error).message);
    }
  }
  const overlay = updating && u ? <Updating version={updating} current={u.current} /> : null;
  return { apply, err, overlay };
}

/** The note at the bottom of the menu. */
export function UpdateNote() {
  const [u] = useUpdates();
  const { apply, err, overlay } = useApply(u);
  const mode = updateMode(u);
  if (!mode || !u?.latest) return overlay;
  const v = u.latest.version;
  return (
    <div className="rounded-lg border border-brand-200 bg-brand-50 px-3 py-2 text-xs text-brand-900 dark:border-brand-800 dark:bg-brand-950 dark:text-brand-100">
      <div className="font-semibold">
        {mode === "ready" ? `Version ${v} is ready` : mode === "downloading" ? `Getting version ${v} ready…` : `Version ${v} is available`}
      </div>
      {mode === "ready" && u.failure?.retry && <div className="mt-0.5">The last try didn't finish. Give it a few minutes, then try again.</div>}
      {mode === "ready" && u.auto && !u.failure && <div className="mt-0.5">It installs by itself next time you're away.</div>}
      {mode === "installer" && u.update_now === "failed" && <div className="mt-0.5">Update now couldn't install it; use the installer.</div>}
      {mode === "downloading" && (
        <div className="mt-1">
          <Progress u={u} />
        </div>
      )}
      <div className="mt-0.5">
        {mode === "ready" && (
          <>
            <button className="font-semibold underline" onClick={apply}>
              Update now
            </button>
            {" · "}
          </>
        )}
        <NavLink to="/about#updates" className="underline">
          What's new
        </NavLink>
        {(mode === "installer" || mode === "error") && u.folder_url && (
          <>
            {" · "}
            <a href={u.folder_url} target="_blank" rel="noreferrer" className="underline">
              Get it ↗
            </a>
          </>
        )}
      </div>
      {err && <div className="mt-1 text-red-700 dark:text-red-300">{err}</div>}
      {overlay}
    </div>
  );
}

/** About → Version and updates: what's new in the latest version, and Update now (or the installer). */
export function UpdatePanel({ u, onChange }: { u: UpdateInfo | null; onChange: (u: UpdateInfo) => void }) {
  const { apply, err, overlay } = useApply(u);
  const [busy, setBusy] = useState(false);
  const mode = updateMode(u);
  const latest = u?.latest;
  // Keep the progress moving while it downloads (the page's own copy only changes when it's checked).
  useEffect(() => {
    if (mode !== "downloading") return;
    const t = setInterval(async () => onChange(await api.get<UpdateInfo>("/api/updates")), 2000);
    return () => clearInterval(t);
  }, [mode]);
  if (!mode || !u || !latest) return overlay;

  async function retry() {
    setBusy(true);
    try {
      onChange(await api.post<UpdateInfo>("/api/updates/download"));
    } finally {
      setBusy(false);
    }
  }
  const folder = u.folder_url ? (
    <a href={u.folder_url} target="_blank" rel="noreferrer" className={link}>
      releases page ↗
    </a>
  ) : (
    "releases page"
  );
  const installer = (
    <p className="mt-3">
      To update, download <span className="font-semibold">{latest.installer}</span> from the {folder} and run it. It updates WorkStation in place and
      keeps your data and settings.
    </p>
  );
  return (
    <div className="rounded-lg border border-brand-200 bg-brand-50 p-4 dark:border-brand-800 dark:bg-brand-950">
      <div className="font-semibold">
        What's new in {latest.version}
        {latest.published && <span className="font-normal muted"> · published {day(latest.published)}</span>}
      </div>
      {mode === "ready" && u.ready && (
        <>
          <Failure u={u} />
          <div className="mt-3 flex flex-wrap items-center gap-3">
            <button className="btn-primary" onClick={apply}>
              {u.failure?.retry ? "Try Update now again" : "Update now"}
            </button>
            <span className="text-xs muted">
              Downloaded and checked ({u.ready.bytes ? mb(u.ready.bytes) : "nothing new to download"}). WorkStation closes and opens again on {latest.version}{" "}
              in about a minute; your data and settings stay as they are.
            </span>
          </div>
        </>
      )}
      {mode === "downloading" && (
        <div className="mt-3 max-w-sm space-y-1">
          <div>Getting {latest.version} ready: downloading only the files that changed, and checking each one…</div>
          <Progress u={u} />
        </div>
      )}
      {mode === "error" && (
        <>
          <div className="mt-3 text-red-700 dark:text-red-300">Couldn't get {latest.version} ready: {u.download?.error}</div>
          <div className="mt-2">
            <button className="btn-secondary" onClick={retry} disabled={busy}>
              {busy ? "Trying…" : "Try again"}
            </button>
          </div>
          {installer}
        </>
      )}
      {mode === "installer" && (
        <>
          {u.update_now === "failed" && (u.failure ? <Failure u={u} /> : u.result?.error && <div className="mt-3 text-red-700 dark:text-red-300">{u.result.error}</div>)}
          {u.update_now === "full" && <p className="mt-3">This version needs the installer, not Update now.</p>}
          {installer}
        </>
      )}
      {err && <div className="mt-2 text-red-700 dark:text-red-300">{err}</div>}
      {latest.notes && (
        <div className="mt-4 border-t border-brand-200 pt-4 dark:border-brand-800">
          <ReleaseNotes key={latest.version} text={latest.notes} />
        </div>
      )}
      {overlay}
    </div>
  );
}
