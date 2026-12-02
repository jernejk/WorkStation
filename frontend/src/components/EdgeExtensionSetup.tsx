import { useEffect, useState } from "react";
import { api } from "../api/client";

type ExtensionStatus = {
  seen: { version: string | null; at: string } | null;
  latest: string | null;
  folder: string | null;
  can_set_up: boolean;
};

/**
 * Setup's Edge extension step (#126): one button opens Edge's Extensions page in the work profile with the folder
 * copied, the three clicks Edge leaves to you are listed beside it, and a tick shows once the extension says hello.
 * `beforeSetUp` saves the chosen profile first, so Edge opens the right one.
 */
export default function EdgeExtensionSetup({ beforeSetUp }: { beforeSetUp?: () => Promise<void> }) {
  const [st, setSt] = useState<ExtensionStatus | null>(null);
  const [waiting, setWaiting] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    const load = () => api.get<ExtensionStatus>("/api/extension").then((r) => live && setSt(r)).catch(() => {});
    load();
    if (!waiting) return () => void (live = false);
    const t = setInterval(load, 3000);
    return () => {
      live = false;
      clearInterval(t);
    };
  }, [waiting]);
  useEffect(() => {
    if (st?.seen) setWaiting(false);
  }, [st?.seen]);

  const setUp = async () => {
    setErr(null);
    try {
      await beforeSetUp?.();
      setSt(await api.post<ExtensionStatus>("/api/extension/set-up"));
      setWaiting(true);
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  if (!st) return null;
  return (
    <div className="space-y-2 rounded-lg border border-slate-200 p-3 text-sm dark:border-slate-700">
      <div className="font-semibold">Copilot Cowork credits and Copilot sessions (optional)</div>
      {st.seen ? (
        <p>
          ✅ The WorkStation Edge extension is loaded{st.seen.version ? ` (version ${st.seen.version})` : ""}. Open Cowork once and your credits show up on{" "}
          <strong>Token burn</strong>.
        </p>
      ) : (
        <>
          <p className="muted">
            A small Edge extension shows your Cowork credits and Copilot sessions in WorkStation. Edge only adds extensions from outside its store by
            hand, so there are three clicks for you once WorkStation opens the page:
          </p>
          <ol className="list-decimal space-y-1 pl-5">
            <li>
              Turn on <strong>Developer mode</strong> (on the left of the Extensions page).
            </li>
            <li>
              Choose <strong>Load unpacked</strong>.
            </li>
            <li>
              Paste (<kbd>Ctrl</kbd>+<kbd>V</kbd>) into the <strong>Folder</strong> box, then choose <strong>Select Folder</strong>.
            </li>
          </ol>
          {st.folder && (
            <p className="text-xs muted">
              The folder (already copied): <code className="break-all">{st.folder}</code>
            </p>
          )}
          <div className="flex flex-wrap items-center gap-3">
            {st.can_set_up ? (
              <button type="button" className="btn-secondary" onClick={setUp}>
                {waiting ? "Open the Extensions page again" : "Set up the Edge extension"}
              </button>
            ) : (
              <a className="btn-secondary" href="/api/extension.zip">
                Download the extension
              </a>
            )}
            {waiting && (
              <span className="inline-flex items-center gap-2 muted" role="status">
                <span className="inline-block h-3.5 w-3.5 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden />
                Waiting for the extension to say hello…
              </span>
            )}
          </div>
          <p className="text-xs muted">You can skip this and do it later from the tray menu (Set up the Edge extension).</p>
        </>
      )}
      {err && <p className="text-red-600 dark:text-red-400">{err}</p>}
    </div>
  );
}
