import { useEffect, useState } from "react";
import { api } from "../api/client";
import Waiting from "./Waiting";

export type ModelJob = { status: "idle" | "running" | "done" | "error"; step: string | null; error: string | null; result: Record<string, string> | null };
export type ModelKeeper = {
  status: "ok" | "left_alone" | "blocked";
  reason?: "signin" | "permission" | "azure" | "quota" | "test" | "error";
  note?: string | null;
  model?: string;
  account?: string;
  waiting_for?: string | null;
  waiting_why?: string | null;
  tier?: string | null;
  checked_at: string;
  next_at: string;
};
export type ManagedModel = {
  job: ModelJob;
  managed: { subscription: string; resource_group: string; location: string; account: string; model: string; tier?: string | null; previous_model?: string; adopted?: boolean } | null;
  keeper: ModelKeeper | null;
  best: string;
  quota_form: string;
};
type Check = {
  offer: string | null;
  tier: string | null;
  provider: string;
  models: { name: string; available: number; limit: number }[];
  choice: string | null;
  best: string;
  quota_form: string;
  location: string;
  location_label: string;
  asked: string;
  asked_label: string;
};

/** The AI model job (create, or the daily check run now): polled every 2 seconds while it runs, or while `starting` one. */
export function useModelJob(starting: boolean): [ManagedModel | null, () => Promise<ManagedModel>] {
  const [st, setSt] = useState<ManagedModel | null>(null);
  const load = async () => {
    const r = await api.get<ManagedModel>("/api/setup/model");
    setSt(r);
    return r;
  };
  const polling = starting || st?.job.status === "running";
  useEffect(() => {
    load().catch(() => {});
    if (!polling) return;
    const t = setInterval(() => load().catch(() => {}), 2000);
    return () => clearInterval(t);
  }, [polling]);
  return [st, load];
}

/**
 * Setup's AI model step (#109): checks what the subscription's Foundry quota allows, then creates a Foundry resource
 * with the best model that has quota, tests it and saves it. WorkStation moves to gpt-6.1-sol by itself later, once Microsoft
 * moves the subscription up a tier.
 */
export default function CreateModel({ onDone }: { onDone: () => void }) {
  const [chk, setChk] = useState<Check | null>(null);
  const [chkErr, setChkErr] = useState<string | null>(null);
  const [started, setStarted] = useState(false);
  const [st, reload] = useModelJob(started);
  const job = st?.job;
  const running = job?.status === "running";

  useEffect(() => {
    api.post<Check>("/api/setup/model/check").then(setChk).catch((e) => setChkErr((e as Error).message));
  }, []);
  const create = async () => {
    setStarted(true);
    try {
      await api.post("/api/setup/model/create");
      await reload();
    } finally {
      setStarted(false); // from here the job's own status keeps it polling
    }
  };

  if (job?.status === "done" && job.result?.model && st?.managed) {
    const r = job.result;
    return (
      <div className="space-y-2 rounded-lg border border-teal-300 bg-teal-50 p-3 text-sm dark:border-teal-700 dark:bg-teal-950/30">
        <p>
          ✅ WorkStation created <strong>{r.model}</strong> in your subscription ({st.managed.account}) and it answered. It's saved as your AI model.
        </p>
        {r.model !== r.best && (
          <p className="muted">
            Your subscription is on Microsoft's <strong>{r.tier ?? "starting"}</strong> quota tier, which doesn't include {r.best} yet. Microsoft moves
            subscriptions up as they use Foundry; WorkStation checks every day and moves to {r.best} by itself when it's there.
          </p>
        )}
        <button className="btn-primary" onClick={onDone}>
          Continue
        </button>
      </div>
    );
  }

  if (chkErr) return <p className="text-sm muted">WorkStation couldn't check your subscription ({chkErr}). Use your own model below, or skip for now.</p>;
  if (!chk) return <Waiting extras={false} steps={["Checking what your subscription allows…", "Looking at its Foundry quota…"]} />;

  const noQuota = chk.provider === "Registered" && !chk.choice;
  const where = chk.location && chk.location !== chk.asked && (
    <p className="muted">
      WorkStation can't use Azure AI Foundry in {chk.asked_label}, where your proxy is, so it puts your AI model in{" "}
      <strong>{chk.location_label}</strong>, the nearest region where it can. Your proxy stays where it is.
    </p>
  );
  return (
    <div className="space-y-2 rounded-lg border border-slate-200 p-3 text-sm dark:border-slate-700">
      <div className="font-semibold">Let WorkStation create it (recommended)</div>
      {noQuota ? (
        <p>
          Your subscription has no quota for any model WorkStation can use yet{chk.tier ? ` (Microsoft's ${chk.tier})` : ""}
          {chk.location_label ? ` in ${chk.location_label}` : ""}. You can{" "}
          <a className="underline" href={chk.quota_form} target="_blank" rel="noreferrer">
            request quota
          </a>
          , use your own model below, or skip this and add a model later in Settings.
        </p>
      ) : (
        <>
          <p>
            WorkStation creates an Azure AI Foundry resource in your subscription, in {chk.location_label || "your proxy's region"}, and deploys{" "}
            <strong>{chk.choice ?? "the best model your subscription allows"}</strong>
            {chk.tier && (
              <>
                {" "}
                (your subscription is on Microsoft's <strong>{chk.tier}</strong> quota tier)
              </>
            )}
            . It's billed to your subscription's Azure credit, by use.
          </p>
          {where}
          {chk.choice && chk.choice !== chk.best && (
            <p className="muted">
              {chk.best} isn't available on your tier yet, so WorkStation starts with {chk.choice} and moves to {chk.best} by itself once Microsoft moves
              your subscription up.
            </p>
          )}
          {chk.provider !== "Registered" && <p className="muted">It registers Azure AI services for your subscription first, which can take a minute.</p>}
          <button className="btn-primary" disabled={running || started} onClick={create}>
            {running || started ? "Creating…" : job?.status === "error" ? "Try again" : "Create my AI model"}
          </button>
        </>
      )}
      {(running || started) && <Waiting extras={false} steps={[job?.step ? `${job.step}…` : "Starting…"]} />}
      {job?.status === "error" && (
        <p className="text-red-600 dark:text-red-400">
          {job.error} You can try again, use your own model below, or skip for now.
        </p>
      )}
    </div>
  );
}
