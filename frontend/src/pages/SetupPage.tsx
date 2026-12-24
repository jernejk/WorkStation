import EdgeExtensionSetup from "../components/EdgeExtensionSetup";
import OutlookSignIn, { type Entry } from "../components/OutlookSignIn";
import { connectionChanged, type Connection, useDirectOutlook, type Way } from "../lib/outlook";
import ModelSelector from "../components/ModelSelector";
import { useApi } from "../lib/useApi";
import Waiting from "../components/Waiting";
import SetupFact from "../components/SetupFact";
import { AppearanceFields, PersonaliseFields } from "../components/Personalise";
import { GitHubTokenForm } from "../components/GitHubToken";
import { OrganisationFields } from "../components/Organisation";
import { LOCALE } from "../lib/locale";
import { createContext, useContext, useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { CopilotUsage, ModelConfig, StatusInfo } from "../api/types";
import {
  BackupFacts, ChoiceCard, Note, Progress, RESTORED_KEY, RestoreFlow, serviceName, TurnOnForm, useBackup, useFolders,
  type BackupStatus, type Reconnect,
} from "../components/Backup";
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
  app: Connection;
};
type Conn = { name: string; label: string; status: string; connected: boolean; portal: string };
type Profile = { dir: string; name: string; user: string | null };

type Region = { name: string; label: string; group: string };

/** Only if Azure can't say which regions the subscription has (normally the list comes from Azure, GH#38). */
const COMMON_REGIONS: Region[] = [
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
].map(([name, label]) => ({ name, label, group: "" }));

/**
 * A region near this computer, from its time zone; Australia East if it can't tell. Only a starting point: WorkStation
 * suggests the region nearest it that the subscription can use, so it needn't be one the subscription has.
 */
function nearestRegion(): string {
  const tz = Intl.DateTimeFormat().resolvedOptions().timeZone || "";
  const rules: [RegExp, string][] = [
    [/^Australia\/(Melbourne|Hobart|Adelaide|Victoria|Tasmania|South)/, "australiasoutheast"],
    [/^Pacific\/(Auckland|Chatham)|^NZ/, "newzealandnorth"],
    [/^(Australia|Pacific\/Fiji)/, "australiaeast"],
    [/^Asia\/(Singapore|Bangkok|Manila|Ho_Chi_Minh|Saigon)/, "southeastasia"],
    [/^Asia\/Kuala_Lumpur/, "malaysiawest"],
    [/^Asia\/Jakarta/, "indonesiacentral"],
    [/^Asia\/Taipei/, "taiwannorth"],
    [/^Asia\/(Hong_Kong|Shanghai|Macau)/, "eastasia"],
    [/^Asia\/Tokyo/, "japaneast"],
    [/^Asia\/Seoul/, "koreacentral"],
    [/^Asia\/(Kolkata|Calcutta|Colombo|Dhaka|Kathmandu)/, "centralindia"],
    [/^Asia\/(Qatar|Bahrain)/, "qatarcentral"],
    [/^Asia\/(Dubai|Muscat|Riyadh|Kuwait)/, "uaenorth"],
    [/^Asia\/(Jerusalem|Tel_Aviv)/, "israelcentral"],
    [/^Africa\//, "southafricanorth"],
    [/^Europe\/(London|Belfast|Guernsey|Jersey|Isle_of_Man)|^GB/, "uksouth"],
    [/^(Europe\/Dublin|Atlantic\/Reykjavik)/, "northeurope"],
    [/^Europe\/Paris/, "francecentral"],
    [/^Europe\/(Berlin|Vienna|Busingen)/, "germanywestcentral"],
    [/^Europe\/Zurich/, "switzerlandnorth"],
    [/^Europe\/Oslo/, "norwayeast"],
    [/^Europe\/(Stockholm|Copenhagen|Helsinki)/, "swedencentral"],
    [/^Europe\/Madrid/, "spaincentral"],
    [/^Europe\/Rome/, "italynorth"],
    [/^Europe\/Warsaw/, "polandcentral"],
    [/^Europe\//, "westeurope"],
    [/^America\/(Toronto|Montreal|Vancouver|Edmonton|Winnipeg|Halifax|Regina|St_Johns)/, "canadacentral"],
    [/^America\/Mexico_City/, "mexicocentral"],
    [/^America\/Santiago/, "chilecentral"],
    [/^America\/(Sao_Paulo|Argentina|Bogota|Lima|Montevideo)/, "brazilsouth"],
    [/^America\/(Los_Angeles|Phoenix|Denver|Boise|Anchorage)|^Pacific\/Honolulu/, "westus2"],
    [/^America\/Chicago/, "centralus"],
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

/** The pages in order, and the conductor's pose on each (frontend/public/setup/<pose>.png; the usual mascot until a page
 *  has its own). A new page is one more line here. `way`: only for that way of connecting Microsoft 365. */
const STEPS = [
  { id: "start", label: "Start", pose: "thumbs" },
  { id: "microsoft365", label: "Microsoft 365", pose: "tracks" },
  { id: "azure", label: "Azure", pose: "ticket", way: "proxy" },
  { id: "proxy", label: "Proxy", pose: "tracks", way: "proxy" },
  { id: "connections", label: "Connections", pose: "thumbs", way: "proxy" },
  { id: "outlook", label: "Outlook", pose: "thumbs", way: "direct" },
  { id: "model", label: "AI model", pose: "chatting" },
  { id: "browser", label: "Browser", pose: "files" },
  { id: "github", label: "GitHub", pose: "credits" },
  { id: "organisation", label: "Organisation", pose: "organisation" },
  { id: "you", label: "You", pose: "dog" },
  { id: "backup", label: "Backup", pose: "files" },
  { id: "done", label: "Done", pose: "flag" },
] as const;
type StepId = (typeof STEPS)[number]["id"];
/** The pages each thing to reconnect after a restore needs. */
const RECONNECT: Record<Reconnect["step"], StepId[]> = {
  microsoft365: ["microsoft365", "azure", "proxy", "connections", "outlook"],
  model: ["model"],
  browser: ["browser"],
  github: ["github"],
  backup: ["backup"],
};
/** The pages for the way chosen (neither's until one is). After a restore only what has to be reconnected is left. */
function pagesFor(way: Way | null, reconnect: Reconnect[] | null = null) {
  const shown = STEPS.filter((s) => !("way" in s) || s.way === way);
  if (!reconnect) return shown;
  const wanted = new Set<StepId>(["start", "done", ...reconnect.flatMap((r) => RECONNECT[r.step] ?? [])]);
  return shown.filter((s) => wanted.has(s.id));
}
const Pages = createContext<readonly (typeof STEPS)[number][]>(STEPS);
/** Where setup is up to, so reloading the page doesn't start it again. */
const STEP_KEY = "saw_setup_step";
/** The only pages there can be before WorkStation is connected. */
const BEFORE_CONNECTED: StepId[] = ["start", "microsoft365", "azure", "proxy", "connections", "outlook"];

function savedRestore(): { reconnect: Reconnect[]; step?: StepId } | null {
  try {
    const v = JSON.parse(localStorage.getItem(RESTORED_KEY) || "null");
    return Array.isArray(v?.reconnect) ? v : null;
  } catch {
    return null;
  }
}
function forget() {
  localStorage.removeItem(RESTORED_KEY);
  sessionStorage.removeItem(STEP_KEY);
}
/** Anything that takes longer than this gets something to read while it waits. */
const SLOW = 2500;

/** The two ways to connect Microsoft 365, side by side. Neither is chosen for anyone. */
const WAYS: { id: Way; label: string; note: string }[] = [
  {
    id: "direct",
    label: "Sign in with Microsoft",
    note: "Outlook mail and calendar, straight from Microsoft. No Azure subscription needed. Your organisation may need to approve it once. Teams, files and tasks aren't included yet.",
  },
  {
    id: "proxy",
    label: "Logic App in your Azure subscription",
    note: "Outlook, Teams, files and tasks. Works where direct sign-in isn't allowed. Needs an Azure subscription; costs very little to run.",
  },
];

function Step({ id, title, busy = false, children }: { id: StepId; title: string; busy?: boolean; children: React.ReactNode }) {
  const pages = useContext(Pages);
  const i = pages.findIndex((s) => s.id === id);
  return (
    <section className="card p-6">
      <div className="eyebrow">
        Step {i + 1} of {pages.length}
      </div>
      <h2 className="mt-1 text-lg font-semibold">{title}</h2>
      <div className="mt-3 space-y-3 text-sm">{children}</div>
      <div className="mt-5">
        <SetupFact index={i} pose={pages[i]?.pose ?? "flag"} busy={busy} />
      </div>
    </section>
  );
}

function Err({ e }: { e: string | null | undefined }) {
  return e ? <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-900/30 dark:text-red-300">{e}</div> : null;
}

/** The first page: set up from new, or bring everything back from a backup. */
function Start({ hasData, reconnect, running, onContinue }: {
  hasData: boolean; reconnect: Reconnect[] | null; running: BackupStatus["progress"]; onContinue: () => void;
}) {
  const [choice, setChoice] = useState<"setup" | "restore">("setup");
  if (reconnect) {
    const first = reconnect[0]?.step;
    return (
      <Step id="start" title="Restored">
        <p role="status">Your data and settings are back. Sign-ins and keys aren't part of a backup, so there are a few things to reconnect:</p>
        <ul className="list-disc space-y-1 pl-5">
          {reconnect.map((r) => (
            <li key={r.step}>{r.text}</li>
          ))}
        </ul>
        <button className="btn-primary" autoFocus onClick={onContinue}>
          {first === "microsoft365" ? "Reconnect Microsoft 365" : "Continue"}
        </button>
      </Step>
    );
  }
  if (running)
    return (
      <Step id="start" title="Restore from a backup" busy>
        <p>A restore is still running. This page reloads when it's finished.</p>
        <Progress progress={running} />
      </Step>
    );
  return (
    <Step id="start" title="Start">
      {hasData && (
        <Note>WorkStation already has data on this PC. Setting up again keeps it. Restoring from a backup replaces it, and asks you first.</Note>
      )}
      <fieldset className="grid gap-3 sm:grid-cols-2">
        <legend className="sr-only">How would you like to start?</legend>
        <ChoiceCard name="start" title="Set up WorkStation" checked={choice === "setup"} onChange={() => setChoice("setup")}>
          Connect Microsoft 365 and choose how it works
        </ChoiceCard>
        <ChoiceCard name="start" title="Restore from a backup" checked={choice === "restore"} onChange={() => setChoice("restore")}>
          Moving to a new PC, or starting again after a problem
        </ChoiceCard>
      </fieldset>
      {choice === "setup" && (
        <button className="btn-primary" onClick={onContinue}>
          Continue
        </button>
      )}
      {/* Stays on the page when hidden, so changing your mind loses nothing. */}
      <div hidden={choice !== "restore"}>
        <RestoreFlow />
      </div>
    </Step>
  );
}

/** Where backup got to, on the last page: the first one may still be running. */
function BackupLine({ failed }: { failed: string | null }) {
  const { data } = useBackup();
  const { data: folders } = useFolders();
  if (!data) return null;
  if (data.enabled && data.error) return <Note>Backup is on, but the last one didn't finish: {data.error} See Settings → Backup.</Note>;
  if (data.enabled)
    return (
      <p>
        ✅ Daily backup is on, saved in <strong className="break-all">{serviceName(data.path!, folders)}</strong>.
        {data.progress ? " The first backup is being made in the background." : data.last ? " The first backup is saved in the folder." : ""}
      </p>
    );
  if (data.progress === "waiting") return <p>The first backup starts when the collection finishes.</p>;
  return failed ? <Note>Backup isn't on: {failed} You can turn it on in Settings → Backup.</Note> : null;
}

export default function SetupPage() {
  const [setup, setSetup] = useState<Setup | null>(null);
  const [step, setStep] = useState<StepId>("start");
  const [ready, setReady] = useState(false); // nothing shows until where to start is known
  const [reconnect, setReconnect] = useState<Reconnect[] | null>(null); // after a restore
  const [hasData, setHasData] = useState(false);
  const [backupFailed, setBackupFailed] = useState<string | null>(null);
  const [way, setWay] = useState<Way | null>(null);
  const [entry, setEntry] = useState<Entry>({}); // kept while looking at the other way
  const direct = useDirectOutlook();
  const pages = pagesFor(way, reconnect);
  const at = pages.findIndex((s) => s.id === step);
  const next = () => setStep(pages[Math.min(at + 1, pages.length - 1)].id);
  // Reloaded while a restore was running: the server carries on, and its answer went to the page that's gone.
  const [running, setRunning] = useState<BackupStatus["progress"]>(null);
  const backup = useBackup(!!running);
  const { data: folders } = useFolders();
  const [days, setDays] = useState(90);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [subs, setSubs] = useState<Subscription[] | null>(null);
  const [subsStatus, setSubsStatus] = useState<SubscriptionsStatus | null>(null);
  const listing = useRef(false);
  const [target, setTarget] = useState({ subscription: "", resource_group: "WorkStation", location: nearestRegion() });
  const [regions, setRegions] = useState<Region[] | null>(null);
  const [regionsNote, setRegionsNote] = useState<string | null>(null);
  const regionChosen = useRef(false); // picked by hand: kept when the subscription changes, if it has it
  const [conns, setConns] = useState<Conn[] | null>(null);
  const model = useApi<ModelConfig>(step === "model" ? "/api/settings/model" : null);
  const [profiles, setProfiles] = useState<Profile[] | null>(null);
  const [picked, setPicked] = useState<string[]>([]);
  const [gh, setGh] = useState<CopilotUsage | null>(null);
  const [newToken, setNewToken] = useState(false);

  const load = async () => {
    const s = await api.get<Setup>("/api/setup");
    setSetup(s);
    return s;
  };
  useEffect(() => {
    /** Where to carry on: after a reload or a restore, or from Settings (?again=1 starts over, ?way= opens that way). */
    const open = async () => {
      const query = new URLSearchParams(window.location.search);
      const asked = WAYS.find((w) => w.id === query.get("way"))?.id;
      const again = query.has("again");
      if (again) {
        forget();
        window.history.replaceState(null, "", asked ? `/setup?way=${asked}` : "/setup"); // so that a reload stays on the page it's on
      }
      const [s, status, now] = await Promise.all([
        load(),
        api.get<StatusInfo>("/api/status").catch(() => null),
        api.get<BackupStatus>("/api/backup").catch(() => null),
      ]);
      const inUse: Way | null = s.app.outlook.active ? "direct" : s.app.proxy_set ? "proxy" : null;
      const first = (w: Way): StepId => (w === "direct" ? "outlook" : s.target ? "proxy" : "azure");
      const started = s.target || s.azure.signin !== "none" ? "proxy" : null; // part-way through the Logic App's pages
      const going = asked ?? inUse ?? started;
      setWay(going);
      const data = !!status && status.counts.items + status.counts.threads + status.counts.events > 0;
      setHasData(data || !s.needed);
      let restore = savedRestore();
      if (restore && status && !data) {
        forget(); // left from data that has since been removed
        restore = null;
      }
      const saved = sessionStorage.getItem(STEP_KEY) as StepId | null;
      const page = pagesFor(going).find((p) => p.id === saved);
      if (now?.progress === "checking" || now?.progress === "restoring") {
        setRunning(now.progress);
        setStep("start"); // wherever setup was up to, the restore comes first
      } else if (restore) {
        setReconnect(restore.reconnect);
        const left = pagesFor(going, restore.reconnect);
        setStep(left.some((p) => p.id === restore.step) ? restore.step! : "start");
      } else if (asked && asked !== inUse) setStep(page && "way" in page ? page.id : first(asked)); // switching
      else if (again) setStep("start");
      else if (page && (inUse || BEFORE_CONNECTED.includes(page.id))) setStep(page.id);
      else setStep(inUse ? "model" : started ? first("proxy") : "start"); // already connected: go on to the model
      setReady(true);
    };
    open().catch((e) => setErr((e as Error).message));
  }, []);

  useEffect(() => {
    if (!ready) return;
    if (reconnect) localStorage.setItem(RESTORED_KEY, JSON.stringify({ reconnect, step: step === "start" ? undefined : step }));
    else sessionStorage.setItem(STEP_KEY, step);
  }, [ready, reconnect, step]);

  useEffect(() => {
    if (running && backup.data && !backup.data.progress) window.location.reload();
  }, [running, backup.data]);

  /** Show this way's pages, and remember it in the address so a refresh comes back to it. */
  function follow(w: Way, to: StepId) {
    const url = new URL(window.location.href);
    url.searchParams.set("way", w);
    window.history.replaceState(null, "", url);
    setWay(w);
    setErr(null);
    setStep(to);
  }
  const app = setup?.app;
  const switching = way === "proxy" && !!app?.outlook.active && !!app.proxy_set;
  async function useProxySetUp() {
    await act(async () => {
      await api.post("/api/setup/outlook/proxy");
      connectionChanged();
      await load();
      follow("proxy", "model");
    });
  }
  /** From direct sign-in: on to the Logic App, whether it's already there or still to set up. */
  async function useLogicApp() {
    if (app?.outlook.active && app.proxy_set) await useProxySetUp();
    else follow("proxy", app?.proxy_set ? "model" : setup?.target ? "proxy" : "azure");
  }
  const back = (
    <button type="button" className="btn-secondary" onClick={() => (setErr(null), setStep("microsoft365"))}>
      Back
    </button>
  );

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
    if (step !== "connections") return;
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
    if (setup?.azure.signin === "done" && step === "azure") setStep("proxy");
    if (setup?.azure.deploy === "done" && step === "proxy") setStep("connections");
  }, [setup, step]);

  useEffect(() => {
    if (step === "proxy" && setup?.azure.signin === "done" && !subs && !listing.current) {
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
    if (step === "browser" && !profiles)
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
    if (step === "github" && !gh)
      api
        .get<CopilotUsage>("/api/copilot-usage")
        .then(setGh)
        .catch(() => setGh({ configured: false }));
  }, [step, setup, subs, profiles, gh]);

  // The regions this subscription can put the proxy in, from Azure, with the one nearest this computer chosen.
  useEffect(() => {
    if (step !== "proxy" || !target.subscription) return;
    let live = true;
    setRegions(null);
    const q = new URLSearchParams({ subscription: target.subscription, near: nearestRegion() });
    const keep = (list: Region[], fallback: string) =>
      setTarget((t) => (regionChosen.current && list.some((r) => r.name === t.location) ? t : { ...t, location: fallback }));
    api
      .get<{ regions: Region[]; suggested: string | null }>(`/api/setup/azure/regions?${q}`)
      .then((r) => {
        if (!live) return;
        if (!r.regions.length) throw new Error("Azure didn't list any");
        setRegions(r.regions);
        setRegionsNote(null);
        keep(r.regions, r.suggested ?? r.regions[0].name);
      })
      .catch((e) => {
        if (!live) return;
        setRegions(COMMON_REGIONS);
        setRegionsNote(`WorkStation couldn't list this subscription's regions (${(e as Error).message}), so these are the most common ones.`);
        const guess = nearestRegion();
        keep(COMMON_REGIONS, COMMON_REGIONS.some((r) => r.name === guess) ? guess : COMMON_REGIONS[0].name);
      });
    return () => {
      live = false;
    };
  }, [step, target.subscription]);
  const regionGroups = Object.entries(
    (regions ?? []).reduce<Record<string, Region[]>>((g, r) => ({ ...g, [r.group]: [...(g[r.group] ?? []), r] }), {}),
  );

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
            <p className="text-sm muted">About 10 minutes. Choose where your work is analysed in the AI model step.</p>
          </div>
        </div>
        <ol className="flex flex-wrap gap-2 text-xs" aria-label="Setup steps">
          {pages.map((s, i) => (
            <li
              key={s.id}
              aria-label={i < at ? `${s.label} (done)` : undefined}
              aria-current={i === at ? "step" : undefined}
              className={`rounded-full px-2.5 py-1 ${i === at ? "bg-brand-600 text-white" : i < at ? "bg-brand-100 text-brand-800 dark:bg-brand-900/50 dark:text-brand-200" : "bg-slate-200 text-slate-600 dark:bg-slate-700 dark:text-slate-300"}`}
            >
              {s.label}
            </li>
          ))}
        </ol>

        <Pages.Provider value={pages}>
        {!ready && !err && <p className="muted">Loading…</p>}

        {ready && step === "start" && <Start hasData={hasData} reconnect={reconnect} running={running} onContinue={next} />}

        {ready && setup && step === "microsoft365" && (
          <Step id="microsoft365" title="Connect Microsoft 365" busy={busy}>
            <p>
              Choose how WorkStation reads your Microsoft 365. Which one works can depend on your organisation. You can switch at any time in{" "}
              <strong>Settings</strong>.
            </p>
            <fieldset className="grid gap-3 sm:grid-cols-2">
              <legend className="sr-only">How to connect Microsoft 365</legend>
              {WAYS.map((w) => (
                <label
                  key={w.id}
                  className={`flex cursor-pointer items-start gap-3 rounded-lg border p-4 ${way === w.id ? "border-brand-600 ring-2 ring-brand-600 dark:border-brand-400 dark:ring-brand-400" : "border-slate-200 dark:border-slate-600"}`}
                >
                  <input type="radio" name="way" className="mt-1" checked={way === w.id} onChange={() => setWay(w.id)} aria-labelledby={`way-${w.id}`} aria-describedby={`way-${w.id}-note`} />
                  <span>
                    <span id={`way-${w.id}`} className="block font-semibold">
                      {w.label}
                    </span>
                    <span id={`way-${w.id}-note`} className="mt-1 block">
                      {w.note}
                    </span>
                    {w.id === "direct" && !setup.app.outlook.published && (
                      <span className="mt-1 block muted">Needs an application (client) ID, from your IT team or one you register.</span>
                    )}
                  </span>
                </label>
              ))}
            </fieldset>
            {switching && (
              <p>
                Your Logic App is already set up. Continue switches WorkStation to it. Your Microsoft sign-in is kept, and so is what's been collected.
              </p>
            )}
            <button className="btn-primary" disabled={!way || busy} onClick={() => way && (switching ? useProxySetUp() : follow(way, way === "direct" ? "outlook" : "azure"))}>
              Continue
            </button>{" "}
            <button type="button" className="btn-secondary" onClick={() => setStep("start")}>
              Back
            </button>
          </Step>
        )}

        {ready && setup && step === "outlook" && (
          <Step id="outlook" title="Sign in with Microsoft">
            <p>
              WorkStation reads your Outlook mail, calendar and profile as you, straight from Microsoft. Signing in only lets it read. Saving drafts and
              booking calendar blocks ask for more, only if you turn them on in <strong>Settings</strong>.
            </p>
            <OutlookSignIn outlook={setup.app.outlook} entry={entry} setEntry={setEntry} onSettled={load} onUseProxy={useLogicApp} onContinue={next} />
            {back}
          </Step>
        )}

        {ready && setup && step === "azure" && (
          <Step id="azure" title="Sign in to Azure" busy={az?.signin === "pending"}>
            <p>
              WorkStation reads your mail, calendar and Teams through a small Logic App in <strong>your own</strong> Azure subscription. It only
              runs when WorkStation calls it, so it costs very little. Sign in with the account that has the subscription.
            </p>
            <button className="btn-primary" disabled={busy || az?.signin === "pending"} onClick={() => act(async () => setSetup({ ...setup!, azure: await api.post<Azure>("/api/setup/azure/signin") }))}>
              {az?.signin === "pending" ? "Waiting for you to sign in in the browser…" : "Sign in to Azure"}
            </button>{" "}
            {back}
            {az?.signin === "pending" && (
              <Waiting extras={false} delay={SLOW} steps={["Waiting for you to sign in, in the browser tab WorkStation opened…"]} />
            )}
            <Err e={az?.signin === "error" ? `Sign-in didn't work: ${az.error}` : null} />
          </Step>
        )}

        {ready && step === "proxy" && (
          <Step id="proxy" title="Create your proxy" busy={(az?.signin === "done" && !subs) || az?.deploy === "running"}>
            {az?.account && <p className="muted">Signed in as {az.account.username ?? az.account.name}.</p>}
            {az?.signin !== "done" ? (
              <>
                <p>WorkStation was restarted since you signed in. Sign in again to carry on.</p>
                <button className="btn-primary" onClick={() => act(async () => setSetup({ ...setup!, azure: await api.post<Azure>("/api/setup/azure/signin") }))}>
                  {az?.signin === "pending" ? "Waiting for you to sign in…" : "Sign in to Azure"}
                </button>{" "}
                {back}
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
                    <select
                      className="input"
                      value={target.location}
                      disabled={!regions}
                      onChange={(e) => {
                        regionChosen.current = true;
                        setTarget({ ...target, location: e.target.value });
                      }}
                    >
                      {!regions && <option value={target.location}>Looking up your subscription's regions…</option>}
                      {regionGroups.map(([group, list]) =>
                        group ? (
                          <optgroup key={group} label={group}>
                            {list.map((r) => (
                              <option key={r.name} value={r.name}>
                                {r.label}
                              </option>
                            ))}
                          </optgroup>
                        ) : (
                          list.map((r) => (
                            <option key={r.name} value={r.name}>
                              {r.label}
                            </option>
                          ))
                        ),
                      )}
                    </select>
                  </label>
                </div>
                {regionsNote && <p className="text-xs muted">{regionsNote}</p>}
                <div className="flex flex-wrap gap-2">
                  <button className="btn-primary" disabled={busy || az?.deploy === "running" || !target.subscription || !regions} onClick={() => act(async () => { await api.post("/api/setup/deploy", target); await load(); })}>
                    {az?.deploy === "running" ? "Creating… (a minute or two)" : "Create the proxy"}
                  </button>
                  {setup?.target && az?.deploy !== "running" && (
                    <button className="btn-secondary" onClick={() => setStep("connections")}>
                      Already created: go to connections
                    </button>
                  )}
                  {az?.deploy !== "running" && back}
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

        {ready && step === "connections" && (
          <Step id="connections" title="Connect your Microsoft 365 data" busy={!conns}>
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
              <button className="btn-primary" disabled={busy || !conns} onClick={() => act(async () => { await api.post("/api/setup/finish"); await load(); next(); })}>
                {allConnected ? "Continue" : "Continue with what's connected"}
              </button>
              {back}
            </div>
            {conns && !allConnected && <p className="text-xs muted">Anything not connected is skipped when WorkStation collects; you can come back to it from Settings.</p>}
          </Step>
        )}

        {ready && step === "model" && (
          <Step id="model" title="AI model" busy={busy}>
            {way === "direct" && !setup?.target && model.data && !model.data.enabled && (
              <p className="muted">
                WorkStation can create an Azure AI model for you only as part of setting up the Logic App. Choose another provider, enter an Azure
                deployment you already have, or skip for now.
              </p>
            )}
            {model.data && <ModelSelector data={model.data} onAccountChange={model.reload} onSaved={next} onSkip={next} canCreate={way !== "direct" || !!setup?.target} />}
            {model.loading && <p>Loading model settings…</p>}
            {model.error && <><Err e={model.error} /><button className="btn-secondary" onClick={model.reload}>Try again</button></>}
          </Step>
        )}

        {ready && step === "browser" && (
          <Step id="browser" title="Your work browser" busy={!profiles || busy}>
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
            <button className="btn-primary" disabled={busy || !profiles} onClick={() => act(async () => { await api.put("/api/settings/app", { browser_profiles: picked }); next(); })}>
              {!profiles || picked.length ? "Save and continue" : "Continue without browser history"}
            </button>
            {busy && <Waiting extras={false} delay={SLOW} steps={["Saving your choice…"]} />}
          </Step>
        )}

        {ready && step === "github" && (
          <Step id="github" title="GitHub Copilot credits (optional)" busy={!gh}>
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
                  <button className="btn-primary" onClick={next}>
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
                    next();
                  }}
                />
                <button className="btn-secondary" disabled={!gh} onClick={() => (setNewToken(false), next())}>
                  {gh?.configured ? "Keep the current token" : "Skip: I don't use GitHub Copilot"}
                </button>
              </>
            )}
          </Step>
        )}

        {ready && step === "organisation" && (
          <Step id="organisation" title="Your organisation">
            <p>
              Who you work for, so WorkStation can tell colleagues from partners and clients. It's worked out from your sign-in; check it, add any other
              domains your colleagues use, and any partners you work alongside. You can change it later in <strong>Settings</strong>.
            </p>
            {direct && <p className="muted">With direct sign-in, WorkStation can't read your organisation's name from the directory, so type it here.</p>}
            <div className="rounded-lg border border-slate-200 p-4 dark:border-slate-700">
              <OrganisationFields probe saveLabel="Save and continue" onSaved={next} />
            </div>
          </Step>
        )}

        {ready && step === "you" && (
          <Step id="you" title="Make it yours">
            <p>
              A few things about you, so WorkStation fits how you work. You can change any of them later in <strong>Settings</strong>, along with
              people to keep out of WorkStation{direct ? "." : " and what to keep from Viva Engage."}
            </p>
            <div className="space-y-5 rounded-lg border border-slate-200 p-4 dark:border-slate-700">
              <AppearanceFields />
              <PersonaliseFields saveLabel="Save and continue" onSaved={next} />
            </div>
          </Step>
        )}

        {ready && step === "backup" && (
          <Step id="backup" title="Back up your work (optional)">
            {backup.data?.enabled ? (
              <>
                <p>
                  ✅ Daily backup is on, saved in <strong className="break-all">{serviceName(backup.data.path!, folders)}</strong>. Change it in{" "}
                  <strong>Settings → Backup</strong>.
                </p>
                <button className="btn-primary" onClick={next}>
                  Continue
                </button>
              </>
            ) : (
              <>
                <p>
                  WorkStation can save an encrypted copy of your work once a day in a folder that OneDrive or Google Drive already syncs, or
                  any other folder. If this PC is lost or replaced, you restore from it.
                </p>
                <BackupFacts />
                <TurnOnForm
                  id="setup-backup"
                  onStarted={next}
                  onFailed={setBackupFailed}
                  notNow={
                    <button type="button" className="btn-secondary" onClick={next}>
                      Not now
                    </button>
                  }
                />
                <p className="text-xs muted">
                  You can turn it on later in <strong>Settings → WorkStation → Backup</strong>.
                </p>
              </>
            )}
          </Step>
        )}

        {ready && step === "done" && (
          <Step id="done" title="All set">
            <p>
              WorkStation now collects every 15 minutes while it's running (it lives in the tray). The first collection reads the last two weeks, so give it a
              few minutes.
            </p>
            <fieldset className="space-y-2 rounded-lg border border-slate-200 p-3 dark:border-slate-700">
              <legend className="px-1 text-sm font-semibold">How far back should it go?</legend>
              {BACK.map((o) => (
                <label key={o.days} className="flex cursor-pointer items-start gap-2 text-sm">
                  <input type="radio" name="back" className="mt-1" checked={days === o.days} onChange={() => setDays(o.days)} />
                  <span>
                    <strong>{o.label}</strong> <span className="muted">{o.note}</span>
                  </span>
                </label>
              ))}
              <p className="text-xs muted">
                Older email{direct ? " is" : " and chats are"} fetched in the background between collections, so you can use WorkStation straight away. You can fetch more any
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
            <BackupLine failed={backupFailed} />
            <button className="btn-primary" disabled={busy} onClick={() => act(async () => { if (days > 14) await api.post("/api/history", { days }); await api.post("/api/run"); forget(); window.location.assign("/"); })}>
              Start collecting
            </button>
          </Step>
        )}

        </Pages.Provider>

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
