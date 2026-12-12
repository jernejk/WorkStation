import EdgeExtensionSetup from "../components/EdgeExtensionSetup";
import CreateModel from "../components/CreateModel";
import Waiting from "../components/Waiting";
import SetupFact from "../components/SetupFact";
import { AppearanceFields, PersonaliseFields } from "../components/Personalise";
import { GitHubTokenForm } from "../components/GitHubToken";
import { OrganisationFields } from "../components/Organisation";
import { LOCALE } from "../lib/locale";
import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { CopilotUsage, ModelTest } from "../api/types";
import { loadSubscriptions, SubscriptionsProgress, type Subscription, type SubscriptionsStatus } from "../lib/azure";

type Azure = {
  signin: "none" | "pending" | "done" | "error";
  account: { name?: string; username?: string } | null;
  error: string | null;
  deploy: "none" | "running" | "done" | "error";
  deploy_error: string | null;
};
type Setup = {
  needed: boolean;
  model_enabled: boolean;
  azure: Azure;
  target: { subscription: string; resource_group: string; location: string } | null;
};
type Conn = { name: string; label: string; status: string; connected: boolean; portal: string };
type Profile = { dir: string; name: string; user: string | null };

const REGIONS = [
  ["australiaeast", "Australia East"],
  ["australiasoutheast", "Australia Southeast"],
  ["southeastasia", "Southeast Asia"],
  ["eastasia", "East Asia"],
  ["japaneast", "Japan East"],
  ["koreacentral", "Korea Central"],
  ["centralindia", "Central India"],
  ["uaenorth", "UAE North"],
  ["southafricanorth", "South Africa North"],
  ["uksouth", "UK South"],
  ["northeurope", "North Europe (Ireland)"],
  ["westeurope", "West Europe (Netherlands)"],
  ["francecentral", "France Central"],
  ["germanywestcentral", "Germany West Central"],
  ["swedencentral", "Sweden Central"],
  ["eastus", "East US"],
  ["centralus", "Central US"],
  ["westus2", "West US 2"],
  ["canadacentral", "Canada Central"],
  ["brazilsouth", "Brazil South"],
];

/** The region nearest this computer, from its time zone; Australia East if it can't tell. */
function nearestRegion(): string {
  const tz = Intl.DateTimeFormat().resolvedOptions().timeZone || "";
  const rules: [RegExp, string][] = [
    [/^Australia\/(Melbourne|Hobart|Adelaide|Victoria|Tasmania|South)/, "australiasoutheast"],
    [/^(Australia|Pacific\/(Auckland|Chatham|Fiji))/, "australiaeast"],
    [/^Asia\/(Singapore|Kuala_Lumpur|Jakarta|Bangkok|Manila|Ho_Chi_Minh|Saigon)/, "southeastasia"],
    [/^Asia\/(Hong_Kong|Taipei|Shanghai|Macau)/, "eastasia"],
    [/^Asia\/Tokyo/, "japaneast"],
    [/^Asia\/Seoul/, "koreacentral"],
    [/^Asia\/(Kolkata|Calcutta|Colombo|Dhaka|Kathmandu)/, "centralindia"],
    [/^Asia\/(Dubai|Muscat|Qatar|Bahrain|Riyadh|Kuwait)/, "uaenorth"],
    [/^Africa\//, "southafricanorth"],
    [/^Europe\/(London|Belfast|Guernsey|Jersey|Isle_of_Man)|^GB/, "uksouth"],
    [/^(Europe\/Dublin|Atlantic\/Reykjavik)/, "northeurope"],
    [/^Europe\/Paris/, "francecentral"],
    [/^Europe\/(Berlin|Vienna|Zurich|Busingen)/, "germanywestcentral"],
    [/^Europe\/(Stockholm|Oslo|Copenhagen|Helsinki)/, "swedencentral"],
    [/^Europe\//, "westeurope"],
    [/^America\/(Toronto|Montreal|Vancouver|Edmonton|Winnipeg|Halifax|Regina|St_Johns)/, "canadacentral"],
    [/^America\/(Sao_Paulo|Argentina|Santiago|Bogota|Lima|Montevideo)/, "brazilsouth"],
    [/^America\/(Los_Angeles|Phoenix|Denver|Boise|Anchorage)|^Pacific\/Honolulu/, "westus2"],
    [/^America\/(Chicago|Mexico_City)/, "centralus"],
    [/^America\//, "eastus"],
  ];
  return rules.find(([re]) => re.test(tz))?.[1] ?? "australiaeast";
}
// How far back the first collection goes (#110): the last two weeks always; older history in the background.
const BACK = [
  { days: 14, label: "Just the last two weeks", note: "Quickest. Fine if you're trying it out." },
  { days: 90, label: "The last 90 days", note: "Enough for most clients and topics to take shape." },
  { days: 365, label: "The last year", note: "The fullest picture, for long-running clients. Takes the longest to fetch." },
];

const STEPS = ["Azure", "Proxy", "Connections", "AI model", "Browser", "GitHub", "Organisation", "You", "Done"];
/** The conductor's pose on each page (frontend/public/setup/<pose>.png; the usual mascot until a page has its own). */
const POSES = ["ticket", "tracks", "thumbs", "chatting", "files", "credits", "organisation", "dog", "flag"];
/** How often the collector runs, in words: 15 -> "15 minutes", 60 -> "hour", 120 -> "2 hours". */
const intervalLabel = (minutes: number) => minutes >= 60 && minutes % 60 === 0
  ? (minutes === 60 ? "hour" : `${minutes / 60} hours`)
  : `${minutes} minutes`;
/** Anything that takes longer than this gets something to read while it waits. */
const SLOW = 2500;

function Step({ n, title, busy = false, children }: { n: number; title: string; busy?: boolean; children: React.ReactNode }) {
  return (
    <section className="card p-6">
      <div className="eyebrow">
        Step {n} of {STEPS.length}
      </div>
      <h2 className="mt-1 text-lg font-semibold">{title}</h2>
      <div className="mt-3 space-y-3 text-sm">{children}</div>
      <div className="mt-5">
        <SetupFact index={n - 1} pose={POSES[n - 1]} busy={busy} />
      </div>
    </section>
  );
}

function Err({ e }: { e: string | null | undefined }) {
  return e ? <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-900/30 dark:text-red-300">{e}</div> : null;
}

export default function SetupPage() {
  const [setup, setSetup] = useState<Setup | null>(null);
  const [step, setStep] = useState(0);
  const [back, setBack] = useState(90);
  const [collectInterval, setCollectInterval] = useState(15);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [subs, setSubs] = useState<Subscription[] | null>(null);
  const [subsStatus, setSubsStatus] = useState<SubscriptionsStatus | null>(null);
  const listing = useRef(false);
  const [target, setTarget] = useState({ subscription: "", resource_group: "WorkStation", location: nearestRegion() });
  const [conns, setConns] = useState<Conn[] | null>(null);
  const [model, setModel] = useState({ base_url: "", model: "", reasoning_effort: "low", api_key: "" });
  const [modelResult, setModelResult] = useState<ModelTest | null>(null);
  const [profiles, setProfiles] = useState<Profile[] | null>(null);
  const [picked, setPicked] = useState<string[]>([]);
  const [gh, setGh] = useState<CopilotUsage | null>(null);
  const [newToken, setNewToken] = useState(false);

  const load = async () => {
    const s = await api.get<Setup>("/api/setup");
    setSetup(s);
    try {
      const app = await api.get<{ collect_interval_minutes: number; collect_interval_options: number[] }>("/api/settings/app");
      setCollectInterval(app.collect_interval_minutes);
    } catch {
      // Settings not available yet (mid-setup); keep the default.
    }
    return s;
  };
  useEffect(() => {
    load().then((s) => {
      const again = new URLSearchParams(window.location.search).has("again"); // from Settings: start over
      if (!s.needed && !again) setStep(3); // already connected: go on to the model
      else if (s.target) setStep(1);
    });
  }, []);

  // Poll while Azure is doing something in the background.
  const waiting = setup?.azure.signin === "pending" || setup?.azure.deploy === "running";
  useEffect(() => {
    if (!waiting) return;
    const t = setInterval(load, 2000);
    return () => clearInterval(t);
  }, [waiting]);

  // Connections: check every few seconds until they're all signed in. One check at a time: a new one only starts once
  // the last has answered, so a slow Azure doesn't pile them up (which held up Connect).
  const [connErr, setConnErr] = useState<string | null>(null);
  const loadConns = () =>
    api.get<{ connections: Conn[] }>("/api/setup/connections").then((r) => {
      setConns(r.connections);
      setConnErr(null);
    });
  useEffect(() => {
    if (step !== 2) return;
    let live = true;
    let timer: number | undefined;
    const tick = async () => {
      try {
        await loadConns();
      } catch (e) {
        if (live) setConnErr((e as Error).message);
      }
      if (live) timer = window.setTimeout(tick, 5000);
    };
    tick();
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [step]);

  // Connect: the sign-in tab opens on the click itself, then goes to Azure's sign-in page once WorkStation has it. Opened
  // only after waiting for Azure, browsers block it as a pop-up, and nothing seemed to happen.
  const [blocked, setBlocked] = useState<{ label: string; link: string } | null>(null);
  async function connect(c: Conn) {
    setBlocked(null);
    const tab = window.open("", "_blank");
    tab?.document.write(
      "<!doctype html><title>WorkStation</title><body style='font-family:Segoe UI,sans-serif;margin:4rem auto;max-width:30rem'>" +
        "<h2>Opening the sign-in page…</h2><p>WorkStation is asking Azure for it. This usually takes a few seconds.</p></body>",
    );
    await act(async () => {
      try {
        const { link } = await api.post<{ link: string }>(`/api/setup/connections/${c.name}/consent`);
        if (tab && !tab.closed) tab.location.href = link;
        else setBlocked({ label: c.label, link });
      } catch (e) {
        tab?.close();
        throw e;
      }
    });
  }

  useEffect(() => {
    if (setup?.azure.signin === "done" && step === 0) setStep(1);
    if (setup?.azure.deploy === "done" && step === 1) setStep(2);
  }, [setup, step]);

  useEffect(() => {
    if (step === 1 && setup?.azure.signin === "done" && !subs && !listing.current) {
      listing.current = true;
      loadSubscriptions(setSubsStatus)
        .then((r) => {
          const list = r.subscriptions ?? [];
          setSubs(list);
          if (list.length) setTarget((t) => ({ ...t, subscription: t.subscription || list[0].id }));
        })
        .catch((e) => setErr((e as Error).message))
        .finally(() => (listing.current = false));
    }
    if (step === 4 && !profiles)
      api
        .get<{ profiles: Profile[]; selected: string[] }>("/api/setup/edge-profiles")
        .then((r) => {
          setProfiles(r.profiles);
          setPicked(r.selected.length ? r.selected : r.profiles.slice(0, 1).map((p) => p.dir));
        })
        .catch((e) => {
          setErr(`Couldn't list your Edge profiles: ${(e as Error).message}. You can choose them later in Settings.`);
          setProfiles([]);
        });
    if (step === 5 && !gh)
      api
        .get<CopilotUsage>("/api/copilot-usage")
        .then(setGh)
        .catch(() => setGh({ configured: false }));
  }, [step, setup, subs, profiles, gh]);

  async function act(fn: () => Promise<unknown>) {
    setBusy(true);
    setErr(null);
    try {
      await fn();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const az = setup?.azure;
  const allConnected = !!conns?.length && conns.every((c) => c.connected);

  return (
    <div className="min-h-full bg-slate-50 py-10 dark:bg-slate-900">
      <div className="mx-auto max-w-2xl space-y-5 px-4">
        <div className="flex items-center gap-3">
          <img src="/app-logo.svg" alt="" className="h-10 w-10" />
          <div>
            <h1 className="text-2xl font-bold">Set up WorkStation</h1>
            <p className="text-sm muted">About 10 minutes. Everything stays on this computer and in your own Azure subscription.</p>
          </div>
        </div>
        <ol className="flex flex-wrap gap-2 text-xs">
          {STEPS.map((s, i) => (
            <li
              key={s}
              aria-label={i < step ? `${s} (done)` : undefined}
              className={`rounded-full px-2.5 py-1 ${i === step ? "bg-brand-600 text-white" : i < step ? "bg-brand-100 text-brand-800 dark:bg-brand-900/50 dark:text-brand-200" : "bg-slate-200 text-slate-600 dark:bg-slate-700 dark:text-slate-300"}`}
            >
              {s}
            </li>
          ))}
        </ol>

        {step === 0 && (
          <Step n={1} title="Sign in to Azure" busy={az?.signin === "pending"}>
            <p>
              WorkStation reads your mail, calendar and Teams through a small Logic App in <strong>your own</strong> Azure subscription. It only
              runs when WorkStation calls it, so it costs very little. Sign in with the account that has the subscription.
            </p>
            <button className="btn-primary" disabled={busy || az?.signin === "pending"} onClick={() => act(async () => setSetup({ ...setup!, azure: await api.post<Azure>("/api/setup/azure/signin") }))}>
              {az?.signin === "pending" ? "Waiting for you to sign in in the browser…" : "Sign in to Azure"}
            </button>
            {az?.signin === "pending" && (
              <Waiting extras={false} delay={SLOW} steps={["Waiting for you to sign in, in the browser tab WorkStation opened…"]} />
            )}
            <Err e={az?.signin === "error" ? `Sign-in didn't work: ${az.error}` : null} />
          </Step>
        )}

        {step === 1 && (
          <Step n={2} title="Create your proxy" busy={(az?.signin === "done" && !subs) || az?.deploy === "running"}>
            {az?.account && <p className="muted">Signed in as {az.account.username ?? az.account.name}.</p>}
            {az?.signin !== "done" ? (
              <>
                <p>WorkStation was restarted since you signed in. Sign in again to carry on.</p>
                <button className="btn-primary" onClick={() => act(async () => setSetup({ ...setup!, azure: await api.post<Azure>("/api/setup/azure/signin") }))}>
                  {az?.signin === "pending" ? "Waiting for you to sign in…" : "Sign in to Azure"}
                </button>
              </>
            ) : (
              <>
                <label className="block">
                  <span className="eyebrow mb-1 block">Subscription</span>
                  <select className="input" value={target.subscription} disabled={!subs} onChange={(e) => setTarget({ ...target, subscription: e.target.value })}>
                    {!subs && <option value="">Looking for your subscriptions…</option>}
                    {(subs ?? []).map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.name} ({s.id.slice(0, 8)}…)
                      </option>
                    ))}
                  </select>
                  <div className="mt-1.5">
                    <SubscriptionsProgress s={subsStatus} />
                  </div>
                  {subs && !subs.length && <span className="text-red-600">This account has no Azure subscriptions it can use.</span>}
                </label>
                {!subs && <Waiting extras={false} delay={SLOW} steps={["Looking for your subscriptions in each of your Azure directories…"]} />}
                <div className="grid gap-3 sm:grid-cols-2">
                  <label className="block">
                    <span className="eyebrow mb-1 block">Resource group (new)</span>
                    <input className="input" value={target.resource_group} onChange={(e) => setTarget({ ...target, resource_group: e.target.value })} />
                  </label>
                  <label className="block">
                    <span className="eyebrow mb-1 block">Region</span>
                    <select className="input" value={target.location} onChange={(e) => setTarget({ ...target, location: e.target.value })}>
                      {REGIONS.map(([v, l]) => (
                        <option key={v} value={v}>
                          {l}
                        </option>
                      ))}
                    </select>
                  </label>
                </div>
                <div className="flex flex-wrap gap-2">
                  <button className="btn-primary" disabled={busy || az?.deploy === "running" || !target.subscription} onClick={() => act(async () => { await api.post("/api/setup/deploy", target); await load(); })}>
                    {az?.deploy === "running" ? "Creating… (a minute or two)" : "Create the proxy"}
                  </button>
                  {setup?.target && az?.deploy !== "running" && (
                    <button className="btn-secondary" onClick={() => setStep(2)}>
                      Already created: go to connections
                    </button>
                  )}
                </div>
                <Err e={az?.deploy === "error" ? az.deploy_error : null} />
                {az?.deploy === "running" && (
                  <Waiting
                    extras={false}
                    steps={[
                      "Creating the resource group…",
                      "Deploying the Logic App and its Microsoft 365 connections…",
                      "Waiting for Azure to finish. This usually takes a minute or two…",
                    ]}
                  />
                )}
              </>
            )}
          </Step>
        )}

        {step === 2 && (
          <Step n={3} title="Connect your Microsoft 365 data" busy={!conns}>
            <p>
              Choose <strong>Connect</strong> on each one and sign in as yourself with your work account. Each opens a sign-in tab that closes itself
              when it's done. Connecting lets WorkStation read; it changes nothing in Microsoft 365 unless you turn on saving email drafts or
              posting Teams replies in <strong>Settings</strong>.
            </p>
            <p className="text-xs muted">
              The sign-in page may say the app is from <strong>a different organization</strong> and ask you to accept its permissions. That's
              expected: it's Microsoft's own connector for Logic Apps, running in your Azure subscription. Choose <strong>Accept</strong>.
            </p>
            <ul className="divide-y divide-slate-100 rounded-lg border border-slate-200 dark:divide-slate-700 dark:border-slate-700">
              {(conns ?? []).map((c) => (
                <li key={c.name} className="flex items-center gap-3 px-3 py-2">
                  <span className="w-5">{c.connected ? "✅" : "○"}</span>
                  <span className="flex-1">{c.label}</span>
                  {!c.connected && (
                    <>
                      <a className="text-xs text-brand-700 underline dark:text-brand-300" href={c.portal} target="_blank" rel="noreferrer" title="If Connect doesn't work: Edit API connection, Authorize, Save">
                        portal
                      </a>
                      <button className="btn-secondary py-1" disabled={busy} onClick={() => connect(c)}>
                        Connect
                      </button>
                    </>
                  )}
                </li>
              ))}
              {!conns && <li className="px-3 py-2 muted">Checking…</li>}
            </ul>
            {!conns && <Waiting extras={false} delay={SLOW} steps={["Asking Azure which connections are signed in…"]} />}
            {blocked && (
              <div className="rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 dark:border-amber-800 dark:bg-amber-950/40">
                The sign-in page for {blocked.label} couldn't open by itself.{" "}
                <a className="font-semibold text-brand-700 underline dark:text-brand-300" href={blocked.link} target="_blank" rel="noreferrer" onClick={() => setBlocked(null)}>
                  Open it
                </a>
              </div>
            )}
            <Err e={connErr && `Couldn't check the connections: ${connErr} WorkStation keeps trying.`} />
            <div className="flex flex-wrap gap-2">
              <button className="btn-primary" disabled={busy || !conns} onClick={() => act(async () => { await api.post("/api/setup/finish"); await load(); setStep(3); })}>
                {allConnected ? "Continue" : "Continue with what's connected"}
              </button>
            </div>
            {conns && !allConnected && <p className="text-xs muted">Anything not connected is skipped when WorkStation collects; you can come back to it from Settings.</p>}
          </Step>
        )}

        {step === 3 && (
          <Step n={4} title="AI model" busy={busy}>
            <p>
              WorkStation uses an Azure AI Foundry model to understand conversations, answer Ask and prepare meetings. Without one, it still works with
              simpler rules.
            </p>
            {setup?.model_enabled && <p className="text-teal-700 dark:text-teal-300">✅ A model is already set up. You can change it here or in Settings.</p>}
            {!setup?.model_enabled && <CreateModel onDone={() => setStep(4)} />}
            <div className="pt-1 text-sm font-semibold">{setup?.model_enabled ? "Change it" : "Or use your own model"}</div>
            <p className="text-xs muted">The endpoint, deployment name and key of a model you (or someone else) already created in Azure AI Foundry.</p>
            <input className="input" placeholder="Endpoint: https://<resource>.services.ai.azure.com/openai/v1" value={model.base_url} onChange={(e) => setModel({ ...model, base_url: e.target.value })} />
            <div className="grid gap-3 sm:grid-cols-2">
              <input className="input" placeholder="Model (deployment name)" value={model.model} onChange={(e) => setModel({ ...model, model: e.target.value })} />
              <input className="input" type="password" placeholder="API key" autoComplete="new-password" value={model.api_key} onChange={(e) => setModel({ ...model, api_key: e.target.value })} />
            </div>
            <div className="flex flex-wrap gap-2">
              <button
                className="btn-primary"
                disabled={busy || !model.base_url || !model.model || !model.api_key}
                onClick={() =>
                  act(async () => {
                    const t = await api.post<ModelTest>("/api/settings/model/test", model);
                    setModelResult(t);
                    if (t.ok) {
                      await api.put("/api/settings/model", model);
                      setStep(4);
                    }
                  })
                }
              >
                Test and save
              </button>
              <button className="btn-secondary" onClick={() => setStep(4)}>
                {setup?.model_enabled ? "Keep the current model" : "Skip for now"}
              </button>
            </div>
            {modelResult && !modelResult.ok && <Err e={modelResult.message} />}
            {busy && <Waiting extras={false} delay={SLOW} steps={["Sending the model a test question…", "Waiting for its answer…"]} />}
          </Step>
        )}

        {step === 4 && (
          <Step n={5} title="Your work browser" busy={!profiles || busy}>
            <p>
              WorkStation can read the history of your <strong>work</strong> Edge profile, to show the documents and pages you use for each client. Only tick
              work profiles; nothing is read from the others.
            </p>
            {!profiles && <Waiting extras={false} delay={SLOW} steps={["Looking for your Edge profiles…", "Checking which of them have browsing history…"]} />}
            {(profiles ?? []).map((p) => (
              <label key={p.dir} className="flex items-center gap-2">
                <input type="checkbox" checked={picked.includes(p.dir)} onChange={(e) => setPicked(e.target.checked ? [...picked, p.dir] : picked.filter((x) => x !== p.dir))} />
                <span>
                  {p.name} {p.user && <span className="muted">({p.user})</span>}
                </span>
              </label>
            ))}
            {profiles && !profiles.length && <p className="muted">No Edge profiles found.</p>}
            <EdgeExtensionSetup beforeSetUp={async () => void (await api.put("/api/settings/app", { browser_profiles: picked }))} />
            <button className="btn-primary" disabled={busy || !profiles} onClick={() => act(async () => { await api.put("/api/settings/app", { browser_profiles: picked }); setStep(5); })}>
              {!profiles || picked.length ? "Save and continue" : "Continue without browser history"}
            </button>
            {busy && <Waiting extras={false} delay={SLOW} steps={["Saving your choice…"]} />}
          </Step>
        )}

        {step === 5 && (
          <Step n={6} title="GitHub Copilot credits (optional)" busy={!gh}>
            <p>
              If you use <strong>GitHub Copilot</strong>, WorkStation can show how many premium requests you've used, what's left and whether your pace will
              last until they reset, in the sidebar and on <strong>Token burn</strong>. It only reads those numbers. No GitHub Copilot? Skip this; you can
              add it any time in <strong>Settings → Connection and accounts</strong>.
            </p>
            {gh?.configured && !newToken ? (
              <>
                <p className="text-teal-700 dark:text-teal-300">
                  ✅ Connected{gh.login ? <> as <strong>{gh.login}</strong></> : ""}
                  {gh.unlimited ? ": your premium requests are unlimited." : gh.entitlement ? `: ${(gh.remaining ?? 0).toLocaleString(LOCALE)} of ${gh.entitlement.toLocaleString(LOCALE)} left.` : "."}
                </p>
                {gh.error && <Err e={gh.error} />}
                <div className="flex flex-wrap gap-2">
                  <button className="btn-primary" onClick={() => setStep(6)}>
                    Continue
                  </button>
                  <button className="btn-secondary" onClick={() => setNewToken(true)}>
                    Use a different token
                  </button>
                </div>
              </>
            ) : (
              <>
                <GitHubTokenForm
                  replacing={newToken}
                  onSaved={(u) => {
                    setGh(u);
                    setNewToken(false);
                    setStep(6);
                  }}
                />
                <button className="btn-secondary" disabled={!gh} onClick={() => (setNewToken(false), setStep(6))}>
                  {gh?.configured ? "Keep the current token" : "Skip: I don't use GitHub Copilot"}
                </button>
              </>
            )}
          </Step>
        )}

        {step === 6 && (
          <Step n={7} title="Your organisation">
            <p>
              Who you work for, so WorkStation can tell colleagues from partners and clients. It's worked out from your sign-in; check it, add any other
              domains your colleagues use, and any partners you work alongside. You can change it later in <strong>Settings</strong>.
            </p>
            <div className="rounded-lg border border-slate-200 p-4 dark:border-slate-700">
              <OrganisationFields probe saveLabel="Save and continue" onSaved={() => setStep(7)} />
            </div>
          </Step>
        )}

        {step === 7 && (
          <Step n={8} title="Make it yours">
            <p>
              A few things about you, so WorkStation fits how you work. You can change any of them later in <strong>Settings</strong>, along with
              people to keep out of WorkStation and what to keep from Viva Engage.
            </p>
            <div className="space-y-5 rounded-lg border border-slate-200 p-4 dark:border-slate-700">
              <AppearanceFields />
              <PersonaliseFields saveLabel="Save and continue" onSaved={() => setStep(8)} />
            </div>
          </Step>
        )}

        {step === 8 && (
          <Step n={9} title="All set">
            <p>
              WorkStation now collects every {intervalLabel(collectInterval)} while it's running (it lives in the tray). The first collection reads the last two weeks, so give it a
              few minutes.
            </p>
            <fieldset className="space-y-2 rounded-lg border border-slate-200 p-3 dark:border-slate-700">
              <legend className="px-1 text-sm font-semibold">How far back should it go?</legend>
              {BACK.map((o) => (
                <label key={o.days} className="flex cursor-pointer items-start gap-2 text-sm">
                  <input type="radio" name="back" className="mt-1" checked={back === o.days} onChange={() => setBack(o.days)} />
                  <span>
                    <strong>{o.label}</strong> <span className="muted">{o.note}</span>
                  </span>
                </label>
              ))}
              <p className="text-xs muted">
                Older email and chats are fetched in the background between collections, so you can use WorkStation straight away. You can fetch more any
                time in <strong>Settings → History</strong>.
              </p>
            </fieldset>
            <ul className="list-disc space-y-1 pl-5">
              <li>
                It starts when you sign in to Windows, so it's always collecting. Unticked that in the installer? Tray menu →{" "}
                <strong>Start when I sign in</strong>.
              </li>
              <li>
                Skipped the Edge extension? Tray menu → <strong>Set up the Edge extension</strong> any time.
              </li>
            </ul>
            <button className="btn-primary" disabled={busy} onClick={() => act(async () => { if (back > 14) await api.post("/api/history", { days: back }); await api.post("/api/run"); window.location.assign("/"); })}>
              Start collecting
            </button>
          </Step>
        )}

        <p className="text-xs leading-relaxed muted">
          WorkStation sends a daily usage summary: counts and a random installation ID, never names or content.
          The ID links reports across days and survives updates. Turn reporting off in Settings → Privacy;
          any existing ID stays on this PC for reuse if reporting is turned back on.
        </p>
        <Err e={err} />
      </div>
    </div>
  );
}
