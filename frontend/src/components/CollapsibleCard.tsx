import { useEffect, useState, type ReactNode } from "react";
import { useLocation } from "react-router-dom";

const KEY = (id: string) => `saw_section_open_${id}`;
const ALL = "saw-sections-all";

/** Open or close every CollapsibleCard (and Settings group) on the page. */
export function setAllSections(open: boolean, ids?: string[]) {
  window.dispatchEvent(new CustomEvent(ALL, { detail: { open, ids } }));
}

/** Listen for Expand all / Collapse all; returns the unsubscribe. */
export function onAllSections(cb: (open: boolean) => void): () => void {
  const handler = (e: Event) => cb(!!(e as CustomEvent).detail.open);
  window.addEventListener(ALL, handler);
  return () => window.removeEventListener(ALL, handler);
}

function Chevron({ open }: { open: boolean }) {
  return (
    <svg
      aria-hidden
      viewBox="0 0 20 20"
      className={`h-4 w-4 shrink-0 text-slate-400 transition-transform ${open ? "rotate-90" : ""}`}
      fill="currentColor"
    >
      <path d="M7.2 4.7a1 1 0 0 1 1.4 0l4.6 4.6a1 1 0 0 1 0 1.4l-4.6 4.6a1 1 0 1 1-1.4-1.4L11.1 10 7.2 6.1a1 1 0 0 1 0-1.4z" />
    </svg>
  );
}

/**
 * A card whose body folds away. Open/closed is remembered per id; a link to #id opens it.
 * `summary` shows only while closed (one line: the state at a glance); `subtitle` always shows;
 * `action` (e.g. a button) stays usable either way.
 */
export default function CollapsibleCard({
  id,
  title,
  icon,
  subtitle,
  summary,
  action,
  defaultOpen = false,
  children,
}: {
  id: string;
  title: string;
  icon?: ReactNode;
  subtitle?: ReactNode;
  summary?: ReactNode;
  action?: ReactNode;
  defaultOpen?: boolean;
  children: ReactNode;
}) {
  const { hash, search } = useLocation();
  const add = new URLSearchParams(search).get("add");
  const adding = (id === "topics" && add === "topic") || (id === "clients" && add === "client");
  const [open, setOpenState] = useState(() => {
    if (window.location.hash === `#${id}` || adding) return true;
    const saved = localStorage.getItem(KEY(id));
    return saved === null ? defaultOpen : saved === "1";
  });
  const setOpen = (v: boolean) => {
    localStorage.setItem(KEY(id), v ? "1" : "0");
    setOpenState(v);
  };

  useEffect(() => {
    const onHash = () => window.location.hash === `#${id}` && setOpen(true);
    const onAll = (e: Event) => {
      const { open, ids } = (e as CustomEvent<{ open: boolean; ids?: string[] }>).detail;
      if (!ids || ids.includes(id)) setOpen(open);
    };
    window.addEventListener("hashchange", onHash);
    window.addEventListener(ALL, onAll);
    return () => {
      window.removeEventListener("hashchange", onHash);
      window.removeEventListener(ALL, onAll);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  useEffect(() => {
    if (hash === `#${id}` || adding) setOpen(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hash, id, adding]);

  return (
    <section className="card h-full scroll-mt-4" id={id} aria-labelledby={`${id}-h`}>
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2 p-6">
        <div className="min-w-0 flex-1">
          <h3
            id={`${id}-h`}
            className="text-sm font-semibold text-slate-700 dark:text-slate-200"
          >
            <button
              type="button"
              className="inline-flex items-center gap-2 text-left hover:text-brand-700 dark:hover:text-brand-300"
              onClick={() => setOpen(!open)}
              aria-expanded={open}
              aria-controls={`${id}-body`}
            >
              <Chevron open={open} />
              {icon}
              {title}
            </button>
          </h3>
          {subtitle && (
            <div className="mt-1 pl-6 text-sm muted">{subtitle}</div>
          )}
          {!open && summary && (
            <div className="mt-1 pl-6 text-sm text-slate-600 dark:text-slate-300">
              {summary}
            </div>
          )}
        </div>
        {action && (
          <div className="flex shrink-0 flex-wrap gap-2">{action}</div>
        )}
      </div>
      {open && (
        <div id={`${id}-body`} className="-mt-3 px-6 pb-6">
          {children}
        </div>
      )}
    </section>
  );
}
