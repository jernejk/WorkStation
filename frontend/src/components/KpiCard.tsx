import type { ReactNode } from "react";
import { Link } from "react-router-dom";

const BASE =
  "relative flex flex-col justify-start overflow-hidden rounded-xl border bg-gradient-to-br from-white to-slate-50 p-5 text-left shadow-sm dark:from-slate-800 dark:to-slate-900/60";
const ACTION =
  "transition-shadow hover:shadow-md focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-500";

/** A big number. Pass `to` (link) or `onClick` to make it take you to the detail. */
export default function KpiCard({
  label,
  value,
  hint,
  to,
  onClick,
  attention = false,
  extra,
}: {
  label: string;
  value: string | number;
  hint?: ReactNode;
  to?: string;
  onClick?: () => void;
  /** Highlight when the number wants doing something about. */
  attention?: boolean;
  /** A small visual beside the number, e.g. a progress strip. */
  extra?: ReactNode;
}) {
  const border = attention
    ? "border-amber-300 border-l-4 border-l-amber-500 dark:border-amber-700 dark:border-l-amber-400"
    : "border-slate-200 dark:border-slate-700";
  const body = (
    <>
      <div className="pointer-events-none absolute -right-16 -top-16 h-40 w-40 bg-[radial-gradient(circle,rgba(59,110,245,0.08),transparent_70%)]" />
      <div className="text-sm font-medium text-slate-500 dark:text-slate-400">{label}</div>
      <div className="mt-2 flex items-center gap-3">
        <div className="shrink-0 text-3xl font-bold tabular-nums text-slate-900 dark:text-white">{value}</div>
        {extra && <div className="min-w-0 flex-1">{extra}</div>}
      </div>
      {hint && <div className="mt-1 text-xs text-slate-500 dark:text-slate-400">{hint}</div>}
    </>
  );
  if (to)
    return (
      <Link to={to} className={`${BASE} ${border} ${ACTION}`}>
        {body}
      </Link>
    );
  if (onClick)
    return (
      <button type="button" onClick={onClick} className={`${BASE} ${border} ${ACTION} w-full`}>
        {body}
      </button>
    );
  return <div className={`${BASE} ${border}`}>{body}</div>;
}
