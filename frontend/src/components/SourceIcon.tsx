import type { Source } from "../api/types";
import { SOURCE_LABEL } from "../lib/format";

const PATHS: Record<Source, JSX.Element> = {
  mail: (
    <>
      <rect x="3" y="5" width="18" height="14" rx="2" />
      <path d="m3 7 9 6 9-6" />
    </>
  ),
  chat: <path d="M4 5h16v10H9l-5 4z" />,
  engage: (
    <>
      <path d="M4 10v4h3l6 4V6L7 10z" />
      <path d="M17 9a4 4 0 0 1 0 6M19.5 6.5a7.5 7.5 0 0 1 0 11" />
    </>
  ),
  recap: (
    <>
      <path d="M6 3h9l3 3v15H6z" />
      <path d="M9 10h6M9 14h6M9 18h4" />
    </>
  ),
};

const COLOUR: Record<Source, string> = {
  mail: "text-sky-600 dark:text-sky-400",
  chat: "text-violet-600 dark:text-violet-400",
  engage: "text-teal-600 dark:text-teal-400",
  recap: "text-emerald-600 dark:text-emerald-400",
};

export default function SourceIcon({ source, className = "h-4 w-4" }: { source: Source; className?: string }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={2}
      strokeLinecap="round"
      strokeLinejoin="round"
      className={`inline-block shrink-0 ${COLOUR[source] ?? ""} ${className}`}
      role="img"
      aria-label={SOURCE_LABEL[source]}
    >
      <title>{SOURCE_LABEL[source]}</title>
      {PATHS[source]}
    </svg>
  );
}

export function SourceCounts({ counts }: { counts: Record<string, number> }) {
  const entries = Object.entries(counts);
  if (!entries.length) return <span className="muted">—</span>;
  return (
    <span className="inline-flex flex-wrap gap-x-3 gap-y-1">
      {entries.map(([s, n]) => (
        <span key={s} className="inline-flex items-center gap-1 whitespace-nowrap">
          <SourceIcon source={s as Source} className="h-3.5 w-3.5" /> {n}
        </span>
      ))}
    </span>
  );
}
