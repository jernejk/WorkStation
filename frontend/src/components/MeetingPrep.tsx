import NotConnected from "./NotConnected";
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { api } from "../api/client";
import type { CalEvent, Prep, PrepSource } from "../api/types";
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
  if (src.type === "conversation" && src.key)
    return (
      <button type="button" className="ml-1 text-xs text-brand-700 hover:underline dark:text-brand-300" onClick={() => open(src.key!)}>
        {src.title ?? "conversation"}
      </button>
    );
  if (src.url)
    return (
      <a className="ml-1 text-xs text-brand-700 hover:underline dark:text-brand-300" href={src.url} target="_blank" rel="noreferrer">
        {src.name ?? src.title ?? "open"} ↗
      </a>
    );
  return <span className="ml-1 text-xs muted">({src.title ?? src.name})</span>;
}

function Block({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section>
      <h3 className="eyebrow mb-2">{title}</h3>
      {children}
    </section>
  );
}

function Brief({ p }: { p: Prep }) {
  const b = p.brief;
  return (
    <div className="space-y-6">
      {b.headline && <p className="reading text-base font-semibold text-slate-900 dark:text-white">{b.headline}</p>}
      {b.context && <p className="reading text-sm">{b.context}</p>}
      {b.before.length > 0 && (
        <Block title="Before it starts">
          <ul className="reading list-disc space-y-1 pl-5 text-sm">
            {b.before.map((x, i) => (
              <li key={i}>{x}</li>
            ))}
          </ul>
        </Block>
      )}
      {b.talking_points.length > 0 && (
        <Block title="Talking points">
          <ol className="reading list-decimal space-y-1 pl-5 text-sm">
            {b.talking_points.map((x, i) => (
              <li key={i}>{x}</li>
            ))}
          </ol>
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
      {b.people.length > 0 && (
        <Block title="Who's who">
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

type PrepState = { prep?: Prep; busy?: boolean; err?: string };

/** The meeting prep panel. Wrap the app in it; call usePrep().openPrep(event) to show one. */
export function PrepProvider({ children }: { children: ReactNode }) {
  const [event, setEvent] = useState<CalEvent | null>(null);
  // Generation can finish in the background. Reopening a meeting picks up its work or its saved brief.
  const [briefs, setBriefs] = useState<Record<string, PrepState>>({});
  const { prep, busy, err } = (event && briefs[event.id]) ?? {};
  const lookup = useRef(0);
  // Meetings that already have a saved brief, so the button can say so.
  const [index, setIndex] = useState<Record<string, string>>({});
  useEffect(() => {
    api.get<Record<string, string>>("/api/prep").then(setIndex).catch(() => {});
  }, []);
  const preparedAt = useCallback((id: string) => briefs[id]?.prep?.generated_at ?? index[id], [briefs, index]);

  const make = useCallback(async (id: string) => {
    setBriefs((all) => ({ ...all, [id]: { prep: all[id]?.prep, busy: true } }));
    try {
      const { prep } = await api.post<{ prep: Prep }>(prepPath(id));
      setBriefs((all) => ({ ...all, [id]: { prep } }));
    } catch (x) {
      setBriefs((all) => ({ ...all, [id]: { prep: all[id]?.prep, err: (x as Error).message } }));
    }
  }, []);

  const openPrep = useCallback(
    async (e: CalEvent) => {
      const request = ++lookup.current;
      const { id } = e;
      setEvent(e);
      const saved = briefs[id];
      if (saved?.err) setBriefs((all) => ({ ...all, [id]: { prep: saved.prep } }));
      if (saved?.busy || saved?.prep) return;
      try {
        const { prep } = await api.get<{ prep: Prep | null }>(prepPath(id));
        // A late cache miss mustn't start preparing a meeting that's already closed.
        if (request !== lookup.current) return;
        if (prep) setBriefs((all) => ({ ...all, [id]: { prep } }));
        else make(id);
      } catch (x) {
        if (request === lookup.current) setBriefs((all) => ({ ...all, [id]: { err: (x as Error).message } }));
      }
    },
    [briefs, make],
  );

  const close = useCallback(() => {
    lookup.current++;
    setEvent(null);
  }, []);
  useEffect(() => {
    const onKey = (k: KeyboardEvent) => k.key === "Escape" && close();
    window.addEventListener("keydown", onKey);
    return () => {
      lookup.current++;
      window.removeEventListener("keydown", onKey);
    };
  }, [close]);

  return (
    <Ctx.Provider value={{ openPrep, preparedAt }}>
      {children}
      {event && (
        <div key={event.id} className="fixed inset-0 z-40 flex justify-end" role="dialog" aria-modal="true" aria-labelledby="prep-h">
          <div className="absolute inset-0 bg-slate-900/30" onClick={close} />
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
                  <button className="btn-secondary px-3 py-1 text-sm" onClick={() => make(event.id)} disabled={busy}>
                    {busy ? "Preparing…" : "Refresh"}
                  </button>
                )}
                <button onClick={close} className="btn-secondary px-3 py-1" aria-label="Close">
                  ✕
                </button>
              </div>
            </div>
            <div className="flex-1 overflow-y-auto px-6 py-5">
              <NotConnected what="meeting recaps, Teams chats and SharePoint or OneDrive files, so the brief can't draw on new ones" className="mb-3" onLeave={close} />
              {err ? (
                <p className="text-sm text-red-600 dark:text-red-400">{err}</p>
              ) : busy && !prep ? (
                <Waiting steps={PREP_STEPS} />
              ) : prep ? (
                <>
                  {busy && <Waiting steps={PREP_STEPS} className="mb-5" />}
                  <div className={busy ? "opacity-50" : ""}>
                    <Brief p={prep} />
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
