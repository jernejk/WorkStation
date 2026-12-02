import Markdown, { Inline } from "./Markdown";
import { releaseNotes, type ReleaseCard } from "../lib/releaseNotes";

function NoteCard({ note }: { note: ReleaseCard }) {
  const longSummary = note.summary.length > 180;
  const expandable = Boolean(note.detail) || longSummary;
  const heading = <span className="block font-semibold text-slate-900 dark:text-slate-100">{note.title}</span>;
  const summary = note.summary && (
    <span className={`mt-1 text-slate-600 dark:text-slate-300 ${longSummary ? "line-clamp-2 group-open:line-clamp-none" : "block"}`}>
      <Inline text={note.summary} />
    </span>
  );
  if (!expandable) {
    return <article className="card min-w-0 p-4">{heading}{summary}</article>;
  }
  return (
    <details className="group card min-w-0">
      <summary className="cursor-pointer list-none rounded-xl p-4 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500 [&::-webkit-details-marker]:hidden">
        {heading}
        {summary}
        <span className="mt-2 flex items-center gap-1 text-xs font-medium text-brand-700 dark:text-brand-300">
          <span aria-hidden="true" className="inline-block group-open:rotate-90">&#8250;</span>
          <span className="group-open:hidden">Read more</span>
          <span className="hidden group-open:inline">Show less</span>
        </span>
      </summary>
      {note.detail && (
        <div className="border-t border-slate-200 px-4 py-3 dark:border-slate-700">
          <Markdown text={note.detail} />
        </div>
      )}
    </details>
  );
}

/** Shared by the update preview, changelog and post-update welcome. */
export default function ReleaseNotes({ text }: { text: string }) {
  return (
    <div className="space-y-4 text-sm leading-relaxed">
      {releaseNotes(text).map((block, i) => {
        if (block.kind === "heading") {
          const Heading = block.level === 2 ? "h3" : "h4";
          return <Heading key={i} className="font-semibold text-slate-700 dark:text-slate-200"><Inline text={block.title} /></Heading>;
        }
        if (block.kind === "markdown") return <Markdown key={i} text={block.text} />;
        return (
          <div key={i} className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,18rem),1fr))] items-start gap-3">
            {block.items.map((note, j) => <NoteCard key={`${j}:${note.title}`} note={note} />)}
          </div>
        );
      })}
    </div>
  );
}
