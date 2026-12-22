import ManagedModelPanel from "../components/ManagedModel";
import { createContext, useContext, useEffect, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { api } from "../api/client";
import type { ClientConfig, DoneCheckLevel, ModelConfig, ModelTest, OrgConfig, ProjectConfig, RunInfo, ScheduleSettings, StatusInfo, TopicKind } from "../api/types";
import CollapsibleCard, { setAllSections } from "../components/CollapsibleCard";
import HistoryBackfill from "../components/HistoryBackfill";
import LoadProblem from "../components/LoadProblem";
import { ago, dateTime } from "../lib/format";
import { lengthLabel } from "../lib/schedule";

import { AppearanceFields, PersonaliseFields, personalSummary, type Personal } from "../components/Personalise";
import { GitHubTokenForm } from "../components/GitHubToken";
import { ManagerPicker, OrganisationFields, orgSummary } from "../components/Organisation";
import { useAfterTopicChange } from "../components/Toast";
import type { TelemetryInfo } from "../components/UsageSummary";
import { KIND_HINT, KIND_LABEL, KINDS, useTopics } from "../lib/topics";
import { TEXT_SIZES, useTheme } from "../theme/ThemeContext";
import { useApi } from "../lib/useApi";

const split = (s: string) =>
  s
    .split(",")
    .map((x) => x.trim())
    .filter(Boolean);

const TABS = [
  { id: "station", title: "WorkStation", cards: ["collection", "appearance", "connection", "model", "done-check", "email-drafts", "teams-replies", "scheduling", "privacy"] },
  { id: "reads", title: "You and what WorkStation reads", cards: ["org", "hours", "personal", "engage"] },
  { id: "work", title: "Clients and topics", cards: ["clients", "topics"] },
  { id: "past", title: "History and runs", cards: ["history", "runs"] },
];
const ActiveTab = createContext("station");

/** Panels stay mounted so switching tabs preserves unsaved form fields. */
function Group({ id, description, children }: {
  id: string; title: string; description: string; cards: string[]; children: React.ReactNode;
}) {
  const active = useContext(ActiveTab);
  return (
    <section id={`settings-panel-${id}`} role="tabpanel" aria-labelledby={`settings-tab-${id}`} hidden={active !== id} className="space-y-3">
      <p className="text-sm muted">{description}</p>
      <div className="grid gap-6 lg:grid-cols-2 [&>*]:min-w-0">{children}</div>
    </section>
  );
}

function Field({ id, label, children, className = "" }: { id: string; label: string; children: React.ReactNode; className?: string }) {
  return (
    <div className={className}>
      <label className="eyebrow mb-1 block" htmlFor={id}>
        {label}
      </label>
      {children}
    </div>
  );
}

function useSave(onSaved: () => void) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  async function run(fn: () => Promise<unknown>, after?: () => void) {
    setBusy(true);
    setErr(null);
    try {
      await fn();
      after?.();
      onSaved();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return { busy, err, run };
}

function ClientEditor({ c, onSaved }: { c?: ClientConfig; onSaved: () => void }) {
  const [name, setName] = useState(c?.name ?? "");
  const [domains, setDomains] = useState((c?.domains ?? []).join(", "));
  const [keywords, setKeywords] = useState((c?.keywords ?? []).join(", "));
  const [active, setActive] = useState(c?.active ?? true);
  const { busy, err, run } = useSave(onSaved);
  const afterChange = useAfterTopicChange();
  const body = () => ({ name, domains: split(domains), keywords: split(keywords), active });
  const save = () => {
    const said = c ? `Saved ${name.trim()}.` : `Added ${name.trim()}.`;
    return run(
      () => (c ? api.put(`/api/config/clients/${c.id}`, body()) : api.post("/api/config/clients", body())),
      () => {
        if (!c) {
          setName("");
          setDomains("");
          setKeywords("");
        }
        afterChange(said, onSaved);
      },
    );
  };
  const remove = () => {
    if (c && confirm(`Delete client "${c.name}"? Its topics stay, without a client.`))
      run(() => api.del(`/api/config/clients/${c.id}`), () => afterChange(`Deleted ${c.name}.`, onSaved));
  };
  const id = c ? `c${c.id}` : "c-new";
  return (
    <div className="grid items-end gap-3 border-b border-slate-100 py-3 last:border-0 md:grid-cols-12 dark:border-slate-700/60">
      <Field id={`${id}-name`} label="Client" className="md:col-span-3">
        <input id={`${id}-name`} className="input" value={name} onChange={(e) => setName(e.target.value)} />
      </Field>
      <Field id={`${id}-dom`} label="Email domains" className="md:col-span-4">
        <input id={`${id}-dom`} className="input" value={domains} onChange={(e) => setDomains(e.target.value)} placeholder="client.com, client.com.au" />
      </Field>
      <Field id={`${id}-kw`} label="Also known as" className="md:col-span-3">
        <input id={`${id}-kw`} className="input" value={keywords} onChange={(e) => setKeywords(e.target.value)} placeholder="names used in text" />
      </Field>
      <div className="flex items-center gap-2 md:col-span-2">
        <label className="flex items-center gap-1 text-xs">
          <input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} /> Active
        </label>
        <button className="btn-primary px-3 py-1.5" onClick={save} disabled={busy || !name.trim()}>
          {c ? "Save" : "Add"}
        </button>
        {c && (
          <button className="btn-secondary px-3 py-1.5" onClick={remove} aria-label={`Delete ${c.name}`} title={`Delete ${c.name}; its conversations are matched again`}>
            ✕
          </button>
        )}
      </div>
      {err && <div className="text-sm text-red-600 md:col-span-12">{err}</div>}
    </div>
  );
}

function TopicEditor({ p, clients, onSaved }: { p?: ProjectConfig; clients: ClientConfig[]; onSaved: () => void }) {
  const [name, setName] = useState(p?.name ?? "");
  const [kind, setKind] = useState<TopicKind>(p?.kind ?? "engagement");
  const [clientId, setClientId] = useState(p?.client_id ? String(p.client_id) : "");
  const [keywords, setKeywords] = useState((p?.keywords ?? []).join(", "));
  const [domains, setDomains] = useState((p?.domains ?? []).join(", "));
  const [description, setDescription] = useState(p?.description ?? "");
  const [active, setActive] = useState(p?.active ?? true);
  const { busy, err, run } = useSave(onSaved);
  const afterChange = useAfterTopicChange();
  const body = () => ({
    name,
    kind,
    client_id: clientId ? Number(clientId) : null,
    keywords: split(keywords),
    domains: split(domains),
    description,
    active,
  });
  const save = () => {
    const said = p ? `Saved ${name.trim()}.` : `Added ${name.trim()}.`;
    return run(
      () => (p ? api.put(`/api/config/projects/${p.id}`, body()) : api.post("/api/config/projects", body())),
      () => {
        if (!p) {
          setName("");
          setKeywords("");
          setDomains("");
          setDescription("");
        }
        afterChange(said, onSaved);
      },
    );
  };
  const remove = () => {
    if (p && confirm(`Delete topic "${p.name}"? Conversations will be re-matched.`))
      run(() => api.del(`/api/config/projects/${p.id}`), () => afterChange(`Deleted ${p.name}.`, onSaved));
  };
  const id = p ? `t${p.id}` : "t-new";
  return (
    <div className="grid items-end gap-3 border-b border-slate-100 py-3 last:border-0 md:grid-cols-12 dark:border-slate-700/60">
      <Field id={`${id}-name`} label="Topic" className="md:col-span-3">
        <input id={`${id}-name`} className="input" value={name} onChange={(e) => setName(e.target.value)} />
      </Field>
      <Field id={`${id}-kind`} label="Kind" className="md:col-span-2">
        <select id={`${id}-kind`} className="input" value={kind} onChange={(e) => setKind(e.target.value as TopicKind)} title={KIND_HINT[kind]}>
          {KINDS.map((k) => (
            <option key={k} value={k}>
              {KIND_LABEL[k]}
            </option>
          ))}
        </select>
      </Field>
      <Field id={`${id}-client`} label="Client" className="md:col-span-2">
        <select id={`${id}-client`} className="input" value={clientId} onChange={(e) => setClientId(e.target.value)} disabled={kind === "theme"}>
          <option value="">{kind === "theme" ? "Any (theme)" : "None"}</option>
          {clients.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </select>
      </Field>
      <Field id={`${id}-kw`} label="Keywords" className="md:col-span-3">
        <input id={`${id}-kw`} className="input" value={keywords} onChange={(e) => setKeywords(e.target.value)} placeholder="programme name, product" />
      </Field>
      <div className="flex items-center gap-2 md:col-span-2">
        <label className="flex items-center gap-1 text-xs">
          <input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} /> Active
        </label>
        <button className="btn-primary px-3 py-1.5" onClick={save} disabled={busy || !name.trim()}>
          {p ? "Save" : "Add"}
        </button>
        {p && (
          <button className="btn-secondary px-3 py-1.5" onClick={remove} aria-label={`Delete ${p.name}`} title={`Delete ${p.name}; its conversations are matched again`}>
            ✕
          </button>
        )}
      </div>
      <Field id={`${id}-desc`} label="Description" className="md:col-span-7">
        <input id={`${id}-desc`} className="input" value={description} onChange={(e) => setDescription(e.target.value)} placeholder="One line: what this is" />
      </Field>
      <Field id={`${id}-dom`} label="Own email domains (optional)" className="md:col-span-3">
        <input
          id={`${id}-dom`}
          className="input"
          value={domains}
          onChange={(e) => setDomains(e.target.value)}
          placeholder="usually set on the client"
          title="Only if this topic has its own domains separate from its client's"
        />
      </Field>
      {err && <div className="text-sm text-red-600 md:col-span-12">{err}</div>}
    </div>
  );
}

/**
 * Which clients or topics are active, changed several at a time and saved once (#9): one call, then conversations
 * are matched again once.
 */
function ActiveChooser({
  items,
  what,
  endpoint,
  hint,
  onSaved,
}: {
  items: { id: number; name: string; active: boolean }[];
  what: string;
  endpoint: string;
  hint?: (id: number) => string | undefined;
  onSaved: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [on, setOn] = useState<Record<number, boolean>>({});
  const [q, setQ] = useState("");
  const { busy, err, run } = useSave(onSaved);
  const afterChange = useAfterTopicChange();
  const changed = items.filter((i) => i.id in on && on[i.id] !== i.active);
  const shown = items.filter((i) => `${i.name} ${hint?.(i.id) ?? ""}`.toLowerCase().includes(q.trim().toLowerCase()));
  const start = () => {
    setOn(Object.fromEntries(items.map((i) => [i.id, i.active])));
    setQ("");
    setOpen(true);
  };
  const save = () => {
    const active = changed.filter((i) => on[i.id]).map((i) => i.id);
    const inactive = changed.filter((i) => !on[i.id]).map((i) => i.id);
    const said = [active.length && `${active.length} made active`, inactive.length && `${inactive.length} made inactive`]
      .filter(Boolean)
      .join(", ");
    return run(() => api.post(endpoint, { active, inactive }), () => {
      setOpen(false);
      afterChange(`Saved: ${said}.`, onSaved);
    });
  };
  if (!open)
    return (
      <button type="button" className="btn-secondary px-3 py-1.5 text-sm" onClick={start} disabled={!items.length}>
        Choose active {what}…
      </button>
    );
  return (
    <div className="mt-2 rounded-lg border border-slate-200 p-3 dark:border-slate-700">
      <div className="flex flex-wrap items-center gap-2">
        <input className="input max-w-xs" value={q} onChange={(e) => setQ(e.target.value)} placeholder={`Find ${what}`} aria-label={`Find ${what}`} />
        <button type="button" className="btn-secondary px-2 py-1 text-xs" onClick={() => setOn((o) => ({ ...o, ...Object.fromEntries(shown.map((i) => [i.id, true])) }))}>
          All active
        </button>
        <button type="button" className="btn-secondary px-2 py-1 text-xs" onClick={() => setOn((o) => ({ ...o, ...Object.fromEntries(shown.map((i) => [i.id, false])) }))}>
          None active
        </button>
      </div>
      <div className="mt-3 grid max-h-80 gap-x-4 gap-y-1 overflow-auto sm:grid-cols-2 lg:grid-cols-3">
        {shown.map((i) => (
          <label key={i.id} className={`flex items-center gap-2 text-sm ${on[i.id] ? "" : "text-slate-400 dark:text-slate-500"}`}>
            <input type="checkbox" checked={!!on[i.id]} onChange={(e) => setOn((o) => ({ ...o, [i.id]: e.target.checked }))} />
            <span className="truncate">{i.name}</span>
            {hint?.(i.id) && <span className="truncate text-xs muted">{hint(i.id)}</span>}
          </label>
        ))}
        {!shown.length && <p className="text-sm muted">No {what} match.</p>}
      </div>
      <div className="mt-3 flex items-center gap-2">
        <button type="button" className="btn-primary px-3 py-1.5" onClick={save} disabled={busy || !changed.length}>
          {changed.length ? `Save ${changed.length} change${changed.length === 1 ? "" : "s"}` : "Save"}
        </button>
        <button type="button" className="btn-secondary px-3 py-1.5" onClick={() => setOpen(false)} disabled={busy}>
          Cancel
        </button>
        {err && <span className="text-sm text-red-600">{err}</span>}
      </div>
    </div>
  );
}

/** Inactive rows are hidden until asked for (#10), then shown greyed out. */
function ShowInactive({ count, shown, onChange, what }: { count: number; shown: boolean; onChange: (v: boolean) => void; what: string }) {
  if (!count) return null;
  return (
    <label className="flex items-center gap-1.5 text-sm muted">
      <input type="checkbox" checked={shown} onChange={(e) => onChange(e.target.checked)} />
      Show {count} inactive {what}
    </label>
  );
}

/** Buttons in a row where one is chosen. */
function PersonalContacts() {
  const { data, error, reload } = useApi<{ addresses: string[] }>("/api/personal");
  const [address, setAddress] = useState("");
  const [err, setErr] = useState<string | null>(null);
  async function add() {
    setErr(null);
    try {
      await api.post("/api/personal", { address });
      setAddress("");
      reload();
    } catch (e) {
      setErr((e as Error).message);
    }
  }
  const n = data?.addresses.length ?? 0;
  return (
    <CollapsibleCard id="personal" title="Personal contacts" summary={data ? (n ? `${n} ${n === 1 ? "person" : "people"}` : "None") : undefined}>
      <p className="text-sm leading-relaxed muted">
        People from my personal life who reach me at work, such as family on their own work accounts. Conversations that are
        only with them are never collected, and are deleted if they already were. Use <strong>Personal</strong> on a
        conversation to add everyone in it.
      </p>
      <LoadProblem className="mt-3" error={error} reload={reload} />
      <div className="mt-3 flex flex-wrap gap-2">
        {data?.addresses.length ? (
          data.addresses.map((a) => (
            <span key={a} className="inline-flex items-center gap-1 rounded-full bg-slate-100 py-1 pl-3 pr-1 text-sm dark:bg-slate-700">
              {a}
              <button
                className="rounded-full px-1.5 text-slate-500 hover:bg-slate-200 hover:text-slate-800 dark:hover:bg-slate-600 dark:hover:text-white"
                aria-label={`Stop treating ${a} as personal`}
                title="Stop treating as personal (new messages are collected again; deleted ones don't come back)"
                onClick={async () => {
                  await api.del(`/api/personal/${encodeURIComponent(a)}`);
                  reload();
                }}
              >
                ✕
              </button>
            </span>
          ))
        ) : (
          data && <span className="text-sm muted">None yet.</span>
        )}
      </div>
      <form
        className="mt-3 flex max-w-lg gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (address.includes("@")) add();
        }}
      >
        <label htmlFor="personal-add" className="sr-only">
          Email address
        </label>
        <input id="personal-add" className="input" placeholder="name@example.com" value={address} onChange={(e) => setAddress(e.target.value)} />
        <button className="btn-secondary" disabled={!address.includes("@")}>
          Add
        </button>
      </form>
      {err && <div className="mt-2 text-sm text-red-600">{err}</div>}
    </CollapsibleCard>
  );
}

function EngageInterests() {
  const { data, error, reload } = useApi<{ interests: string[] }>("/api/engage/interests");
  const [word, setWord] = useState("");
  const [err, setErr] = useState<string | null>(null);
  async function save(list: string[]) {
    setErr(null);
    try {
      await api.put("/api/engage/interests", { interests: list });
      reload();
    } catch (e) {
      setErr((e as Error).message);
    }
  }
  const list = data?.interests ?? [];
  return (
    <CollapsibleCard id="engage" title="Viva Engage" summary={data ? `${list.length} interest${list.length === 1 ? "" : "s"}` : undefined}>
      <p className="text-sm leading-relaxed muted">
        Engage conversations are kept when I'm in them (I posted, replied or was mentioned), when they mention one of my clients,
        topics or themes, when they mention one of these interests, or when one of the people I work with most started them.
        Everything else on Engage is left alone. Changing interests reads the feeds again from the start on the next run.
      </p>
      <LoadProblem className="mt-3" error={error} reload={reload} />
      <div className="mt-3 flex flex-wrap gap-2">
        {list.length ? (
          list.map((w) => (
            <span key={w} className="inline-flex items-center gap-1 rounded-full bg-teal-50 py-1 pl-3 pr-1 text-sm text-teal-900 dark:bg-teal-900/40 dark:text-teal-100">
              {w}
              <button
                className="rounded-full px-1.5 text-teal-700 hover:bg-teal-100 dark:text-teal-200 dark:hover:bg-teal-800"
                aria-label={`Stop following ${w}`}
                onClick={() => save(list.filter((x) => x !== w))}
              >
                ✕
              </button>
            </span>
          ))
        ) : (
          data && <span className="text-sm muted">None: only conversations I'm in, about my work, or started by people I work with.</span>
        )}
      </div>
      <form
        className="mt-3 flex max-w-lg gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          // Saving replaces the whole list, so not before it has loaded.
          if (data && word.trim()) {
            save([...list, word.trim()]);
            setWord("");
          }
        }}
      >
        <label htmlFor="engage-add" className="sr-only">
          Interest
        </label>
        <input id="engage-add" className="input" placeholder="A word or phrase, e.g. Copilot Studio" value={word} onChange={(e) => setWord(e.target.value)} />
        <button className="btn-secondary" disabled={!data || !word.trim()}>
          Add
        </button>
      </form>
      {err && <div className="mt-2 text-sm text-red-600">{err}</div>}
    </CollapsibleCard>
  );
}

type AppConfig = {
  proxy_set: boolean;
  proxy_host: string | null;
  github_token_set: boolean;
  github_token_hint: string | null;
  browser_profiles: string[];
  work_hours: { start: number; end: number; days: number[] };
  sources: Record<"proxy_url" | "github_token" | "browser_profiles", "env" | "saved">;
  encrypted: boolean;
};

/** My organisation: who counts as a colleague, a partner or someone outside. */
function Organisation() {
  const { data, reload } = useApi<OrgConfig>("/api/settings/org");
  return (
    <CollapsibleCard id="org" title="Your organisation" summary={orgSummary(data)}>
      <p className="text-sm leading-relaxed muted">
        Who you work for. People at your organisation's domains are colleagues; partners are kept apart from your clients and from everyone else
        outside. WorkStation's AI is told where you work, and People, Today, Name crimes and Work patterns use the same domains.
      </p>
      <div className="mt-3">
        <OrganisationFields onSaved={reload} />
      </div>
      <div className="mt-5 border-t border-slate-100 pt-4 dark:border-slate-700/60">
        <ManagerPicker />
      </div>
    </CollapsibleCard>
  );
}

/** My working week, the day weeks start on, and the English the AI writes in. */
function WorkingHours() {
  const { data } = useApi<Personal>("/api/settings/app");
  const [, refresh] = useState(0);
  return (
    <CollapsibleCard id="hours" title="Your week and language" summary={personalSummary(data)}>
      <p className="text-sm leading-relaxed muted">
        My usual working week, in this computer's time zone: Work patterns uses it for focus time and for what counts as after
        hours. The day weeks start on is for lists and charts, and the English is what WorkStation's AI writes in.
      </p>
      <div className="mt-3">
        <PersonaliseFields onSaved={() => refresh((n) => n + 1)} />
      </div>
    </CollapsibleCard>
  );
}

/** The proxy URL, GitHub token and Edge profiles: set by the first-run setup, changeable here. */
function ConnectionSettings({ onSaved }: { onSaved: () => void }) {
  const { data, reload } = useApi<AppConfig>("/api/settings/app");
  const { data: edge } = useApi<{ profiles: { dir: string; name: string; user: string | null }[] }>("/api/setup/edge-profiles");
  const [proxy, setProxy] = useState("");
  const [picked, setPicked] = useState<string[] | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const profiles = picked ?? data?.browser_profiles ?? [];

  async function save(body: Record<string, unknown>, done: string) {
    setErr(null);
    setMsg(null);
    try {
      await api.put("/api/settings/app", body);
      setMsg(done);
      setProxy("");
      setPicked(null);
      await reload();
      onSaved();
    } catch (e) {
      setErr((e as Error).message);
    }
  }
  const from = (k: keyof AppConfig["sources"]) => data && <span className="muted"> ({data.sources[k] === "saved" ? "set here" : "from .env"})</span>;

  return (
    <CollapsibleCard
      id="connection"
      title="Connection and accounts"
      summary={data && `${data.proxy_set ? `Proxy ${data.proxy_host ?? "set"}` : "Proxy not set"} · ${data.browser_profiles.length} Edge profile${data.browser_profiles.length === 1 ? "" : "s"}`}
      action={
        <a href="/setup?again=1" className="btn-secondary">
          Run setup again
        </a>
      }
    >
      <div className="max-w-3xl space-y-5 text-sm">
        <div>
          <div className="eyebrow mb-1">Logic App proxy</div>
          {data && (
            <p>
              {data.proxy_set ? <>✅ {data.proxy_host}</> : "❌ Not set: run setup"}
              {from("proxy_url")}. {data.encrypted ? "Stored encrypted for your Windows account." : "Stored in WorkStation's database."}
            </p>
          )}
          <form className="mt-2 flex gap-2" onSubmit={(e) => (e.preventDefault(), save({ proxy_url: proxy }, "Proxy URL saved."))}>
            <input className="input" type="password" autoComplete="off" placeholder="Paste a new trigger URL (https://….logic.azure.com/…)" value={proxy} onChange={(e) => setProxy(e.target.value)} />
            <button className="btn-secondary" disabled={!proxy.trim()}>
              Save
            </button>
          </form>
        </div>
        <div>
          <div className="eyebrow mb-1">GitHub Copilot credits (optional)</div>
          <p>
            {data && (
              <>
                {data.github_token_set ? <>✅ Token set{data.github_token_hint ? `, ends ${data.github_token_hint.slice(1)}` : ""}</> : "Not set: only needed if you use GitHub Copilot"}
                {from("github_token")}.{" "}
              </>
            )}
            A fine-grained token with only the account permission <strong>Plan: read-only</strong>; WorkStation checks it with GitHub before saving it.
          </p>
          <div className="mt-2">
            <GitHubTokenForm
              replacing={data?.github_token_set}
              saveLabel={data?.github_token_set ? "Test and replace" : "Test and save"}
              onSaved={async (u) => {
                setErr(null);
                setMsg(`GitHub token saved${u.login ? `: connected as ${u.login}` : ""}.`);
                await reload();
                onSaved();
              }}
            />
          </div>
          {data?.github_token_set && (
            <button type="button" className="btn-secondary mt-2" onClick={() => save({ github_token: "" }, "GitHub token removed.")}>
              Remove the token
            </button>
          )}
        </div>
        <div>
          <div className="eyebrow mb-1">Work browser history</div>
          <p className="muted">Only tick work Edge profiles; nothing is read from the others.{from("browser_profiles")}</p>
          <div className="mt-2 space-y-1">
            {/* Saving replaces the ones ticked before, so not until those have loaded. */}
            {data && edge?.profiles.map((p) => (
              <label key={p.dir} className="flex items-center gap-2">
                <input type="checkbox" checked={profiles.includes(p.dir)} onChange={(e) => setPicked(e.target.checked ? [...profiles, p.dir] : profiles.filter((x) => x !== p.dir))} />
                {p.name} {p.user && <span className="muted">({p.user})</span>}
              </label>
            ))}
            {edge && !edge.profiles.length && <span className="muted">No Edge profiles found here.</span>}
          </div>
          {picked && (
            <button className="btn-secondary mt-2" onClick={() => save({ browser_profiles: picked }, "Edge profiles saved.")}>
              Save profiles
            </button>
          )}
        </div>
        {msg && <div className="text-teal-700 dark:text-teal-300">{msg}</div>}
        {err && <div className="text-red-600">{err}</div>}
      </div>
    </CollapsibleCard>
  );
}

function ModelSettings({ onSaved }: { onSaved: () => void }) {
  const { data, reload } = useApi<ModelConfig>("/api/settings/model");
  const blank = { base_url: "", model: "", reasoning_effort: "", api_key: "" };
  const [form, setForm] = useState(blank);
  const [busy, setBusy] = useState<"test" | "save" | "reset" | null>(null);
  const [result, setResult] = useState<ModelTest | null>(null);
  const [failedSave, setFailedSave] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    if (data) setForm({ base_url: data.base_url, model: data.model, reasoning_effort: data.reasoning_effort, api_key: "" });
  }, [data]);

  const set = (k: keyof typeof blank) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => {
    setForm({ ...form, [k]: e.target.value });
    setResult(null);
    setFailedSave(false);
  };
  const changed =
    !!data &&
    (form.base_url !== data.base_url || form.model !== data.model || form.reasoning_effort !== data.reasoning_effort || !!form.api_key);
  const anySaved = !!data && Object.values(data.sources).some((s) => s === "saved");

  async function act(kind: "test" | "save" | "reset", force = false) {
    setBusy(kind);
    setErr(null);
    try {
      if (kind === "reset") {
        await api.del("/api/settings/model");
        setResult(null);
      } else {
        // Saving tries the values first, so a typo doesn't quietly stop the analysis.
        const test = force ? null : await api.post<ModelTest>("/api/settings/model/test", form);
        if (test) setResult(test);
        if (kind === "save" && (force || test?.ok)) {
          await api.put("/api/settings/model", form);
          setFailedSave(false);
        } else if (kind === "save") {
          setFailedSave(true);
          return;
        } else {
          return;
        }
      }
      await reload();
      onSaved();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  const source = (k: keyof ModelConfig["sources"]) =>
    data && <span className="ml-1 normal-case tracking-normal muted">({data.sources[k] === "saved" ? "changed here" : "from .env"})</span>;
  let host = "";
  try {
    host = data?.base_url ? new URL(data.base_url).host : "";
  } catch {
    /* shown as typed */
  }

  return (
    <CollapsibleCard
      id="model"
      title="AI model"
      summary={data && (data.enabled ? `${data.model}${host ? ` on ${host}` : ""}` : "Not configured: heuristics only")}
    >
      <p className="text-sm leading-relaxed muted">
        The Azure AI Foundry or Azure OpenAI model that reads conversations, answers Ask, learns your Profile and preps meetings. WorkStation
        starts with the values in <code>.env</code>; anything changed here replaces them straight away (the collector picks it up
        within a minute).
      </p>
      <ManagedModelPanel onChanged={() => { reload(); onSaved(); }} />
      <form
        className="mt-3 grid max-w-3xl gap-3 md:grid-cols-2"
        onSubmit={(e) => {
          e.preventDefault();
          act("save");
        }}
      >
        <Field id="model-url" label="Endpoint" className="md:col-span-2">
          <input
            id="model-url"
            className="input"
            placeholder="https://<resource>.services.ai.azure.com/openai/v1"
            value={form.base_url}
            onChange={set("base_url")}
            autoComplete="off"
            spellCheck={false}
          />
          <div className="mt-1 text-xs muted">The v1 (Responses API) endpoint. {source("base_url")}</div>
        </Field>
        <Field id="model-name" label="Model (deployment name)">
          <input id="model-name" className="input" placeholder="gpt-6.1-sol" value={form.model} onChange={set("model")} autoComplete="off" spellCheck={false} />
          <div className="mt-1 text-xs muted">{source("model")}</div>
        </Field>
        <Field id="model-effort" label="Reasoning effort">
          <select id="model-effort" className="input" value={form.reasoning_effort} onChange={set("reasoning_effort")}>
            {(data?.efforts ?? [""]).map((x) => (
              <option key={x} value={x}>
                {x ? x[0].toUpperCase() + x.slice(1) : "Model's default"}
              </option>
            ))}
          </select>
          <div className="mt-1 text-xs muted">Higher is slower and costs more. Low suits most analysis. {source("reasoning_effort")}</div>
        </Field>
        <Field id="model-key" label="API key" className="md:col-span-2">
          <input
            id="model-key"
            type="password"
            className="input"
            placeholder={data?.api_key_set ? `Set${data.api_key_hint ? ` (ends ${data.api_key_hint.slice(1)})` : ""}. Leave blank to keep it.` : "Paste the key"}
            value={form.api_key}
            onChange={set("api_key")}
            autoComplete="new-password"
          />
          <div className="mt-1 text-xs muted">
            {data &&
              (data.key_encrypted
                ? "Saved encrypted, so only your Windows account on this machine can read it. "
                : "Saved in WorkStation's database, as it is in .env. ")}
            It's never shown again. {source("api_key")}
          </div>
        </Field>
        <div className="flex flex-wrap items-center gap-2 md:col-span-2">
          <button className="btn-primary" disabled={!changed || !!busy}>
            {busy === "save" ? "Checking…" : "Save"}
          </button>
          <button type="button" className="btn-secondary" disabled={!!busy} onClick={() => act("test")} title="Send the model one short question with these values, without saving them">
            {busy === "test" ? "Testing…" : "Test"}
          </button>
          {anySaved && (
            <button type="button" className="btn-secondary" disabled={!!busy} onClick={() => act("reset")} title="Forget what was changed here and go back to the values in .env">
              {busy === "reset" ? "Resetting…" : "Use .env's values"}
            </button>
          )}
        </div>
      </form>
      {result && (
        <div className={`mt-3 text-sm ${result.ok ? "text-teal-700 dark:text-teal-300" : "text-red-600"}`} role="status">
          {result.ok ? "✅ " : "❌ "}
          {result.message}
          {failedSave && (
            <>
              {" "}
              Not saved.{" "}
              <button type="button" className="text-brand-700 underline dark:text-brand-300" onClick={() => act("save", true)} title="Save these values even though the test failed">
                Save anyway
              </button>
            </>
          )}
        </div>
      )}
      {err && <div className="mt-2 text-sm text-red-600">{err}</div>}
    </CollapsibleCard>
  );
}

/** How keen the done-check is to say something's finished (#188). */
const DONE_CHECKS: [DoneCheckLevel, string, string][] = [
  ["cautious", "Cautious", "Only what the evidence shows clearly. Fewer suggestions, and very few you'll say no to."],
  ["balanced", "Balanced", "What the evidence shows clearly or fairly clearly. How WorkStation has always worked."],
  ["keen", "Keen", "Anything the evidence makes likely, looked at an hour after it's said rather than three. More to review, and some you'll say no to. Done all takes the fairly clear ones too."],
];

function DoneCheck() {
  const { data, reload } = useApi<{ done_check: DoneCheckLevel }>("/api/settings/app");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const level = data?.done_check ?? "balanced";
  async function choose(v: DoneCheckLevel) {
    setBusy(true);
    setErr(null);
    try {
      await api.put("/api/settings/app", { done_check: v });
      await reload();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <CollapsibleCard id="done-check" title="Spotting finished items" summary={data ? DONE_CHECKS.find(([v]) => v === level)?.[1] : undefined}>
      <p className="text-sm leading-relaxed muted">
        With an AI model, WorkStation reads what happened after each item in Asked of me, I said I'd and Waiting on others, and suggests the ones
        that look done, no longer needed or on hold. How keen should it be? Nothing comes off a list until you say so, whichever you choose.
      </p>
      <div role="radiogroup" aria-label="How keen" className="mt-3 space-y-2">
        {DONE_CHECKS.map(([v, label, hint]) => (
          <label key={v} className="flex cursor-pointer items-start gap-2 text-sm">
            <input type="radio" name="done-check" className="mt-1" checked={level === v} disabled={busy || !data} onChange={() => choose(v)} />
            <span>
              <span className="font-medium">{label}</span>
              <span className="block text-xs muted">{hint}</span>
            </span>
          </label>
        ))}
      </div>
      {err && <p className="mt-2 text-sm text-red-600">{err}</p>}
    </CollapsibleCard>
  );
}

/** Email drafts (#194): whether drafts WorkStation writes are saved in Outlook. Off by default. */
function EmailDrafts() {
  const { data, reload } = useApi<{ email_drafts: boolean }>("/api/settings/app");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function set(on: boolean) {
    setBusy(true);
    setErr(null);
    try {
      await api.put("/api/settings/app", { email_drafts: on });
      await reload();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <CollapsibleCard id="email-drafts" title="Email drafts" summary={data ? (data.email_drafts ? "Saved to Outlook Drafts" : "Copy only") : undefined}>
      <p className="text-sm leading-relaxed muted">
        Open a conversation and choose Draft a reply (or Write an email): say what you want, and your AI model writes it for you to check and edit. You can
        always copy it into Outlook yourself.
      </p>
      <label className="mt-3 flex items-start gap-2 text-sm">
        <input type="checkbox" className="mt-1" checked={!!data?.email_drafts} disabled={busy || !data} onChange={(e) => set(e.target.checked)} />
        <span>
          <span className="font-medium">Save drafts to my Outlook Drafts</span>
          <span className="block text-xs muted">
            Lets WorkStation put a draft in your Outlook Drafts folder, and only when you click Save. A reply goes into its conversation, ready to check and
            send from Outlook. WorkStation never sends an email.
          </span>
        </span>
      </label>
      {err && <p className="mt-2 text-sm text-red-600">{err}</p>}
    </CollapsibleCard>
  );
}

/** Teams replies: whether a reply WorkStation drafted can be posted in its chat, on your click. Off by default. */
function TeamsReplies() {
  const { data, reload } = useApi<{ teams_post: boolean }>("/api/settings/app");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function set(on: boolean) {
    setBusy(true);
    setErr(null);
    try {
      await api.put("/api/settings/app", { teams_post: on });
      await reload();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <CollapsibleCard id="teams-replies" title="Teams replies" summary={data ? (data.teams_post ? "Post from WorkStation" : "Copy only") : undefined}>
      <p className="text-sm leading-relaxed muted">
        ↩ Reply on a Teams chat (in Asked of me, Conversations or the chat itself) has your AI model write your next message for you to check and edit.
        You can always copy it into Teams yourself.
      </p>
      <label className="mt-3 flex items-start gap-2 text-sm">
        <input type="checkbox" className="mt-1" checked={!!data?.teams_post} disabled={busy || !data} onChange={(e) => set(e.target.checked)} />
        <span>
          <span className="font-medium">Let me post replies from WorkStation</span>
          <span className="block text-xs muted">
            Post sends exactly what's in the box, as you, to the chat it answers, and only when you click it. You can take it back for 10 minutes, and every
            post is listed in Done for you. Nothing is ever posted by itself.
          </span>
        </span>
      </label>
      {err && <p className="mt-2 text-sm text-red-600">{err}</p>}
    </CollapsibleCard>
  );
}

type ScheduleField =
  | "suggested_dates"
  | "time_estimates"
  | "reminder_notifications"
  | "reminder_time"
  | "calendar_blocks"
  | "other_availability"
  | "block_title_detail"
  | "block_details"
  | "block_minutes"
  | "block_horizon_days";

/** One switch in the Scheduling card: a label, and a line on what it does. */
function ScheduleSwitch({ on, disabled, label, hint, onChange }: { on: boolean; disabled: boolean; label: string; hint: React.ReactNode; onChange: (on: boolean) => void }) {
  return (
    <label className="flex items-start gap-2 text-sm">
      <input type="checkbox" className="mt-1" checked={on} disabled={disabled} onChange={(e) => onChange(e.target.checked)} />
      <span>
        <span className="font-medium">{label}</span>
        <span className="block text-xs muted">{hint}</span>
      </span>
    </label>
  );
}

/** Scheduling (#11): suggested dates, time estimates, reminders, and booking blocks on my calendar (off by default). */
function Scheduling() {
  const { data, reload } = useApi<{ schedule: ScheduleSettings }>("/api/settings/app");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const sc = data?.schedule;
  async function set(field: ScheduleField, value: boolean | string | number) {
    setBusy(true);
    setErr(null);
    try {
      await api.put("/api/settings/app", { [`schedule_${field}`]: value });
      await reload();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const off = busy || !sc;
  const group = "space-y-2.5 border-t border-slate-100 pt-3 dark:border-slate-700/60";
  return (
    <CollapsibleCard id="scheduling" title="Scheduling" summary={sc ? (sc.calendar_blocks ? "Books blocks on your calendar" : "Reminders only") : undefined}>
      <p className="text-sm leading-relaxed muted">
        Schedule… on a conversation sets a private reminder, or with Calendar blocks on, books time on your calendar to do it.
      </p>
      <div className="mt-3 space-y-4">
        <div className={group}>
          <div className="eyebrow">Suggestions</div>
          <ScheduleSwitch
            on={!!sc?.suggested_dates}
            disabled={off}
            onChange={(v) => set("suggested_dates", v)}
            label="Suggested dates"
            hint="Offer a date the conversation points to, such as “after the holidays”, with the words it came from."
          />
          <ScheduleSwitch
            on={!!sc?.time_estimates}
            disabled={off}
            onChange={(v) => set("time_estimates", v)}
            label="Time estimates"
            hint="Show a rough time (~15m, ~1h) on asks and commitments, and mark focus work."
          />
        </div>
        <div className={group}>
          <div className="eyebrow">Reminders</div>
          <ScheduleSwitch
            on={!!sc?.reminder_notifications}
            disabled={off}
            onChange={(v) => set("reminder_notifications", v)}
            label="Windows notifications"
            hint="Show a notification when a reminder is due, even with the window closed."
          />
          <label className="flex items-center gap-3 pl-6 text-sm">
            <span className="w-40 shrink-0">Default reminder time</span>
            <input
              type="time"
              className="input w-auto py-1"
              defaultValue={sc?.reminder_time}
              key={sc?.reminder_time ?? "loading"}
              disabled={off}
              // Saved when you leave the box, so typing the hour doesn't save a half-typed time.
              onBlur={(e) => /^\d{2}:\d{2}$/.test(e.target.value) && e.target.value !== sc?.reminder_time && set("reminder_time", e.target.value)}
            />
          </label>
        </div>
        <div className={group}>
          <div className="eyebrow">Calendar blocks</div>
          <ScheduleSwitch
            on={!!sc?.calendar_blocks}
            disabled={off}
            onChange={(v) => set("calendar_blocks", v)}
            label="Book blocks on my Outlook calendar"
            hint="Adds a Busy event to your Outlook calendar, only when you click Book on my calendar. No one is invited and nothing is sent. WorkStation never moves, changes or deletes your other events; you can delete a block from Scheduled on Today, or in Outlook. Every booking is listed in Done for you."
          />
          <ScheduleSwitch
            on={!!sc?.other_availability}
            disabled={off}
            onChange={(v) => set("other_availability", v)}
            label="Check colleagues' availability"
            hint="Shows whether people in your organisation are free, from their free/busy only. Checked when you open Block time; nothing is saved. External people aren't checked."
          />
          <ScheduleSwitch
            on={!!sc?.block_title_detail}
            disabled={off}
            onChange={(v) => set("block_title_detail", v)}
            label="Put the item in the title"
            hint="Off: blocks are called “Focus time”. On: “Focus: Go through the migration plan with Tom”. People who can see your calendar's details may see the title."
          />
          <ScheduleSwitch
            on={!!sc?.block_details}
            disabled={off}
            onChange={(v) => set("block_details", v)}
            label="Add the context to the body"
            hint="The event's body has the item, links to the conversation and a Copilot prompt. Off: the body is empty."
          />
          <label className="flex items-center gap-3 pl-6 text-sm">
            <span className="w-40 shrink-0">Default length</span>
            <select className="input w-auto py-1" value={sc?.block_minutes ?? ""} disabled={off} onChange={(e) => set("block_minutes", Number(e.target.value))}>
              {(sc?.block_minutes_options ?? []).map((m) => (
                <option key={m} value={m}>
                  {lengthLabel(m)}
                </option>
              ))}
            </select>
          </label>
          <label className="flex flex-wrap items-center gap-3 pl-6 text-sm">
            <span className="w-40 shrink-0">Look ahead</span>
            <select className="input w-auto py-1" value={sc?.block_horizon_days ?? ""} disabled={off} onChange={(e) => set("block_horizon_days", Number(e.target.value))}>
              {(sc?.horizon_options ?? []).map((d) => (
                <option key={d} value={d}>
                  {d} days
                </option>
              ))}
            </select>
            {sc && <span className="text-xs muted">Up to {sc.calendar_days} days: as far ahead as WorkStation reads your calendar.</span>}
          </label>
        </div>
      </div>
      {err && <p className="mt-2 text-sm text-red-600">{err}</p>}
    </CollapsibleCard>
  );
}

/** Privacy: the daily usage summary (#155). On unless it's turned off here (or by the installer). */
function Privacy() {
  const { data, reload } = useApi<TelemetryInfo>("/api/telemetry");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function set(on: boolean) {
    setBusy(true);
    setErr(null);
    try {
      await api.put("/api/telemetry", { enabled: on });
      await reload();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <CollapsibleCard id="privacy" title="Privacy" summary={data ? (data.enabled ? "Usage summary on" : "Usage summary off") : undefined}>
      <p className="text-sm leading-relaxed muted">
        Everything WorkStation collects stays on this PC. Once a day it sends its author a usage summary: counts, never names or content.
        A random installation ID links reports from this installation across days, so installations can be counted. The ID stays the same through updates.
      </p>
      <label className="mt-3 flex items-start gap-2 text-sm">
        <input type="checkbox" className="mt-1" checked={!!data?.enabled} disabled={busy || !data} onChange={(e) => set(e.target.checked)} />
        <span>
          <span className="font-medium">Send the daily usage summary</span>
          <span className="block text-xs muted">
            {data?.source === "installer" && !data.enabled
              ? "Turned off when WorkStation was installed. "
              : "Turning it off stops the counting, deletes what's been counted and sends nothing more. "}
            The installation ID stays on this PC and is reused if reporting is turned back on.{" "}
            <Link to="/about#usage" className="text-brand-700 underline dark:text-brand-300">
              About
            </Link>{" "}
            shows exactly what was sent, and what would be sent next.
          </span>
        </span>
      </label>
      {data?.identity_error && <p role="alert" className="mt-2 text-sm text-red-600 dark:text-red-400">{data.identity_error}</p>}
      {err && <p className="mt-2 text-sm text-red-600">{err}</p>}
    </CollapsibleCard>
  );
}

function Appearance() {
  const { theme, textSize } = useTheme();
  const size = TEXT_SIZES.find((s) => s.value === textSize)?.label ?? textSize;
  return (
    <CollapsibleCard id="appearance" title="Appearance" summary={`${theme === "dark" ? "Dark" : "Light"} · ${size} text`}>
      <AppearanceFields />
    </CollapsibleCard>
  );
}

type CollectionConfig = { collect_interval_minutes: number; collect_interval_options: number[] };
const intervalLabel = (minutes: number) => minutes >= 60 && minutes % 60 === 0
  ? `${minutes / 60} ${minutes === 60 ? "hour" : "hours"}` : `${minutes} minutes`;

function CollectionFrequency({ onSaved }: { onSaved: () => Promise<void> }) {
  const { data, error, reload } = useApi<CollectionConfig>("/api/settings/app");
  const [picked, setPicked] = useState<number | null>(null);
  const [saved, setSaved] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const current = saved ?? data?.collect_interval_minutes;
  const value = picked ?? current;
  const options = data?.collect_interval_options ?? [];
  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (value === undefined || busy) return;
    setBusy(true);
    setMessage(null);
    setErr(null);
    try {
      const result = await api.put<CollectionConfig>("/api/settings/app", { collect_interval_minutes: value });
      setSaved(result.collect_interval_minutes);
      setPicked(null);
      setMessage(`Saved. Automatic refresh is every ${intervalLabel(result.collect_interval_minutes)}. The collector picks this up within a minute when idle.`);
      void onSaved();
    } catch {
      setErr("Refresh frequency could not be confirmed. Check the connection and try Save again.");
    } finally {
      setBusy(false);
    }
  }
  if (!data) return error
    ? <div role="alert" className="mt-3 text-sm"><p>Refresh frequency could not be loaded.</p><button className="btn-secondary mt-2" onClick={() => void reload()}>Try again</button></div>
    : <p role="status" className="mt-3 text-sm muted">Loading refresh frequency...</p>;
  return (
    <form className="mt-3" onSubmit={save}>
      <div className="flex flex-wrap items-end gap-3">
        <Field id="refresh-every" label="Refresh every">
          <select id="refresh-every" className="input" value={value} disabled={busy} aria-describedby="refresh-hint"
            onChange={(e) => { setPicked(Number(e.target.value)); setMessage(null); setErr(null); }}>
            {current !== undefined && !options.includes(current) && <option value={current} disabled>{intervalLabel(current)} (current)</option>}
            {options.map((minutes) => <option key={minutes} value={minutes}>{intervalLabel(minutes)}</option>)}
          </select>
        </Field>
        <button className="btn-primary" disabled={busy || value === current || value === undefined || !options.includes(value)}>{busy ? "Saving..." : "Save"}</button>
      </div>
      <p id="refresh-hint" className="mt-2 text-xs muted">Longer intervals check for new information less often. Run now still checks immediately.</p>
      {message && <p role="status" className="mt-2 text-sm">{message}</p>}
      {err && <p role="alert" className="mt-2 text-sm text-red-600 dark:text-red-400">{err}</p>}
    </form>
  );
}

export default function SettingsPage() {
  const { data: status, error, loadedAt, reload: reloadStatus } = useApi<StatusInfo>("/api/status", 5000);
  const { data: runs, reload: reloadRuns } = useApi<RunInfo[]>("/api/runs", 5000);
  const { topics, clients, loaded, reload: reloadTopics } = useTopics();
  const [showInactive, setShowInactive] = useState({ clients: false, topics: false });
  // Links like /settings#topics land on the section once it has rendered; ?add=topic (or client) goes on to the
  // empty row for a new one, ready to type in.
  const location = useLocation();
  const navigate = useNavigate();
  const params = new URLSearchParams(location.search);
  const add = params.get("add");
  const newRow = add === "topic" ? "t-new-name" : add === "client" ? "c-new-name" : null;
  const linked = TABS.find((t) => t.cards.some((c) => location.hash === `#${c}`));
  const tab = newRow ? "work" : linked?.id ?? TABS.find((t) => t.id === params.get("tab"))?.id ?? "station";
  const choose = (id: string) => {
    const next = new URLSearchParams(location.search);
    next.set("tab", id);
    next.delete("add");
    navigate({ pathname: "/settings", search: next.toString(), hash: "" });
  };
  useEffect(() => {
    if (!loaded) return;
    const timers = [50, 300, 800].map((ms) => window.setTimeout(() => {
      const el = document.getElementById(newRow ?? location.hash.slice(1));
      if (el) {
        if (newRow && el instanceof HTMLInputElement) el.focus({ preventScroll: true });
        el.scrollIntoView({ block: newRow ? "center" : "start" });
      }
    }, ms));
    return () => timers.forEach(clearTimeout);
  }, [loaded, newRow, location.hash, tab]);
  const [busy, setBusy] = useState(false);

  async function runNow() {
    setBusy(true);
    try {
      await api.post("/api/run");
      await Promise.all([reloadStatus(), reloadRuns()]);
    } finally {
      setBusy(false);
    }
  }

  return (
    <ActiveTab.Provider value={tab}>
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold">Settings</h1>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
            Choose a section. Credits and Azure costs are on{" "}
            <Link to="/token-burn" className="text-brand-700 underline dark:text-brand-300">
              Token burn
            </Link>
            .
          </p>
        </div>
        <div className="flex gap-3 text-sm">
          <button type="button" className="text-brand-700 hover:underline dark:text-brand-300" onClick={() => setAllSections(true, TABS.find((t) => t.id === tab)!.cards)} title="Open every card in this tab">
            Expand this tab
          </button>
          <button type="button" className="text-brand-700 hover:underline dark:text-brand-300" onClick={() => setAllSections(false, TABS.find((t) => t.id === tab)!.cards)} title="Fold every card in this tab away">
            Collapse this tab
          </button>
        </div>
      </div>

      <div className="border-b border-slate-200 dark:border-slate-700">
        <div role="tablist" aria-label="Settings sections" className="-mb-px flex flex-wrap gap-x-1">
          {TABS.map((t, i) => (
            <button key={t.id} type="button" role="tab" id={`settings-tab-${t.id}`}
              aria-selected={tab === t.id} aria-controls={`settings-panel-${t.id}`} tabIndex={tab === t.id ? 0 : -1}
              onClick={() => choose(t.id)}
              onKeyDown={(e) => {
                const next = e.key === "Home" ? 0 : e.key === "End" ? TABS.length - 1
                  : e.key === "ArrowRight" ? (i + 1) % TABS.length : e.key === "ArrowLeft" ? (i + TABS.length - 1) % TABS.length : -1;
                if (next >= 0) {
                  e.preventDefault();
                  choose(TABS[next].id);
                  document.getElementById(`settings-tab-${TABS[next].id}`)?.focus();
                }
              }}
              className={`border-b-2 px-3 py-2 text-sm font-medium ${tab === t.id
                ? "border-brand-600 text-brand-700 dark:border-brand-400 dark:text-brand-300"
                : "border-transparent text-slate-500 hover:border-slate-300 hover:text-slate-700 dark:text-slate-400 dark:hover:text-slate-200"}`}>
              {t.title}
            </button>
          ))}
        </div>
      </div>

      <LoadProblem error={error} loadedAt={loadedAt} reload={reloadStatus} />
      <Group id="station" title="WorkStation" description="Collecting, connections, the AI model, spotting finished items, email drafts, Teams replies, scheduling, privacy and how WorkStation looks." cards={["collection", "appearance", "connection", "model", "done-check", "email-drafts", "teams-replies", "scheduling", "privacy"]}>
        <CollapsibleCard
          id="collection"
          title="Collection"
          defaultOpen
          summary={
            status &&
            `${status.proxy_configured ? "Connected" : "Proxy not configured"} as ${status.me?.email ?? "unknown"} · ${
              status.active_run ? "running now" : status.last_run ? `last run ${ago(status.last_run.finished_at)}` : "no runs yet"
            }`
          }
          action={
            <button className="btn-primary" onClick={runNow} disabled={busy || !!status?.active_run}>
              {status?.active_run ? "Running…" : "Run now"}
            </button>
          }
        >
          {status && (
            <div className="space-y-1 text-sm">
              <div>
                Signed in to Microsoft 365 as <strong>{status.me?.email ?? "unknown (no run yet)"}</strong> via the Logic App proxy{" "}
                {status.proxy_configured ? "✅" : "❌ not configured"}
              </div>
              <div>
                Analysis: {status.llm.enabled ? <>✅ {status.llm.model}</> : "heuristics only (no model configured)"}{" "}
                <a href="#model" className="text-brand-700 hover:underline dark:text-brand-300">
                  Change
                </a>
              </div>
              <div className="muted">
                Runs every {status.interval_minutes} minutes while this machine is on. {status.counts.items ?? 0} messages,{" "}
                {status.counts.threads ?? 0} conversations, {status.counts.events ?? 0} calendar events stored locally.
              </div>
            </div>
          )}
          <CollectionFrequency onSaved={reloadStatus} />
        </CollapsibleCard>
        <Appearance />
        <ConnectionSettings onSaved={reloadStatus} />
        <ModelSettings onSaved={reloadStatus} />
        <DoneCheck />
        <EmailDrafts />
        <TeamsReplies />
        <Scheduling />
        <Privacy />
      </Group>

      <Group id="reads" title="You and what WorkStation reads" description="Your organisation, your working week and language, who to leave out, and what to keep from Viva Engage." cards={["org", "hours", "personal", "engage"]}>
        <div className="lg:col-span-2">
          <Organisation />
        </div>
        <div className="lg:col-span-2">
          <WorkingHours />
        </div>
        <PersonalContacts />
        <EngageInterests />
      </Group>

      <Group id="work" title="Clients and topics" description="Who the work is for and what it's about." cards={["clients", "topics"]}>
        <div className="lg:col-span-2">
          <CollapsibleCard
            id="clients"
            title="Clients"
            summary={loaded ? `${clients.filter((c) => c.active).length} active: ${clients.filter((c) => c.active).map((c) => c.name).join(", ")}` : undefined}
          >
            <p className="text-sm leading-relaxed muted">
              Who the work is for. Conversations are matched to a client by participants' email domains, or by the names in
              "Also known as" (so internal mail about a client counts too).
            </p>
            <div className="mt-3 flex flex-wrap items-center gap-4">
              <ActiveChooser items={clients} what="clients" endpoint="/api/config/clients/active" onSaved={reloadTopics} />
              <ShowInactive count={clients.filter((c) => !c.active).length} shown={showInactive.clients} what="clients"
                onChange={(v) => setShowInactive((x) => ({ ...x, clients: v }))} />
            </div>
            <div className="mt-3">
              {clients.filter((c) => c.active || showInactive.clients).map((c) => (
                <div key={JSON.stringify(c)} className={c.active ? "" : "opacity-60"} title={c.active ? undefined : "Inactive"}>
                  <ClientEditor c={c} onSaved={reloadTopics} />
                </div>
              ))}
              <div className="mt-2 rounded-lg bg-slate-50 px-3 dark:bg-slate-900/40">
                <ClientEditor onSaved={reloadTopics} />
              </div>
            </div>
          </CollapsibleCard>
        </div>
        <div className="lg:col-span-2">
          <CollapsibleCard id="topics" title="Topics" summary={loaded ? `${topics.filter((t) => t.active).length} active of ${topics.length}` : undefined}>
            <p className="text-sm leading-relaxed muted">
              What the work is about. Each conversation gets one main topic, matched by keywords and preferring its client's topics
              (a client's only topic is the default). Themes are tags that cut across clients. Saving re-matches everything; your
              manual choices are kept.
            </p>
            <div className="mt-3 flex flex-wrap items-center gap-4">
              <ActiveChooser items={topics} what="topics" endpoint="/api/config/projects/active" onSaved={reloadTopics}
                hint={(id) => {
                  const t = topics.find((x) => x.id === id);
                  return t?.kind === "theme" ? "theme" : clients.find((c) => c.id === t?.client_id)?.name;
                }} />
              <ShowInactive count={topics.filter((t) => !t.active).length} shown={showInactive.topics} what="topics"
                onChange={(v) => setShowInactive((x) => ({ ...x, topics: v }))} />
            </div>
            <div className="mt-3">
              {topics.filter((p) => p.active || showInactive.topics).map((p) => (
                <div key={JSON.stringify(p)} className={p.active ? "" : "opacity-60"} title={p.active ? undefined : "Inactive"}>
                  <TopicEditor p={p} clients={clients} onSaved={reloadTopics} />
                </div>
              ))}
              <div className="mt-2 rounded-lg bg-slate-50 px-3 dark:bg-slate-900/40">
                <TopicEditor clients={clients} onSaved={reloadTopics} />
              </div>
            </div>
          </CollapsibleCard>
        </div>
      </Group>

      <Group id="past" title="History and runs" description="Fetching older mail and chats, and how recent runs went." cards={["history", "runs"]}>
        <div className="lg:col-span-2">
          <HistoryBackfill />
        </div>
        <div className="lg:col-span-2">
          <CollapsibleCard
            id="runs"
            title="Run history"
            summary={
              runs?.length
                ? `Last ${runs.length}: ${runs.filter((r) => r.status === "ok").length} ok, ${runs.filter((r) => r.status === "partial").length} partial, ${
                    runs.filter((r) => r.status === "error").length
                  } failed`
                : undefined
            }
          >
            <div className="max-h-[28rem] overflow-y-auto overscroll-contain">
              <table className="w-full text-sm">
                <thead className="eyebrow sticky top-0 z-10 bg-white text-left dark:bg-slate-800">
                  <tr>
                    <th className="py-2 font-medium">Started</th>
                    <th className="py-2 font-medium">Trigger</th>
                    <th className="py-2 font-medium">Status</th>
                    <th className="py-2 font-medium">Took</th>
                    <th className="py-2 font-medium">Collected</th>
                    <th className="py-2 font-medium">Analysed</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-700/60">
                  {runs?.map((r) => (
                    <tr key={r.id} className="align-top">
                      <td className="py-2" title={dateTime(r.started_at)}>
                        {ago(r.started_at ?? r.requested_at)}
                      </td>
                      <td className="py-2">{r.trigger}</td>
                      <td className="py-2">
                        <span
                          className={
                            r.status === "ok"
                              ? "text-emerald-600"
                              : r.status === "partial"
                                ? "text-amber-600"
                                : r.status === "error"
                                  ? "text-red-600"
                                  : "muted"
                          }
                        >
                          {r.status}
                        </span>
                        {r.error && <div className="mt-1 max-w-md whitespace-pre-wrap text-xs text-red-600">{r.error}</div>}
                      </td>
                      <td className="py-2">{r.stats.total_seconds ? `${r.stats.total_seconds}s` : "—"}</td>
                      <td className="py-2 text-xs">
                        {r.stats.mail_stored ?? 0} mail · {r.stats.chat_messages_stored ?? 0} chat · {r.stats.events_stored ?? 0} events ·{" "}
                        {r.stats.recaps_stored ?? 0} recaps
                      </td>
                      <td className="py-2 text-xs">
                        {r.stats.analysed_llm ?? 0} by model
                        {r.stats.analysis_backlog ? ` · ${r.stats.analysis_backlog} queued` : ""}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </CollapsibleCard>
        </div>
      </Group>
    </div>
    </ActiveTab.Provider>
  );
}
