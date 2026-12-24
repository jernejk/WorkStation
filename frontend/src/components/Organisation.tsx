import { useDirectOutlook } from "../lib/outlook";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { ManagerPerson, ManagerView, OrgConfig, Partner } from "../api/types";
import { useApi } from "../lib/useApi";
import LoadProblem from "./LoadProblem";

const split = (s: string) =>
  s
    .split(",")
    .map((x) => x.trim())
    .filter(Boolean);

type Row = { name: string; domains: string };

function Label({ id, children }: { id: string; children: React.ReactNode }) {
  return (
    <label className="eyebrow mb-1 block" htmlFor={id}>
      {children}
    </label>
  );
}

/** "Contoso · contoso.com and fabrikam.com internal · 2 partners": for a closed card. */
export function orgSummary(o: OrgConfig | null | undefined): string | undefined {
  if (!o) return undefined;
  const n = o.partners.length;
  return `${o.name || "Not set"} · ${o.all_internal.join(", ") || "no internal domains"} · ${n ? `${n} partner${n === 1 ? "" : "s"}` : "no partners"}`;
}

/**
 * My organisation's name, the other email domains that count as internal (my sign-in domain always does), and the
 * partners I work alongside. Used in Settings and in setup (`probe` asks Microsoft 365 who I am before the first
 * collection); `saveLabel` and `onSaved` let setup carry on after saving.
 */
export function OrganisationFields({ saveLabel = "Save", onSaved, probe = false }: { saveLabel?: string; onSaved?: () => void; probe?: boolean }) {
  const { data, error, reload } = useApi<OrgConfig>(probe ? "/api/settings/org?probe=true" : "/api/settings/org");
  const [name, setName] = useState<string | null>(null);
  const [internal, setInternal] = useState("");
  const [partners, setPartners] = useState<Row[]>([]);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (data && name === null) {
      setName(data.name);
      setInternal(data.internal_domains.join(", "));
      setPartners(data.partners.map((p) => ({ name: p.name, domains: p.domains.join(", ") })));
    }
  }, [data, name]);
  if (error && !data) return <LoadProblem error={error} reload={reload} />;
  if (!data || name === null) return <p className="text-sm muted">{probe ? "Asking Microsoft 365 who you work for…" : "Loading…"}</p>;

  async function save() {
    setBusy(true);
    setMsg(null);
    try {
      const body: { name: string; internal_domains: string[]; partners: Partner[] } = {
        name: name!.trim(),
        internal_domains: split(internal),
        partners: partners.map((p) => ({ name: p.name.trim(), domains: split(p.domains) })),
      };
      const saved = await api.put<OrgConfig>("/api/settings/org", body);
      setName(saved.name);
      setInternal(saved.internal_domains.join(", "));
      setPartners(saved.partners.map((p) => ({ name: p.name, domains: p.domains.join(", ") })));
      await reload();
      setMsg({ ok: true, text: "Saved. WorkStation uses it from the next collection." });
      onSaved?.();
    } catch (e) {
      setMsg({ ok: false, text: (e as Error).message });
    } finally {
      setBusy(false);
    }
  }
  const setRow = (i: number, r: Partial<Row>) => setPartners(partners.map((p, k) => (k === i ? { ...p, ...r } : p)));

  return (
    <div className="space-y-4">
      <div className="grid gap-4 md:grid-cols-2">
        <div>
          <Label id="org-name">Organisation</Label>
          <input id="org-name" className="input" value={name} placeholder={data.name_suggested ?? "Your organisation"} onChange={(e) => setName(e.target.value)} />
          <p className="mt-1 text-xs muted">
            {data.name_source === "directory"
              ? "From your directory profile."
              : data.name_source === "domain"
                ? "A guess from your sign-in address. Change it if it's not quite right."
                : data.name_source === "saved"
                  ? data.name_suggested && data.name_suggested !== data.name
                    ? `Your directory says ${data.name_suggested}.`
                    : null
                  : "WorkStation hasn't seen your sign-in address yet."}
          </p>
        </div>
        <div>
          <Label id="org-internal">Also internal</Label>
          <input id="org-internal" className="input" value={internal} placeholder="sister-company.com" onChange={(e) => setInternal(e.target.value)} />
          <p className="mt-1 text-xs muted">
            {data.my_domain ? (
              <>
                <strong>{data.my_domain}</strong>, your sign-in domain, is always internal. Add any other domains your colleagues use, separated by commas.
              </>
            ) : (
              "Your sign-in domain is always internal. Add any other domains your colleagues use, separated by commas."
            )}
          </p>
        </div>
      </div>
      <div>
        <div className="eyebrow mb-1">Partners</div>
        <p className="mb-2 text-xs muted">
          Organisations you work alongside that aren't your clients, such as a vendor or a subcontractor. WorkStation keeps them apart from your clients
          and from everyone else outside.
        </p>
        {partners.map((p, i) => (
          <div key={i} className="mb-2 grid items-end gap-2 md:grid-cols-12">
            <div className="md:col-span-4">
              <Label id={`partner-${i}-name`}>Partner</Label>
              <input id={`partner-${i}-name`} className="input" value={p.name} onChange={(e) => setRow(i, { name: e.target.value })} />
            </div>
            <div className="md:col-span-7">
              <Label id={`partner-${i}-dom`}>Email domains</Label>
              <input id={`partner-${i}-dom`} className="input" value={p.domains} placeholder="partner.com, partner.com.au" onChange={(e) => setRow(i, { domains: e.target.value })} />
            </div>
            <div className="md:col-span-1">
              <button
                type="button"
                className="btn-secondary px-3 py-1.5"
                aria-label={`Remove ${p.name || "this partner"}`}
                title="Remove"
                onClick={() => setPartners(partners.filter((_, k) => k !== i))}
              >
                ✕
              </button>
            </div>
          </div>
        ))}
        <button type="button" className="btn-secondary px-3 py-1.5 text-sm" onClick={() => setPartners([...partners, { name: "", domains: "" }])}>
          Add a partner
        </button>
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <button className="btn-primary" onClick={save} disabled={busy}>
          {busy ? "Saving…" : saveLabel}
        </button>
        {msg && <p className={`text-sm ${msg.ok ? "text-teal-700 dark:text-teal-300" : "text-red-600 dark:text-red-400"}`}>{msg.text}</p>}
      </div>
    </div>
  );
}

/** Today, once: what WorkStation thinks my organisation is, until I say it's right or change it. */
export function OrganisationCheck() {
  const { data, reload } = useApi<OrgConfig>("/api/settings/org");
  const [busy, setBusy] = useState(false);
  if (!data || data.checked || !data.my_domain) return null;
  const n = data.partners.length;
  return (
    <section className="card border-l-4 border-l-brand-500 p-4" aria-labelledby="org-check-h">
      <h2 id="org-check-h" className="font-semibold">
        Check your organisation
      </h2>
      <p className="mt-1 text-sm">
        WorkStation thinks you work at <strong>{data.name}</strong>, and treats <strong>{data.all_internal.join(", ")}</strong> as internal.{" "}
        {n ? `It keeps ${data.partners.map((p) => p.name).join(", ")} apart as partners.` : "No partners are set up."} This shapes who counts as a
        colleague, a partner or a client.
      </p>
      <div className="mt-3 flex flex-wrap gap-2">
        <button
          className="btn-primary px-3 py-1.5"
          disabled={busy}
          onClick={async () => {
            setBusy(true);
            try {
              await api.post("/api/settings/org/checked");
              await reload();
            } finally {
              setBusy(false);
            }
          }}
        >
          Looks right
        </button>
        <Link to="/settings#org" className="btn-secondary px-3 py-1.5">
          Change
        </Link>
      </div>
    </section>
  );
}

/**
 * My manager: one person. The directory's unless I pick someone; picking someone (from the people I deal with, or by
 * email) overrides it, and "Use the directory's" goes back.
 */
export function ManagerPicker() {
  const { data, error, reload } = useApi<ManagerView>("/api/settings/manager");
  const direct = useDirectOutlook();
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<ManagerPerson[]>([]);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  useEffect(() => {
    const term = q.trim();
    if (term.length < 2) {
      setHits([]);
      return;
    }
    const t = window.setTimeout(() => {
      api
        .get<ManagerPerson[]>(`/api/people/find?q=${encodeURIComponent(term)}`)
        .then(setHits)
        .catch(() => setHits([]));
    }, 200);
    return () => clearTimeout(t);
  }, [q]);
  if (!data) return error ? <LoadProblem error={error} reload={reload} /> : <p className="text-sm muted">Loading…</p>;

  async function run(fn: () => Promise<unknown>, said: string) {
    setBusy(true);
    setMsg(null);
    try {
      await fn();
      await reload();
      setQ("");
      setHits([]);
      setMsg({ ok: true, text: said });
    } catch (e) {
      setMsg({ ok: false, text: (e as Error).message });
    } finally {
      setBusy(false);
    }
  }
  const pick = (p: ManagerPerson) => run(() => api.put("/api/settings/manager", p), `${p.name} is your manager. About me has it.`);
  const typedEmail = /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(q.trim()) && !hits.some((h) => h.email === q.trim().toLowerCase());
  const cur = data.current;

  return (
    <div className="space-y-2">
      <div className="eyebrow">Manager</div>
      <p className="text-sm">
        {cur ? (
          <>
            <strong>{cur.name}</strong>
            {cur.title ? `, ${cur.title}` : ""}
            <span className="muted"> · {data.source === "settings" ? "you chose them" : "from your directory profile"}</span>
          </>
        ) : (
          <span className="muted">
            {direct ? "Not connected with direct sign-in: your directory manager." : "Your directory profile doesn't name a manager."} Choose one if you'd like
            WorkStation to know.
          </span>
        )}
      </p>
      {data.source === "settings" && (
        <button type="button" className="btn-secondary px-3 py-1.5 text-sm" disabled={busy} onClick={() => run(() => api.del("/api/settings/manager"), data.directory ? `Back to ${data.directory.name}, from your directory profile.` : "Cleared.")}>
          {data.directory ? `Use the directory's (${data.directory.name})` : "Clear"}
        </button>
      )}
      <div className="relative max-w-lg">
        <label htmlFor="manager-find" className="sr-only">
          Find your manager
        </label>
        <input
          id="manager-find"
          className="input"
          value={q}
          placeholder={cur ? "Someone else? Name or email" : "Name or email"}
          onChange={(e) => setQ(e.target.value)}
          autoComplete="off"
          role="combobox"
          aria-expanded={hits.length > 0 || typedEmail}
          aria-controls="manager-hits"
        />
        {(hits.length > 0 || typedEmail) && (
          <ul id="manager-hits" role="listbox" className="absolute z-10 mt-1 w-full overflow-hidden rounded-lg border border-slate-200 bg-white shadow-lg dark:border-slate-600 dark:bg-slate-800">
            {hits.map((h) => (
              <li key={h.email ?? h.name} role="option" aria-selected={false}>
                <button type="button" disabled={busy} className="block w-full px-3 py-2 text-left text-sm hover:bg-slate-100 dark:hover:bg-slate-700" onClick={() => pick(h)}>
                  <span className="font-medium">{h.name}</span>
                  <span className="muted"> {[h.title, h.email].filter(Boolean).join(" · ")}</span>
                </button>
              </li>
            ))}
            {typedEmail && (
              <li role="option" aria-selected={false}>
                <button
                  type="button"
                  disabled={busy}
                  className="block w-full px-3 py-2 text-left text-sm hover:bg-slate-100 dark:hover:bg-slate-700"
                  onClick={() => pick({ name: q.trim(), email: q.trim().toLowerCase(), title: null })}
                >
                  Use <strong>{q.trim()}</strong> {!direct && <span className="muted">(looked up in your directory)</span>}
                </button>
              </li>
            )}
          </ul>
        )}
      </div>
      <p className="text-xs muted">One person. Choosing someone here overrides your directory profile, and is added to About me.</p>
      {msg && <p className={`text-sm ${msg.ok ? "text-teal-700 dark:text-teal-300" : "text-red-600 dark:text-red-400"}`}>{msg.text}</p>}
    </div>
  );
}
