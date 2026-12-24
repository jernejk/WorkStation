import NotConnected from "../components/NotConnected";
import { useMemo, useState } from "react";
import type { PersonRow, StatusInfo } from "../api/types";
import EmptyState from "../components/EmptyState";
import HoverCard from "../components/HoverCard";
import LoadProblem from "../components/LoadProblem";
import SourceIcon, { SourceCounts } from "../components/SourceIcon";
import { SOURCE_LABEL, ago } from "../lib/format";
import { initials } from "../lib/ui";
import { useApi } from "../lib/useApi";

const total = (p: PersonRow) =>
  Object.values(p.inbound ?? {}).reduce((a, b) => a + b, 0) + Object.values(p.outbound ?? {}).reduce((a, b) => a + b, 0);

const kindOf = (p: PersonRow): "internal" | "partner" | "external" =>
  p.org === "partner" ? "partner" : p.org === "internal" || (p.org === undefined && p.internal !== false) ? "internal" : "external";

/** Rings: none for my own organisation, sky for partners, amber for everyone else outside. Shape is the word on the card. */
const RING = {
  internal: "ring-2 ring-white dark:ring-slate-800",
  partner: "ring-2 ring-sky-500",
  external: "ring-2 ring-amber-400",
} as const;

/** Their directory photo, else their organisation's icon (from its own website), else initials. */
function Face({ p, size = 32 }: { p: PersonRow; size?: number }) {
  const [stage, setStage] = useState<"photo" | "icon" | "initials">("photo");
  const ring = RING[kindOf(p)];
  if (stage === "initials")
    return (
      <span
        className={`inline-flex shrink-0 items-center justify-center rounded-full bg-slate-400 font-bold text-white dark:bg-slate-600 ${ring}`}
        style={{ width: size, height: size, fontSize: size * 0.36 }}
        aria-hidden
      >
        {initials(p.name)}
      </span>
    );
  if (stage === "icon")
    return (
      <span className={`inline-flex shrink-0 items-center justify-center rounded-full bg-white dark:bg-slate-100 ${ring}`} style={{ width: size, height: size }} aria-hidden>
        <img
          src={`/api/orgs/icon?domain=${encodeURIComponent(p.domain)}`}
          alt=""
          loading="lazy"
          onError={() => setStage("initials")}
          className="object-contain"
          style={{ width: size * 0.6, height: size * 0.6 }}
        />
      </span>
    );
  return (
    <img
      src={`/api/people/photo?email=${encodeURIComponent(p.email)}`}
      alt=""
      loading="lazy"
      onError={() => setStage("icon")}
      className={`shrink-0 rounded-full object-cover ${ring}`}
      style={{ width: size, height: size }}
    />
  );
}

/** "Partner · Northwind" or "External · Adatum": who someone outside my organisation is with. */
function OrgBadge({ p }: { p: PersonRow }) {
  const kind = kindOf(p);
  if (kind === "internal") return null;
  const who = p.org_name || p.company || p.domain;
  return (
    <span
      className={`mt-0.5 inline-block rounded-full px-2 py-0.5 text-[11px] font-medium ${
        kind === "partner"
          ? "bg-sky-100 text-sky-800 dark:bg-sky-900/40 dark:text-sky-200"
          : "bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-200"
      }`}
    >
      {kind === "partner" ? "Partner" : "External"}
      {who ? ` · ${who}` : ""}
    </span>
  );
}

/** Like the Outlook/Teams contact card: who they are, where, their leads, and ways to reach them. */
export function ContactCard({ p }: { p: PersonRow }) {
  const where = [p.city || p.office, p.country].filter(Boolean).join(", ");
  const enc = encodeURIComponent(p.email);
  return (
    <div className="space-y-3">
      <div className="flex items-center gap-3">
        <Face p={p} size={56} />
        <div className="min-w-0">
          <div className="truncate text-base font-semibold text-slate-900 dark:text-white">{p.name}</div>
          {p.title && <div className="truncate text-xs">{p.title}</div>}
          {p.department && <div className="truncate text-xs muted">{p.department}</div>}
          <OrgBadge p={p} />
        </div>
      </div>
      <div className="flex flex-wrap gap-1.5">
        <a className="btn-secondary px-2.5 py-1 text-xs" href={`https://teams.microsoft.com/l/chat/0/0?users=${enc}`} target="_blank" rel="noreferrer">
          💬 Chat
        </a>
        <a className="btn-secondary px-2.5 py-1 text-xs" href={`https://teams.microsoft.com/l/call/0/0?users=${enc}`} target="_blank" rel="noreferrer">
          📞 Call
        </a>
        <a className="btn-secondary px-2.5 py-1 text-xs" href={`mailto:${p.email}`}>
          ✉ Email
        </a>
        <a className="btn-secondary px-2.5 py-1 text-xs" href={`/search?person=${enc}`}>
          Conversations
        </a>
      </div>
      <dl className="grid grid-cols-[6.5rem_1fr] gap-x-2 gap-y-1 text-xs">
        <dt className="muted">Email</dt>
        <dd className="truncate">
          <a className="text-brand-700 hover:underline dark:text-brand-300" href={`mailto:${p.email}`}>
            {p.email}
          </a>
        </dd>
        {where && (
          <>
            <dt className="muted">Location</dt>
            <dd>{where}</dd>
          </>
        )}
        {p.manager && (
          <>
            <dt className="muted">Manager</dt>
            <dd>{p.manager}</dd>
          </>
        )}
        {p.preferred_channel && (
          <>
            <dt className="muted">Reaches me by</dt>
            <dd className="inline-flex items-center gap-1">
              <SourceIcon source={p.preferred_channel} className="h-3.5 w-3.5" /> {SOURCE_LABEL[p.preferred_channel]}
            </dd>
          </>
        )}
        {p.projects.length > 0 && (
          <>
            <dt className="muted">Working on</dt>
            <dd>{p.projects.join(", ")}</dd>
          </>
        )}
        <dt className="muted">Last heard</dt>
        <dd>{ago(p.last_ts)}</dd>
      </dl>
    </div>
  );
}

/** "Carl" from "Trandafilovic, Carl", "Natasha" from "natasha.gupta@contoso.com". */
function firstName(name: string) {
  const n = name.includes("@") ? name.split("@")[0].split(/[._]/)[0] : name.includes(",") ? name.split(",")[1] : name;
  const w = n.trim().split(/\s+/)[0] || name;
  return w.charAt(0).toUpperCase() + w.slice(1);
}

function Me() {
  const { data } = useApi<StatusInfo>("/api/status");
  const [failed, setFailed] = useState(false);
  const email = data?.me?.email;
  return email && !failed ? (
    <img
      src={`/api/people/photo?email=${encodeURIComponent(email)}`}
      alt=""
      onError={() => setFailed(true)}
      className="h-16 w-16 rounded-full object-cover shadow-lg ring-4 ring-brand-500"
    />
  ) : (
    <span className="flex h-16 w-16 items-center justify-center rounded-full bg-brand-600 text-sm font-bold text-white shadow-lg">You</span>
  );
}

const RINGS = [
  { r: 0.2, n: 6 },
  { r: 0.34, n: 12 },
  { r: 0.47, n: 22 },
];

/** Me in the middle; the people I deal with most closest in. */
function Orbit({ people }: { people: PersonRow[] }) {
  const placed = useMemo(() => {
    const out: { p: PersonRow; x: number; y: number; size: number }[] = [];
    let i = 0;
    RINGS.forEach((ring, k) => {
      const group = people.slice(i, i + ring.n);
      i += ring.n;
      group.forEach((p, j) => {
        const a = (2 * Math.PI * j) / group.length - Math.PI / 2 + k * 0.35;
        out.push({ p, x: 0.5 + ring.r * Math.cos(a), y: 0.5 + ring.r * Math.sin(a), size: [52, 42, 34][k] });
      });
    });
    return out;
  }, [people]);
  const extra = Math.max(0, people.length - RINGS.reduce((a, r) => a + r.n, 0));
  return (
    <div className="card p-4">
      <div className="relative mx-auto aspect-square w-full max-w-[760px]">
        {RINGS.map((r) => (
          <div
            key={r.r}
            className="absolute rounded-full border border-dashed border-slate-200 dark:border-slate-700"
            style={{ left: `${(0.5 - r.r) * 100}%`, top: `${(0.5 - r.r) * 100}%`, width: `${r.r * 200}%`, height: `${r.r * 200}%` }}
            aria-hidden
          />
        ))}
        <div className="absolute flex -translate-x-1/2 -translate-y-1/2 flex-col items-center gap-1" style={{ left: "50%", top: "50%" }}>
          <Me />
          <span className="text-[11px] font-semibold text-brand-700 dark:text-brand-300">You</span>
        </div>
        {placed.map(({ p, x, y, size }) => (
          <div key={p.email} className="absolute -translate-x-1/2 -translate-y-1/2" style={{ left: `${x * 100}%`, top: `${y * 100}%` }}>
            <HoverCard content={() => <ContactCard p={p} />}>
              <a href={`/search?person=${encodeURIComponent(p.email)}`} className="group flex flex-col items-center gap-1" aria-label={`${p.name}, ${total(p)} messages`}>
                <span className="transition-transform group-hover:scale-110">
                  <Face p={p} size={size} />
                </span>
                <span className="max-w-[6.5rem] truncate text-center text-[11px] leading-tight text-slate-600 dark:text-slate-300">{firstName(p.name)}</span>
              </a>
            </HoverCard>
          </div>
        ))}
      </div>
      <div className="mt-2 flex flex-wrap items-center justify-center gap-4 text-xs muted">
        <span>Closer in = more messages in the last 30 days</span>
        <span className="inline-flex items-center gap-1.5">
          <span className="inline-block h-3 w-3 rounded-full ring-2 ring-sky-500" /> Partner
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="inline-block h-3 w-3 rounded-full ring-2 ring-amber-400" /> External
        </span>
        {extra > 0 && <span>{extra} more in the table view</span>}
      </div>
      <details className="mx-auto mt-3 max-w-2xl text-xs text-slate-600 dark:text-slate-300">
        <summary className="cursor-pointer select-none text-center muted hover:text-brand-700 dark:hover:text-brand-300">How the orbit is worked out</summary>
        <ul className="mt-2 list-disc space-y-1 pl-5">
          <li>
            It's worked out afresh each time you open this page, from the messages WorkStation has collected in the last 30 days. WorkStation collects
            every 15 minutes, so it's never more than about 15 minutes behind.
          </li>
          <li>
            Each person is counted by the emails, Teams messages and Viva Engage posts between you: theirs to you, and yours to them. Automated
            mail and meeting recaps don't count, and nor do Engage threads you're not part of.
          </li>
          <li>The 6 people with the most messages sit on the inner ring, the next 12 on the middle ring and the next 22 on the outer ring.</li>
          <li>Job titles, departments, managers and photos come from the directory. WorkStation checks them once a day and looks each person up again every 14 days.</li>
          <li>
            Someone without a photo shows their organisation's icon, fetched from that organisation's own website and kept on this computer, or their
            initials. Who counts as a colleague or a partner is set in Settings → Your organisation.
          </li>
        </ul>
      </details>
    </div>
  );
}

export default function PeoplePage() {
  const { data, error, reload } = useApi<PersonRow[]>("/api/people");
  const [q, setQ] = useState("");
  const [view, setView0] = useState<"orbit" | "table">(() => (localStorage.getItem("saw_people_view") as "orbit" | "table") || "orbit");
  const setView = (v: "orbit" | "table") => (localStorage.setItem("saw_people_view", v), setView0(v));
  const [who, setWho] = useState<"" | "internal" | "partner" | "external">("");
  const rows = (data ?? [])
    .filter((p) => !who || kindOf(p) === who)
    .filter(
      (p) =>
        !q ||
        [p.name, p.email, p.title, p.department, p.company, p.manager, p.city, p.country].some((x) =>
          (x ?? "").toLowerCase().includes(q.toLowerCase()),
        ),
    )
    .sort((a, b) => total(b) - total(a));
  const ext = (data ?? []).filter((p) => kindOf(p) === "external").length;
  const partners = (data ?? []).filter((p) => kindOf(p) === "partner").length;
  const filters = [
    ["", "Everyone"],
    ["internal", "Internal"],
    ...(partners || who === "partner" ? ([["partner", "Partners"]] as const) : []),
    ["external", "External"],
  ] as const;
  const seg = (on: boolean) =>
    `px-2.5 py-1 ${on ? "bg-brand-600 text-white dark:bg-brand-500" : "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-700"}`;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold">People</h1>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
            Who you deal with, last 30 days{data ? ` · ${data.length} people, ${partners ? `${partners} from partners, ` : ""}${ext} external` : ""}. Hover anyone for their card.
          </p>
            <NotConnected what="Teams and Viva Engage messages, people photos and directory details" />
        </div>
        <span className="inline-flex overflow-hidden rounded-lg border border-slate-200 text-xs dark:border-slate-600" role="group" aria-label="View">
          <button type="button" className={seg(view === "orbit")} aria-pressed={view === "orbit"} onClick={() => setView("orbit")}>
            Orbit
          </button>
          <button type="button" className={seg(view === "table")} aria-pressed={view === "table"} onClick={() => setView("table")}>
            Table
          </button>
        </span>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <input className="input h-8 w-72 py-0 text-sm" value={q} onChange={(e) => setQ(e.target.value)} placeholder="⌕ Name, email, title, team or city" aria-label="Find someone" />
        {filters.map(([v, l]) => (
          <button
            key={v}
            type="button"
            aria-pressed={who === v}
            onClick={() => setWho(v)}
            className={`rounded-full px-2.5 py-1 text-xs font-medium ${who === v ? "bg-brand-600 text-white dark:bg-brand-500" : "bg-slate-100 text-slate-700 hover:bg-slate-200 dark:bg-slate-700 dark:text-slate-200"}`}
          >
            {l}
          </button>
        ))}
      </div>
      {!data && error ? (
        <LoadProblem error={error} reload={reload} />
      ) : !rows.length ? (
        <div className="card p-4">
          <EmptyState>{data ? "No one matches." : "Loading…"}</EmptyState>
        </div>
      ) : view === "orbit" ? (
        <Orbit people={rows} />
      ) : (
        <div className="card overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="border-b border-slate-200 text-left dark:border-slate-700">
              <tr className="eyebrow">
                <th className="px-4 py-3 font-medium">Person</th>
                <th className="px-4 py-3 font-medium">Usually reaches you by</th>
                <th className="px-4 py-3 font-medium">From them</th>
                <th className="px-4 py-3 font-medium">From you</th>
                <th className="px-4 py-3 font-medium">Projects</th>
                <th className="px-4 py-3 font-medium">Last heard</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-700/60">
              {rows.map((p) => (
                <tr
                  key={p.email}
                  className={kindOf(p) === "external" ? "bg-amber-50/50 dark:bg-amber-900/10" : kindOf(p) === "partner" ? "bg-sky-50/50 dark:bg-sky-900/10" : ""}
                >
                  <td className="px-4 py-2">
                    <HoverCard content={() => <ContactCard p={p} />}>
                      <div className="flex items-center gap-2.5">
                        <Face p={p} size={30} />
                        <div className="min-w-0">
                          <div className="font-medium">
                            {p.name}
                            {kindOf(p) === "external" && (
                              <span className="ml-1.5 rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800 dark:bg-amber-900/40 dark:text-amber-200">EXTERNAL</span>
                            )}
                            {kindOf(p) === "partner" && (
                              <span className="ml-1.5 rounded bg-sky-100 px-1.5 py-0.5 text-[10px] font-semibold text-sky-800 dark:bg-sky-900/40 dark:text-sky-200">PARTNER</span>
                            )}
                          </div>
                          {(p.title || p.department) && <div className="text-xs muted">{[p.title, p.department].filter(Boolean).join(" · ")}</div>}
                        </div>
                      </div>
                    </HoverCard>
                  </td>
                  <td className="px-4 py-2">
                    {p.preferred_channel ? (
                      <span className="inline-flex items-center gap-1.5">
                        <SourceIcon source={p.preferred_channel} /> {SOURCE_LABEL[p.preferred_channel]}
                      </span>
                    ) : (
                      "—"
                    )}
                  </td>
                  <td className="px-4 py-2">
                    <SourceCounts counts={p.inbound} />
                  </td>
                  <td className="px-4 py-2">
                    <SourceCounts counts={p.outbound} />
                  </td>
                  <td className="px-4 py-2 text-xs">{p.projects.join(", ") || <span className="muted">—</span>}</td>
                  <td className="whitespace-nowrap px-4 py-2 muted">{ago(p.last_ts)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
