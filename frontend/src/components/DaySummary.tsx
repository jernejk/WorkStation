import { useEffect, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { CalEvent } from "../api/types";
import { ago, day, time } from "../lib/format";
import { usePrep } from "./MeetingPrep";
import SourceIcon from "./SourceIcon";
import type { Source } from "../api/types";
import { useDrawer } from "./ThreadDrawer";
import Waiting from "./Waiting";

type Kind = "start" | "wrap";
type ThreadRef = { ref: string; key: string; title: string | null; source: string; status: string; summary: string | null; last_ts: string | null };
type Meeting = {
  ref: string;
  id: string;
  subject: string | null;
  start: string;
  end: string;
  organised_by_me: boolean;
  organizer: string | null;
  people: number;
  external: string[];
  agenda: string | null;
  flags: string[];
  latest: ThreadRef | null;
};
type StartFacts = { date: string; meetings: Meeting[]; needs_me: ThreadRef[] };
type WrapFacts = {
  date: string;
  came_in: ThreadRef[];
  promised: { ref: string; text: string; thread: string; title: string | null }[];
  tasks: { ref: string; id: string; title: string; due: string | null }[];
  tomorrow_meetings: { id: string; subject: string | null; start: string }[];
};
type StartSummary = { headline: string; first: { ref: string; why: string | null } | null; meetings: Record<string, string>; needs_me: Record<string, string> };
type WrapSummary = {
  achieved?: string;
  headline: string;
  action: string[];
  later: string[];
  ignore: string[];
  tomorrow: { ref: string; why: string | null }[];
};
type DayOut = { kind: Kind; date: string; generated_at: string; model: boolean; facts: StartFacts | WrapFacts; summary: StartSummary | WrapSummary };

const STEPS: Record<Kind, string[]> = {
  start: ["Going through today's meetings…", "Finding the latest with each meeting's people…", "Checking what's waiting on you…", "Writing your start of day…"],
  wrap: ["Gathering what came in today…", "Finding what you promised…", "Sorting what needs you from what can wait…", "Lining up tomorrow…"],
};
const TITLE: Record<Kind, string> = { start: "Start my day", wrap: "Wrap up my day" };
const FLAG_STYLE: Record<string, string> = {
  "external, needs prep": "bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-200",
  "back to back": "bg-slate-200 text-slate-700 dark:bg-slate-700 dark:text-slate-200",
  "no agenda": "bg-slate-200 text-slate-700 dark:bg-slate-700 dark:text-slate-200",
};

function Conv({ t, note }: { t: ThreadRef; note?: string }) {
  const { open } = useDrawer();
  return (
    <li className="flex min-w-0 gap-2 text-sm">
      <SourceIcon source={t.source as Source} className="mt-0.5 h-4 w-4" />
      <div className="min-w-0">
        <button type="button" className="text-left font-medium text-brand-700 hover:underline dark:text-brand-300" onClick={() => open(t.key)}>
          {t.title || "Conversation"}
        </button>
        {note ? <p className="reading muted">{note}</p> : t.summary ? <p className="reading muted line-clamp-2">{t.summary}</p> : null}
      </div>
    </li>
  );
}

/** A list folded away to one line until opened, with how many are in it. */
function Fold({ title, count, children }: { title: string; count: number; children: ReactNode }) {
  return (
    <details className="group rounded-lg border border-slate-200 dark:border-slate-700">
      <summary className="flex cursor-pointer list-none items-center gap-2 px-3 py-2 text-sm hover:bg-slate-50 dark:hover:bg-slate-800/60">
        <span className="text-slate-400 transition-transform group-open:rotate-90" aria-hidden>
          ▸
        </span>
        <span className="font-medium">{title}</span>
        <span className="rounded-full bg-slate-200 px-1.5 text-xs font-semibold tabular-nums text-slate-700 dark:bg-slate-600 dark:text-slate-100">
          {count}
        </span>
      </summary>
      <div className="px-3 pb-3 pt-1">{count ? children : <p className="text-sm muted">Nothing.</p>}</div>
    </details>
  );
}

function Section({ title, children, empty }: { title: string; children: ReactNode; empty?: string }) {
  const has = Array.isArray(children) ? children.length > 0 : !!children;
  if (!has && !empty) return null;
  return (
    <section>
      <h3 className="eyebrow mb-2">{title}</h3>
      {has ? children : <p className="text-sm muted">{empty}</p>}
    </section>
  );
}

function Start({ f, s, agenda }: { f: StartFacts; s: StartSummary; agenda: CalEvent[] }) {
  const { openPrep } = usePrep();
  const first = f.meetings.find((m) => m.ref === s.first?.ref);
  const prep = (id: string) => {
    const e = agenda.find((x) => x.id === id);
    return e ? (
      <button type="button" className="text-xs text-brand-700 hover:underline dark:text-brand-300" onClick={() => openPrep(e)}>
        Prep
      </button>
    ) : null;
  };
  return (
    <div className="space-y-5">
      {first && (
        <div className="rounded-lg border-l-4 border-amber-400 bg-amber-50 p-3 text-sm dark:bg-amber-950/30">
          <div className="eyebrow mb-1 text-amber-700 dark:text-amber-300">Prepare for this one first</div>
          <div className="font-semibold">
            {time(first.start)} {first.subject} {prep(first.id)}
          </div>
          {s.first?.why && <p className="reading mt-0.5">{s.first.why}</p>}
        </div>
      )}
      <Section title={`Meetings (${f.meetings.length})`} empty="No meetings with other people today.">
        {f.meetings.length > 0 && (
          <ul className="space-y-3">
            {f.meetings.map((m) => (
              <li key={m.ref} className="text-sm">
                <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
                  <span className="w-36 shrink-0 whitespace-nowrap tabular-nums muted">
                    {time(m.start)}–{time(m.end)}
                  </span>
                  <span className="font-medium">{m.subject}</span>
                  <span className="text-xs muted">
                    {m.organised_by_me ? "you organised" : m.organizer ? `from ${m.organizer}` : ""} · {m.people} {m.people === 1 ? "other" : "others"}
                  </span>
                  {m.flags.map((fl) => (
                    <span key={fl} className={`rounded px-1.5 py-0.5 text-[11px] font-medium ${FLAG_STYLE[fl] ?? ""}`}>
                      {fl}
                    </span>
                  ))}
                  {prep(m.id)}
                </div>
                <div className="space-y-0.5 pl-0 sm:pl-[9.5rem]">
                  {s.meetings[m.ref] && <p className="reading">{s.meetings[m.ref]}</p>}
                  {m.external.length > 0 && <p className="text-xs muted">Outside: {m.external.join(", ")}</p>}
                  {m.latest && (
                    <p className="text-xs muted">
                      Latest with them: <LatestLink t={m.latest} /> {m.latest.last_ts && `· ${ago(m.latest.last_ts)}`}
                    </p>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
      </Section>
      <Section title="Waiting on you" empty="Nothing's waiting on you.">
        {f.needs_me.length > 0 && (
          <ul className="space-y-2">
            {f.needs_me.map((t) => (
              <Conv key={t.ref} t={t} note={s.needs_me[t.ref]} />
            ))}
          </ul>
        )}
      </Section>
    </div>
  );
}

function LatestLink({ t }: { t: ThreadRef }) {
  const { open } = useDrawer();
  return (
    <button type="button" className="text-brand-700 hover:underline dark:text-brand-300" onClick={() => open(t.key)}>
      {t.title || "conversation"}
    </button>
  );
}

function Wrap({ f, s }: { f: WrapFacts; s: WrapSummary }) {
  const byRef = Object.fromEntries(f.came_in.map((t) => [t.ref, t]));
  const list = (refs: string[]) => refs.map((r) => byRef[r]).filter(Boolean);
  const label = (ref: string) => {
    const c = byRef[ref];
    if (c) return <LatestLink t={c} />;
    const p = f.promised.find((x) => x.ref === ref);
    if (p) return <span>{p.text} <span className="muted">(your promise, in {p.title})</span></span>;
    const t = f.tasks.find((x) => x.ref === ref);
    return t ? <span>{t.title} <span className="muted">(task{t.due ? `, due ${day(t.due)}` : ""})</span></span> : null;
  };
  return (
    <div className="space-y-5">
      <Section title="First thing tomorrow" empty="Nothing carried over.">
        {s.tomorrow.length > 0 && (
          <ol className="list-decimal space-y-1 pl-5 text-sm">
            {s.tomorrow.map((x) => (
              <li key={x.ref}>
                {label(x.ref)}
                {x.why && <span className="muted"> · {x.why}</span>}
              </li>
            ))}
          </ol>
        )}
      </Section>
      {f.tomorrow_meetings.length > 0 && (
        <p className="text-sm muted">
          Tomorrow starts with {f.tomorrow_meetings.map((m) => `${time(m.start)} ${m.subject}`).join(", ")}.
        </p>
      )}
      <div className="space-y-2">
        <h3 className="eyebrow">Everything from today</h3>
        <Fold title="Still needs you" count={s.action.length}>
          <ul className="space-y-2">{list(s.action).map((t) => <Conv key={t.ref} t={t} />)}</ul>
        </Fold>
        <Fold title="Can wait" count={s.later.length}>
          <ul className="space-y-2">{list(s.later).map((t) => <Conv key={t.ref} t={t} />)}</ul>
        </Fold>
        <Fold title="Can ignore" count={s.ignore.length}>
          <ul className="space-y-2">{list(s.ignore).map((t) => <Conv key={t.ref} t={t} />)}</ul>
        </Fold>
        {f.promised.length > 0 && (
          <Fold title="You said you'd" count={f.promised.length}>
            <ul className="list-disc space-y-1 pl-5 text-sm">
              {f.promised.map((p) => (
                <li key={p.ref}>
                  {p.text} <span className="muted">({p.title})</span>
                </li>
              ))}
            </ul>
          </Fold>
        )}
      </div>
    </div>
  );
}

/** The two buttons for Today's header (#122). */
export function DayButtons({ onOpen }: { onOpen: (k: Kind) => void }) {
  return (
    <>
      <button type="button" className="btn-secondary px-2.5 py-1 text-xs" onClick={() => onOpen("start")} title="Today's meetings, what to prepare first, and what's waiting on you">
        ☀️ Start my day
      </button>
      <button type="button" className="btn-secondary px-2.5 py-1 text-xs" onClick={() => onOpen("wrap")} title="What came in today, what still needs you, and what to do first tomorrow">
        🌙 Wrap up my day
      </button>
    </>
  );
}

/**
 * Start my day / Wrap up my day (#122): a summary on Today, built from what WorkStation has (and written up by the
 * AI model when there is one). Nothing is sent. Today's is kept until asked again.
 */
export default function DaySummary({ kind, agenda, onClose }: { kind: Kind; agenda: CalEvent[]; onClose: () => void }) {
  const [out, setOut] = useState<DayOut | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [looksDone, setLooksDone] = useState(0);

  const make = async () => {
    setBusy(true);
    setErr(null);
    try {
      const r = await api.post<{ summary: DayOut; looks_done?: number }>(`/api/day/${kind}`);
      setOut(r.summary);
      setLooksDone(r.looks_done ?? 0);
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  useEffect(() => {
    let live = true;
    setOut(null);
    api
      .get<{ summary: DayOut | null; looks_done?: number }>(`/api/day/${kind}`)
      .then((r) => {
        if (!live) return;
        setLooksDone(r.looks_done ?? 0);
        if (r.summary) setOut(r.summary);
        else make();
      })
      .catch((e) => live && setErr((e as Error).message));
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [kind]);

  return (
    <section className="card space-y-4 p-5" aria-label={TITLE[kind]}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <h2 className="text-lg font-semibold">
          {kind === "start" ? "☀️" : "🌙"} {TITLE[kind]}
        </h2>
        <div className="flex items-center gap-2 text-xs">
          {out && !busy && (
            <span className="muted" title={out.model ? "Written up by your AI model" : "Without the AI model: the lists only"}>
              {ago(out.generated_at)}
            </span>
          )}
          <button type="button" className="btn-secondary px-2.5 py-1 text-xs" disabled={busy} onClick={make} title="Make it again from the latest">
            Refresh
          </button>
          <button type="button" className="btn-secondary px-2.5 py-1 text-xs" onClick={onClose} aria-label="Close" title="Close">
            ✕
          </button>
        </div>
      </div>
      {out && !busy && (
        <div className="space-y-1.5 leading-relaxed">
          {"achieved" in out.summary && out.summary.achieved && (
            <p className="text-base">
              <span aria-hidden>✅ </span>
              {out.summary.achieved}
            </p>
          )}
          <p className={"achieved" in out.summary && out.summary.achieved ? "text-sm text-slate-600 dark:text-slate-300" : "text-base"}>
            {out.summary.headline}
          </p>
        </div>
      )}
      {busy && <Waiting steps={STEPS[kind]} />}
      {err && <p className="text-sm text-red-600 dark:text-red-400">Couldn't make it: {err}</p>}
      {out && !busy &&
        (out.kind === "start" ? (
          <Start f={out.facts as StartFacts} s={out.summary as StartSummary} agenda={agenda} />
        ) : (
          <Wrap f={out.facts as WrapFacts} s={out.summary as WrapSummary} />
        ))}
      {out && !busy && kind === "wrap" && looksDone > 0 && (
        <p className="text-sm">
          <Link to="/asks?review=1" className="text-brand-700 hover:underline dark:text-brand-300" title="Items the later messages suggest are finished. Nothing changes until you say so.">
            {looksDone} thing{looksDone === 1 ? "" : "s"} look{looksDone === 1 ? "s" : ""} done; review them
          </Link>
        </p>
      )}
      {out && !busy && !out.model && (
        <p className="text-xs muted">No AI model is set up, so this is the lists only. Add one in Settings → AI model for a written summary.</p>
      )}
    </section>
  );
}
