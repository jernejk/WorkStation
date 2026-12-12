import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { CalEvent, Prep, PrepPoint, PrepSource } from "../api/types";
import { ago, dateTime } from "../lib/format";
import { useDrawer } from "./ThreadDrawer";
import Waiting from "./Waiting";

// What a brief is built from, in the order it's done (api/prep: invitation, attendees, series, topic, documents).
const PREP_STEPS = [
  "Reading the invitation…",
  "Catching up on recent conversations with each attendee…",
  "Checking earlier meetings in the series…",
  "Going through the topic's open loops and decisions…",
  "Finding the documents and notes to have open…",
  "Writing your brief…",
];

const Ctx = createContext<{ openPrep: (e: CalEvent) => void; preparedAt: (id: string) => string | undefined }>({
  openPrep: () => {},
  preparedAt: () => undefined,
});
export const usePrep = () => useContext(Ctx);

const prepPath = (id: string) => `/api/events/${encodeURIComponent(id)}/prep`;

function Ref({ id, src }: { id: string | null; src?: PrepSource }) {
  const { open } = useDrawer();
  if (!id || !src) return null;
  const label = src.type === "meeting" && src.start
    ? `${src.title || "Meeting"} · ${dateTime(src.start)}`
    : src.name || src.title;
  if ((src.type === "conversation" || src.type === "meeting") && src.key)
    return (
      <button type="button" className="ml-1 text-xs text-brand-700 hover:underline dark:text-brand-300" onClick={() => open(src.key!)}>
        {label || "Open conversation"}
      </button>
    );
  if (src.url)
    return (
      <a className="ml-1 text-xs text-brand-700 hover:underline dark:text-brand-300" href={src.url} target="_blank" rel="noreferrer">
        {label || "Open source"} ↗
      </a>
    );
  return <span className="ml-1 text-xs muted">({label})</span>;
}

function Point({ point, sources }: { point: PrepPoint; sources: Prep["sources"] }) {
  const { text, ref } = typeof point === "string" ? { text: point, ref: null } : point;
  const src = ref ? sources[ref] : undefined;
  const linked = src && ((["conversation", "meeting"].includes(src.type) && src.key) ||
    (["file", "note", "meeting"].includes(src.type) && src.url));
  return (
    <li>
      {text}{" "}
      {linked ? <Ref id={ref} src={src} /> : (
        <span className="rounded bg-slate-100 px-1.5 py-0.5 text-xs muted dark:bg-slate-700">Suggestion</span>
      )}
    </li>
  );
}

function Block({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section>
      <h3 className="eyebrow mb-2">{title}</h3>
      {children}
    </section>
  );
}

function Brief({ p, close }: { p: Prep; close: () => void }) {
  const b = p.brief;
  return (
    <div className="space-y-6 [overflow-wrap:anywhere]">
      {p.model === false && (
        <div className="rounded-lg bg-slate-50 p-3 text-sm dark:bg-slate-700/50">
          <strong>Plain brief</strong>
          <p>Add a model in <Link className="font-medium text-brand-700 underline dark:text-brand-300" to="/settings#model" onClick={close}>Settings</Link> for a summary and suggested talking points.</p>
        </div>
      )}
      {b.headline && <p className="reading text-base font-semibold text-slate-900 dark:text-white">{b.headline}</p>}
      {p.model === false ? (
        <Block title="Invitation">
          {b.context && <p className="reading text-sm">{b.context}</p>}
          {b.invitation && <a href={b.invitation} target="_blank" rel="noreferrer" className="text-xs text-brand-700 hover:underline dark:text-brand-300">Open invitation ↗</a>}
          {!b.context && !b.invitation && <p className="text-sm muted">No agenda saved.</p>}
        </Block>
      ) : b.context && <p className="reading text-sm">{b.context}</p>}
      {b.before.length > 0 && (
        <Block title="Before it starts">
          <ul className="reading list-disc space-y-1 pl-5 text-sm">
            {b.before.map((x, i) => <Point key={i} point={x} sources={p.sources} />)}
          </ul>
        </Block>
      )}
      {b.talking_points.length > 0 && (
        <Block title="Talking points">
          <ol className="reading list-decimal space-y-1 pl-5 text-sm">
            {b.talking_points.map((x, i) => <Point key={i} point={x} sources={p.sources} />)}
          </ol>
        </Block>
      )}
      {b.people.length > 0 && (
        <Block title={p.model === false ? "Who’s invited" : "Who's who"}>
          <ul className="divide-y divide-slate-100 text-sm dark:divide-slate-700/60">
            {b.people.map((x, i) => (
              <li key={i} className="py-2">
                <div>
                  <span className="font-medium">{x.name}</span>
                  {x.new && <span className="ml-2 rounded bg-amber-100 px-1.5 py-0.5 text-xs text-amber-800 dark:bg-amber-900/40 dark:text-amber-300">new to you</span>}
                  {x.role && <span className="muted"> · {x.role}</span>}
                </div>
                {x.note && <div className="reading mt-0.5 text-slate-600 dark:text-slate-300">{x.note}</div>}
              </li>
            ))}
          </ul>
        </Block>
      )}
      {b.open_loops.length > 0 && (
        <Block title="Open loops">
          <ul className="space-y-2 text-sm">
            {b.open_loops.map((o, i) => (
              <li key={i} className="reading">
                <span className="mr-2 rounded bg-slate-100 px-1.5 py-0.5 text-xs font-medium text-slate-700 dark:bg-slate-700 dark:text-slate-200">
                  {o.owner || "?"}
                </span>
                {o.text}
                <Ref id={o.ref} src={o.ref ? p.sources[o.ref] : undefined} />
              </li>
            ))}
          </ul>
        </Block>
      )}
      {!!b.earlier?.length && (
        <Block title="Earlier meetings">
          <ul className="space-y-2 text-sm">
            {b.earlier.map(({ ref, summary }) => {
              const src = p.sources[ref];
              return (
                <li key={ref} className="reading">
                  <Ref id={ref} src={src} />
                  {summary && <p className="muted">{summary}</p>}
                </li>
              );
            })}
          </ul>
        </Block>
      )}
      {b.watch_outs.length > 0 && (
        <Block title="Watch out for">
          <ul className="reading list-disc space-y-1 pl-5 text-sm text-amber-800 dark:text-amber-300">
            {b.watch_outs.map((x, i) => (
              <li key={i}>{x}</li>
            ))}
          </ul>
        </Block>
      )}
      {b.documents.length > 0 && (
        <Block title="Have these open">
          <ul className="space-y-1.5 text-sm">
            {b.documents.map((d, i) => {
              const src = p.sources[d.ref];
              return (
                <li key={i} className="reading">
                  {src?.url ? (
                    <a href={src.url} target="_blank" rel="noreferrer" className="font-medium text-brand-700 hover:underline dark:text-brand-300">
                      {src.name ?? src.title} ↗
                    </a>
                  ) : (
                    <span className="font-medium">{src?.name ?? src?.title}</span>
                  )}
                  {d.why && <span className="muted"> · {d.why}</span>}
                </li>
              );
            })}
          </ul>
        </Block>
      )}
      <p className="text-xs muted">
        Saved {ago(p.generated_at)}; it stays until you press Refresh. Built from {p.counts.conversation ?? 0} conversations, {p.counts.file ?? 0} documents,{" "}
        {p.counts.note ?? 0} notes and {p.counts.meeting ?? 0} earlier meetings. Check anything important at the source.
      </p>
    </div>
  );
}

/** The meeting prep panel. Wrap the app in it; call usePrep().openPrep(event) to show one. */
export function PrepProvider({ children }: { children: ReactNode }) {
  const [event, setEvent] = useState<CalEvent | null>(null);
  const [prep, setPrep] = useState<Prep | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  // Meetings that already have a saved brief, so the button can say so.
  const [index, setIndex] = useState<Record<string, string>>({});
  useEffect(() => {
    api.get<Record<string, string>>("/api/prep").then(setIndex).catch(() => {});
  }, []);
  const preparedAt = useCallback((id: string) => index[id], [index]);

  const make = useCallback(async (e: CalEvent) => {
    setBusy(true);
    setErr(null);
    try {
      const r = await api.post<{ prep: Prep }>(prepPath(e.id));
      setPrep(r.prep);
      setIndex((x) => ({ ...x, [e.id]: r.prep.generated_at }));
    } catch (x) {
      setErr((x as Error).message);
    } finally {
      setBusy(false);
    }
  }, []);

  const openPrep = useCallback(
    async (e: CalEvent) => {
      setEvent(e);
      setPrep(null);
      setErr(null);
      try {
        const r = await api.get<{ prep: Prep | null }>(prepPath(e.id));
        if (r.prep) setPrep(r.prep);
        else make(e);
      } catch (x) {
        setErr((x as Error).message);
      }
    },
    [make],
  );

  useEffect(() => {
    const onKey = (k: KeyboardEvent) => k.key === "Escape" && setEvent(null);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <Ctx.Provider value={{ openPrep, preparedAt }}>
      {children}
      {event && (
        <div className="fixed inset-0 z-40 flex justify-end" role="dialog" aria-modal="true" aria-labelledby="prep-h">
          <div className="absolute inset-0 bg-slate-900/30" onClick={() => setEvent(null)} />
          <div className="relative flex h-full w-full max-w-2xl flex-col overflow-hidden bg-white shadow-xl dark:bg-slate-800">
            <div className="flex items-start justify-between gap-4 border-b border-slate-200 px-6 py-4 dark:border-slate-700">
              <div className="min-w-0">
                <div className="eyebrow">Meeting prep · {dateTime(event.start)}</div>
                <h2 id="prep-h" className="mt-1 text-lg font-bold leading-snug">
                  {event.subject}
                </h2>
              </div>
              <div className="flex shrink-0 gap-2">
                {prep && (
                  <button className="btn-secondary px-3 py-1 text-sm" onClick={() => make(event)} disabled={busy}>
                    {busy ? "Preparing…" : "Refresh"}
                  </button>
                )}
                <button onClick={() => setEvent(null)} className="btn-secondary px-3 py-1" aria-label="Close">
                  ✕
                </button>
              </div>
            </div>
            <div className="flex-1 overflow-y-auto px-6 py-5">
              {err ? (
                <p className="text-sm text-red-600 dark:text-red-400">{err}</p>
              ) : busy && !prep ? (
                <Waiting steps={PREP_STEPS} />
              ) : prep ? (
                <>
                  {busy && <Waiting steps={PREP_STEPS} className="mb-5" />}
                  <div className={busy ? "opacity-50" : ""}>
                    <Brief p={prep} close={() => setEvent(null)} />
                  </div>
                </>
              ) : null}
            </div>
          </div>
        </div>
      )}
    </Ctx.Provider>
  );
}
