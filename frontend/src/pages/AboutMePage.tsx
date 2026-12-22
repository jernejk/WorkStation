import { useEffect, useMemo, useState } from "react";
import { api } from "../api/client";
import EmptyState from "../components/EmptyState";
import { useDrawer } from "../components/ThreadDrawer";
import HoverCard from "../components/HoverCard";
import LoadProblem from "../components/LoadProblem";
import { ago } from "../lib/format";
import { useApi } from "../lib/useApi";
import Waiting from "../components/Waiting";
import { LOCALE } from "../lib/locale";

type Status = "proposed" | "confirmed" | "past" | "rejected";

interface Fact {
  id: number;
  category: string;
  subject: string | null;
  text: string;
  status: Status;
  origin: "learned" | "told" | "correction";
  confidence: number;
  times_seen: number;
  evidence: { key: string; title: string | null }[];
  meta: { supersedes?: number; reason?: string; disputed?: string; ended?: string; ended_at?: string };
  replaces?: string;
  created_at: string | null;
  last_seen_at: string | null;
}

interface Knowledge {
  facts: Fact[];
  categories: Record<string, string>;
  status: {
    enabled: boolean;
    last_run: string | null;
    last_result: { new?: number; reinforced?: number; error?: string } | null;
    learned_back_to: string | null;
    bootstrap_floor: string | null;
    bootstrap_done: boolean;
    running: boolean;
    counts: Record<Status, number>;
  };
}

const ORIGIN: Record<Fact["origin"], string> = {
  learned: "Learned from my work",
  told: "I said so",
  correction: "From changes I made",
};

const longDate = (iso: string) => new Date(iso).toLocaleDateString(LOCALE, { day: "numeric", month: "short", year: "numeric" });

function Evidence({ f }: { f: Fact }) {
  const { open } = useDrawer();
  if (!f.evidence.length) return null;
  return (
    <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
      <span className="muted">Seen in</span>
      {f.evidence.slice(0, 4).map((e) => (
        <button key={e.key} type="button" className="max-w-[18rem] truncate text-brand-700 hover:underline dark:text-brand-300" onClick={() => open(e.key)}>
          {e.title || "a conversation"}
        </button>
      ))}
      {f.evidence.length > 4 && <span className="muted">+{f.evidence.length - 4}</span>}
    </span>
  );
}

function FactMeta({ f }: { f: Fact }) {
  return (
    <div className="space-y-1.5 text-xs">
      <div className="text-sm text-slate-900 dark:text-white">{f.text}</div>
      <div className="muted">
        {ORIGIN[f.origin]}
        {f.origin !== "told" && ` · ${Math.round(f.confidence * 100)}% sure`}
        {f.times_seen > 1 && ` · seen ${f.times_seen} times`}
        {f.last_seen_at && ` · ${ago(f.last_seen_at)}`}
      </div>
      {f.meta.disputed && <div className="text-amber-700 dark:text-amber-300">WorkStation isn't sure this is still true: {f.meta.disputed}</div>}
      <Evidence f={f} />
    </div>
  );
}

const dot = (f: Fact) =>
  f.meta.disputed ? "bg-amber-500" : f.origin === "told" || f.confidence >= 0.85 ? "bg-emerald-500" : f.confidence >= 0.6 ? "bg-amber-400" : "bg-slate-400";

/** To check, one at a time: y right, n not accurate, p no longer true, e edit, s skip. */
function ReviewCard({ facts, categories, onChange, onAll }: { facts: Fact[]; categories: Record<string, string>; onChange: () => void; onAll: () => void }) {
  const [i, setI] = useState(0);
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const f = facts[Math.min(i, facts.length - 1)];
  useEffect(() => setText(f?.text ?? ""), [f?.id, f?.text]);
  const patch = async (body: object) => {
    if (!f) return;
    setBusy(true);
    try {
      await api.patch(`/api/knowledge/facts/${f.id}`, body);
      setEditing(false);
      onChange();
    } finally {
      setBusy(false);
    }
  };
  const past = () => {
    const ended = prompt("It was true, but isn't now. When did it end? (optional, e.g. June 2026)", "");
    if (ended !== null) patch({ status: "past", ended });
  };
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement;
      if (!f || editing || busy || e.ctrlKey || e.metaKey || e.altKey || el.closest("input, textarea, select, [contenteditable]")) return;
      const act: Record<string, () => void> = {
        y: () => patch({ status: "confirmed" }),
        n: () => patch({ status: "rejected" }),
        p: past,
        e: () => setEditing(true),
        s: () => setI((v) => (v + 1) % facts.length),
      };
      if (act[e.key]) {
        e.preventDefault();
        act[e.key]();
      }
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  });
  if (!f) return <p className="text-sm muted">Nothing to check right now.</p>;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
        <span className="font-semibold uppercase tracking-wider text-slate-400">
          {Math.min(i, facts.length - 1) + 1} of {facts.length}
        </span>
        <span className="muted">
          <kbd className="rounded border px-1">y</kbd> right · <kbd className="rounded border px-1">n</kbd> not accurate ·{" "}
          <kbd className="rounded border px-1">p</kbd> no longer true · <kbd className="rounded border px-1">e</kbd> edit · <kbd className="rounded border px-1">s</kbd> skip
        </span>
      </div>
      {editing ? (
        <div className="flex flex-wrap gap-2">
          <input className="input min-w-[20rem] flex-1" value={text} onChange={(e) => setText(e.target.value)} aria-label="Fact" autoFocus onKeyDown={(e) => e.key === "Enter" && text.trim() && patch({ text, status: "confirmed" })} />
          <button className="btn-primary px-3 py-1.5" disabled={busy || !text.trim()} onClick={() => patch({ text, status: "confirmed" })}>
            Save as right
          </button>
          <button className="btn-secondary px-3 py-1.5" onClick={() => setEditing(false)}>
            Cancel
          </button>
        </div>
      ) : (
        <p className="text-lg font-semibold text-slate-900 dark:text-white">{f.text}</p>
      )}
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <span className="rounded-full bg-slate-100 px-2 py-0.5 dark:bg-slate-700">{categories[f.category] ?? f.category}</span>
        {f.subject && <span className="muted">{f.subject}</span>}
        <span className={`rounded-full px-2 py-0.5 ${f.confidence >= 0.85 ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-200" : "bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-200"}`}>
          {Math.round(f.confidence * 100)}% sure
        </span>
        {f.times_seen > 1 && <span className="muted">seen {f.times_seen} times</span>}
        <Evidence f={f} />
      </div>
      {f.replaces && (
        <p className="text-xs text-amber-700 dark:text-amber-300">
          Would replace: “{f.replaces}”{f.meta.reason ? ` (${f.meta.reason})` : ""}
        </p>
      )}
      <div className="flex flex-wrap gap-1.5">
        <button className="btn-primary px-3 py-1.5 text-sm" disabled={busy} onClick={() => patch({ status: "confirmed" })}>
          ✓ That's right
        </button>
        <button className="btn-secondary px-3 py-1.5 text-sm" disabled={busy} onClick={() => setEditing(true)}>
          Edit
        </button>
        <button className="btn-secondary px-3 py-1.5 text-sm" disabled={busy} onClick={() => patch({ status: "rejected" })}>
          ✕ Not accurate
        </button>
        <button className="btn-secondary px-3 py-1.5 text-sm" disabled={busy} onClick={past}>
          No longer true
        </button>
        <button className="btn-secondary px-3 py-1.5 text-sm" disabled={busy || facts.length < 2} onClick={() => setI((v) => (v + 1) % facts.length)}>
          Skip
        </button>
        {facts.filter((x) => !x.replaces).length > 1 && (
          <button className="ml-auto text-xs text-brand-700 hover:underline dark:text-brand-300" onClick={onAll}>
            They're all right
          </button>
        )}
      </div>
      <div className="h-1.5 overflow-hidden rounded bg-slate-100 dark:bg-slate-700" aria-hidden>
        <div className="h-full bg-brand-500" style={{ width: `${(100 * (Math.min(i, facts.length - 1) + 1)) / facts.length}%` }} />
      </div>
    </div>
  );
}

function FactRow({ f, categories, onChange, compact = false }: { f: Fact; categories: Record<string, string>; onChange: () => void; compact?: boolean }) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(f.text);
  const [category, setCategory] = useState(f.category);
  const [busy, setBusy] = useState(false);

  async function act(fn: () => Promise<unknown>) {
    setBusy(true);
    try {
      await fn();
      setEditing(false);
      onChange();
    } finally {
      setBusy(false);
    }
  }
  const patch = (body: object) => act(() => api.patch(`/api/knowledge/facts/${f.id}`, body));

  if (compact && !editing) {
    return (
      <li className="group flex items-start gap-2.5 py-2">
        <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${dot(f)}`} title={`${ORIGIN[f.origin]}${f.origin !== "told" ? ` · ${Math.round(f.confidence * 100)}% sure` : ""}`} aria-hidden />
        <div className="min-w-0 flex-1">
        <HoverCard content={() => <FactMeta f={f} />}>
          <p className="text-sm text-slate-900 dark:text-slate-100">
            {f.text}
            {f.meta.disputed && <span className="ml-1 text-amber-600" title="WorkStation isn't sure this is still true">⚠</span>}
          </p>
        </HoverCard>
        <span className="mt-1 flex flex-wrap gap-2 text-xs opacity-0 transition-opacity focus-within:opacity-100 group-hover:opacity-100">
          <button className="text-slate-500 hover:underline" disabled={busy} onClick={() => setEditing(true)}>
            Edit
          </button>
          <button
            className="text-slate-500 hover:underline"
            disabled={busy}
            onClick={() => {
              const ended = prompt("It was true, but isn't now. When did it end? (optional, e.g. June 2026)", "");
              if (ended !== null) patch({ status: "past", ended });
            }}
          >
            No longer true
          </button>
          <button className="text-red-600 hover:underline" disabled={busy} onClick={() => confirm("Forget this?") && act(() => api.del(`/api/knowledge/facts/${f.id}`))} aria-label={`Forget: ${f.text}`}>
            Forget
          </button>
        </span>
        </div>
      </li>
    );
  }
  return (
    <li className="py-3">
      {editing ? (
        <div className="flex flex-wrap items-center gap-2">
          <input className="input min-w-[20rem] flex-1" value={text} onChange={(e) => setText(e.target.value)} aria-label="Fact" autoFocus />
          <select className="input w-auto" value={category} onChange={(e) => setCategory(e.target.value)} aria-label="Category">
            {Object.entries(categories).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
          <button className="btn-primary px-3 py-1.5" disabled={busy || !text.trim()} onClick={() => patch({ text, category, status: f.status === "proposed" ? "confirmed" : undefined })}>
            Save
          </button>
          <button className="btn-secondary px-3 py-1.5" onClick={() => setEditing(false)}>
            Cancel
          </button>
        </div>
      ) : (
        <div className="space-y-3">
          <div className="min-w-0 flex-1">
            <p className="text-sm text-slate-900 dark:text-slate-100">
              {f.text}
              {f.subject && !f.text.toLowerCase().includes(f.subject.toLowerCase()) && <span className="muted"> · {f.subject}</span>}
            </p>
            {f.replaces && (
              <p className="mt-1 text-xs text-amber-700 dark:text-amber-300">
                Would replace: “{f.replaces}”{f.meta.reason ? ` (${f.meta.reason})` : ""}
              </p>
            )}
            {f.meta.disputed && f.status === "confirmed" && (
              <p className="mt-1 text-xs text-amber-700 dark:text-amber-300">WorkStation isn't sure this is still true: {f.meta.disputed}</p>
            )}
            {f.status === "past" && (
              <p className="mt-1 text-xs muted">
                No longer true{f.meta.ended ? `: ended ${f.meta.ended}` : f.meta.ended_at ? `, marked ${ago(f.meta.ended_at)}` : ""}
              </p>
            )}
            <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
              <span className="muted">{ORIGIN[f.origin]}</span>
              {f.status !== "confirmed" && f.origin !== "told" && <span className="muted">· {Math.round(f.confidence * 100)}% sure</span>}
              {f.times_seen > 1 && <span className="muted">· seen {f.times_seen} times</span>}
              {f.last_seen_at && <span className="muted">· {ago(f.last_seen_at)}</span>}
              <Evidence f={f} />
            </div>
          </div>
          <div className="flex flex-wrap gap-1">
            {f.status === "proposed" && (
              <button className="btn-primary px-2.5 py-1 text-xs" disabled={busy} onClick={() => patch({ status: "confirmed" })}>
                ✓ That's right
              </button>
            )}
            {f.status === "rejected" ? (
              <button className="btn-secondary px-2.5 py-1 text-xs" disabled={busy} onClick={() => patch({ status: "proposed" })}>
                Restore
              </button>
            ) : f.status === "past" ? (
              <button className="btn-secondary px-2.5 py-1 text-xs" disabled={busy} onClick={() => patch({ status: "confirmed" })} title="It's true again">
                Still true
              </button>
            ) : (
              <button className="btn-secondary px-2.5 py-1 text-xs" disabled={busy} onClick={() => setEditing(true)}>
                Edit
              </button>
            )}
            {f.status === "proposed" && (
              <button
                className="btn-secondary px-2.5 py-1 text-xs"
                disabled={busy}
                onClick={() => patch({ status: "rejected" })}
                title="Not accurate. WorkStation won't suggest it again"
              >
                ✕ Not accurate
              </button>
            )}
            {(f.status === "confirmed" || f.status === "proposed") && (
              <button
                className={`px-2.5 py-1 text-xs ${f.meta.disputed && f.status === "confirmed" ? "btn-primary" : "btn-secondary"}`}
                disabled={busy}
                onClick={() => {
                  const ended = prompt(
                    "This was true, but isn't now. WorkStation keeps it as history (for questions about past work) and won't treat it as current.\n\nWhen did it end? (optional, e.g. June 2026)",
                    "",
                  );
                  if (ended !== null) patch({ status: "past", ended });
                }}
                title="It was true, but isn't any more"
              >
                No longer true
              </button>
            )}
            {(f.status === "confirmed" || f.status === "past") && (
              <button
                className="btn-secondary px-2.5 py-1 text-xs"
                disabled={busy}
                onClick={() => confirm("Forget this?") && act(() => api.del(`/api/knowledge/facts/${f.id}`))}
                aria-label={`Forget: ${f.text}`}
              >
                Forget
              </button>
            )}
          </div>
        </div>
      )}
    </li>
  );
}

function AddFact({ categories, onAdded }: { categories: Record<string, string>; onAdded: () => void }) {
  const [text, setText] = useState("");
  const [category, setCategory] = useState("work");
  const [busy, setBusy] = useState(false);
  async function add() {
    setBusy(true);
    try {
      await api.post("/api/knowledge/facts", { text, category });
      setText("");
      onAdded();
    } finally {
      setBusy(false);
    }
  }
  return (
    <form
      className="flex flex-wrap items-center gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        if (text.trim()) add();
      }}
    >
      <input
        className="input min-w-[20rem] flex-1"
        value={text}
        onChange={(e) => setText(e.target.value)}
        placeholder="Tell WorkStation something, e.g. I'm the Copilot lead for APAC, or I don't take meetings before 9"
        aria-label="Something to remember"
      />
      <select className="input w-auto" value={category} onChange={(e) => setCategory(e.target.value)} aria-label="Category">
        {Object.entries(categories).map(([k, v]) => (
          <option key={k} value={k}>
            {v}
          </option>
        ))}
      </select>
      <button className="btn-primary" disabled={busy || !text.trim()}>
        Remember
      </button>
    </form>
  );
}

export default function AboutMePage() {
  const [polling, setPolling] = useState(false);
  const { data, error, loadedAt, reload } = useApi<Knowledge>("/api/knowledge", polling ? 5000 : 0);
  const [showRejected, setShowRejected] = useState(false);
  const [showPast, setShowPast] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const running = !!data?.status.running;
  useEffect(() => setPolling(running), [running]);

  const groups = useMemo(() => {
    const by: Record<Status, Fact[]> = { proposed: [], confirmed: [], past: [], rejected: [] };
    for (const f of data?.facts ?? []) by[f.status].push(f);
    const confirmed = new Map<string, Fact[]>();
    for (const f of by.confirmed) confirmed.set(f.category, [...(confirmed.get(f.category) ?? []), f]);
    return { ...by, confirmedByCategory: confirmed };
  }, [data]);

  if (!data) return error ? <LoadProblem error={error} reload={reload} /> : <div className="muted">Loading…</div>;
  const st = data.status;
  const cats = data.categories;

  async function learn() {
    setMsg(null);
    try {
      await api.post("/api/knowledge/learn");
      setPolling(true);
      reload();
    } catch (e) {
      setMsg((e as Error).message);
    }
  }
  async function acceptAll() {
    await api.post("/api/knowledge/accept-all");
    reload();
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="min-w-0 flex-1">
          <h1 className="text-2xl font-bold">Profile</h1>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
            What WorkStation knows about me and my work, so it can help more over time. It learns from my conversations, what I send,
            my calendar and the changes I make, then asks me to confirm. Only confirmed facts are used. Work only; it stays on this
            machine.
          </p>
        </div>
        <button className="btn-primary inline-flex items-center gap-2" onClick={learn} disabled={running || !st.enabled}>
          {running && <span className="inline-block h-3.5 w-3.5 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden />}
          {running ? "Learning…" : "Learn now"}
        </button>
      </div>

      <LoadProblem error={error} loadedAt={loadedAt} reload={reload} />
      <p className="text-xs muted" role="status">
        {!st.enabled
          ? "Learning needs a model configured."
          : st.last_run
            ? `Last learned ${ago(st.last_run)}${
                st.last_result?.error
                  ? ` (failed: ${st.last_result.error})`
                  : st.last_result?.new || st.last_result?.reinforced
                    ? `: ${st.last_result?.new ?? 0} new, ${st.last_result?.reinforced ?? 0} reinforced`
                    : ""
              }. `
            : "WorkStation hasn't learned anything yet; it starts on the next collection run. "}
        {st.learned_back_to && !st.bootstrap_done && st.bootstrap_floor && (
          <>
            Working back through history: reached {longDate(st.learned_back_to)}, going to {longDate(st.bootstrap_floor)} (a week per
            run).
          </>
        )}
        {st.bootstrap_done && "Caught up on the last 90 days; now learns once a day."}
        {msg && <span className="text-red-600 dark:text-red-400"> {msg}</span>}
      </p>

      {running && (
        <Waiting
          steps={[
            "Reading what's happened since I last learned…",
            "Looking for facts about your role, clients and how you work…",
            "Checking them against what I already know…",
            "Writing up anything new for you to check…",
          ]}
        />
      )}

      <section className="card p-5">
        <AddFact categories={cats} onAdded={reload} />
      </section>

      <section className={`card p-5 ${groups.proposed.length ? "border-l-4 border-l-amber-500" : ""}`} aria-labelledby="review-h">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 id="review-h" className="text-lg font-semibold">
            To check <span className="muted text-sm font-normal">({groups.proposed.length})</span>
          </h2>
        </div>
        <div className="mt-3">
          <ReviewCard facts={groups.proposed} categories={cats} onChange={reload} onAll={acceptAll} />
        </div>
      </section>

      <section className="space-y-4" aria-labelledby="known-h">
        <h2 id="known-h" className="text-lg font-semibold">
          What WorkStation knows <span className="muted text-sm font-normal">({groups.confirmed.length})</span>
        </h2>
        {groups.confirmed.length ? (
          <div className="columns-1 gap-4 xl:columns-2">
            {Object.keys(cats)
              .filter((c) => groups.confirmedByCategory.has(c))
              .map((c) => (
                <section key={c} className="card mb-4 break-inside-avoid px-5 py-4" aria-labelledby={`cat-${c}`}>
                  <h3 id={`cat-${c}`} className="flex justify-between text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                    <span>{cats[c]}</span>
                    <span>{groups.confirmedByCategory.get(c)!.length}</span>
                  </h3>
                  <ul className="divide-y divide-slate-100 dark:divide-slate-700/40">
                    {groups.confirmedByCategory.get(c)!.map((f) => (
                      <FactRow key={`${f.id}-${f.text}`} f={f} categories={cats} onChange={reload} compact />
                    ))}
                  </ul>
                </section>
              ))}
          </div>
        ) : (
          <EmptyState>Nothing confirmed yet. Check what WorkStation has learned above, or tell it something.</EmptyState>
        )}
      </section>

      {groups.past.length > 0 && (
        <section>
          <button className="text-sm text-brand-700 hover:underline dark:text-brand-300" onClick={() => setShowPast((v) => !v)} aria-expanded={showPast}>
            {showPast ? "Hide" : "Show"} {groups.past.length} thing{groups.past.length === 1 ? "" : "s"} that used to be true
          </button>
          {showPast && (
            <ul className="card mt-2 divide-y divide-slate-100 px-5 dark:divide-slate-700/60">
              {groups.past.map((f) => (
                <FactRow key={`${f.id}-${f.text}`} f={f} categories={cats} onChange={reload} />
              ))}
            </ul>
          )}
        </section>
      )}

      {groups.rejected.length > 0 && (
        <section>
          <button className="text-sm text-brand-700 hover:underline dark:text-brand-300" onClick={() => setShowRejected((v) => !v)} aria-expanded={showRejected}>
            {showRejected ? "Hide" : "Show"} {groups.rejected.length} thing{groups.rejected.length === 1 ? "" : "s"} that weren't accurate
          </button>
          {showRejected && (
            <ul className="card mt-2 divide-y divide-slate-100 px-5 dark:divide-slate-700/60">
              {groups.rejected.map((f) => (
                <FactRow key={f.id} f={f} categories={cats} onChange={reload} />
              ))}
            </ul>
          )}
        </section>
      )}
    </div>
  );
}
