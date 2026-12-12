import type { AskRef, Evidence } from "../api/types";
import { LOCALE } from "../lib/locale";
import { useDrawer } from "./ThreadDrawer";

function when(e: Evidence): string {
  const t = e.when ?? e.ts;
  if (!t) return "";
  const d = new Date(t);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleDateString(LOCALE, { weekday: "short", day: "numeric", month: "short" });
}

/** Attribute the quote to its writer, independently of who the model says did the work. */
export function SourceQuote({ source }: { source: Evidence }) {
  const { open } = useDrawer();
  const label = source.kind === "meeting" ? "Meeting" : source.who === "You" ? "From you" : source.who ? `From ${source.who}` : "Source";
  return (
    <figure className="min-w-0 space-y-1.5 border-l-2 border-brand-400 pl-3 [overflow-wrap:anywhere]">
      {source.quote && <blockquote className="whitespace-pre-line text-sm text-slate-900 dark:text-slate-100">“{source.quote}”</blockquote>}
      <figcaption className="flex flex-wrap items-baseline gap-x-1.5 text-xs muted">
        <span>{[label, when(source)].filter(Boolean).join(" · ")}</span>
        {source.thread_key ? (
          <button type="button" className="text-left font-medium text-brand-700 hover:underline dark:text-brand-300"
            onClick={() => open(source.thread_key!)} title="Open source conversation">
            {source.title && source.title !== source.who ? source.title : "Open source"} <span aria-hidden>→</span>
          </button>
        ) : source.title && <span>{source.title}</span>}
      </figcaption>
    </figure>
  );
}

/** A model explanation and the underlying records are deliberately separate. Preserve older free-form reasons. */
export function CheckEvidence({ item }: { item: AskRef }) {
  const p = item.proposal!;
  const [first, ...rest] = p.evidence ?? [];
  const done = p.verdict === "done";
  const actor = p.reason?.match(/^([^—.!?]{1,60}) — (.+)$/) ?? p.reason?.match(/^(You) (.+)$/);
  return (
    <div className="grid min-w-0 items-center gap-4 rounded-xl border border-brand-100 bg-brand-50/60 p-4 dark:border-brand-900 dark:bg-brand-950/30 md:grid-cols-[2fr_3fr]">
      <div className="min-w-0 text-sm [overflow-wrap:anywhere]">
        <div className="mb-1.5 flex flex-wrap items-center gap-2">
          <strong className="text-brand-800 dark:text-brand-200">{done ? "Looks done" : "May no longer be needed"}</strong>
          <span className="text-xs muted">AI suggestion</span>
        </div>
        {item.check_notice?.kind === "older_prompt" && <CheckNotice notice={item.check_notice} />}
        {item.check_notice?.kind === "meeting_cancelled" && (
          <p className="mb-2 font-medium text-amber-800 dark:text-amber-200">Meeting cancelled. Check the work separately before you decide.</p>
        )}
        {actor ? <p><strong>{actor[1]}</strong> {actor[2]}</p> : <p>{p.reason}</p>}
      </div>
      {first ? (
        <div className="min-w-0 space-y-2">
          <SourceQuote source={first} />
          {rest.length > 0 && (
            <details key={item.id}>
              <summary className="cursor-pointer text-xs font-medium text-brand-700 dark:text-brand-300">
                {rest.length} more source{rest.length === 1 ? "" : "s"}
              </summary>
              <div className="mt-2 space-y-3">{rest.map((e, i) => <SourceQuote key={i} source={e} />)}</div>
            </details>
          )}
        </div>
      ) : <span className="text-sm muted">No source saved with this suggestion.</span>}
    </div>
  );
}

export function CheckNotice({ notice }: { notice: NonNullable<AskRef["check_notice"]> }) {
  if (notice.kind === "older_prompt") {
    return (
      <p className="mb-2 text-sm text-amber-900 dark:text-amber-100">
        <strong>Earlier suggestion.</strong> Review it individually or run <strong>Check what I've done</strong> again.
      </p>
    );
  }
  if (notice.kind === "invalid") {
    return (
      <div className="rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:bg-amber-900/30 dark:text-amber-100">
        <strong>Check incomplete.</strong> The AI reply was missing or unusable. This item stays open.
        Use <strong>Check what I've done</strong> to try again.
      </div>
    );
  }
  return (
    <div className="space-y-2 rounded-lg bg-slate-50 p-3 text-sm dark:bg-slate-800">
      <p><strong>Meeting cancelled. Work still open.</strong> Check whether the request was withdrawn too.</p>
      <SourceQuote source={notice.source} />
    </div>
  );
}
