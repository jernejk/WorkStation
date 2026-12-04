import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import { ago } from "../lib/format";
import { useModelJob } from "./CreateModel";

/**
 * Settings → AI model: one quiet line on what WorkStation is keeping up to date (saw/model_keeper.py), and a plain
 * note only when something stops the daily check, with Sign in to Azure when that's what it needs.
 */
export default function ManagedModelPanel({ onChanged }: { onChanged: () => void }) {
  const [starting, setStarting] = useState(false);
  const [st, reload] = useModelJob(starting);
  const [err, setErr] = useState<string | null>(null);
  const job = st?.job;
  const was = useRef(job?.status);

  useEffect(() => {
    if (was.current === "running" && job?.status === "done") onChanged(); // the check may have switched the model
    was.current = job?.status;
  }, [job?.status, onChanged]);

  const k = st?.keeper;
  const m = st?.managed;
  if (!k && !m) return null;

  async function signIn() {
    setErr(null);
    setStarting(true);
    try {
      await api.post("/api/setup/azure/signin");
      for (let i = 0; i < 100; i++) {
        await new Promise((r) => setTimeout(r, 3000));
        const s = await api.get<{ azure: { signin: string; error?: string } }>("/api/setup");
        if (s.azure.signin === "done") break;
        if (s.azure.signin === "error") throw new Error(s.azure.error || "Sign-in didn't complete");
      }
      await api.post("/api/setup/model/recheck");
      await reload();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setStarting(false);
    }
  }

  const running = starting || job?.status === "running";
  const ownModel = k?.status === "left_alone";
  return (
    <div className="mt-3 max-w-3xl space-y-1 text-sm">
      {ownModel ? (
        <p className="muted">{k.note}</p>
      ) : (
        m && (
          <p className="muted">
            WorkStation keeps this up to date: <strong>{m.model}</strong> on <code>{m.account}</code>
            {k?.checked_at ? `, checked ${ago(k.checked_at)}` : ""}.
            {k?.status === "ok" && k.waiting_for && k.waiting_for !== m.model && !k.waiting_why && ` It'll move to ${k.waiting_for} once your subscription has quota for it.`}
          </p>
        )
      )}
      {!ownModel && k?.status === "ok" && k.waiting_why && k.waiting_for !== m?.model && <p className="muted">{k.waiting_why}</p>}
      {k?.status === "blocked" && !running && (
        <p className="text-amber-700 dark:text-amber-400">
          {k.note}{" "}
          {k.reason === "signin" && (
            <button className="underline" onClick={signIn}>
              Sign in to Azure
            </button>
          )}
        </p>
      )}
      {running && <p className="muted">{starting && !job?.step ? "Waiting for the browser…" : `${job?.step ?? "Checking the AI model"}…`}</p>}
      {err && <p className="text-red-600 dark:text-red-400">{err}</p>}
    </div>
  );
}
