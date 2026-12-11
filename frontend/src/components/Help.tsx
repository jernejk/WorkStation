import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Link, useLocation } from "react-router-dom";
import { api } from "../api/client";
import { HELP, helpFor, type HelpChange, type HelpEntry } from "../lib/help";

type Intros = { since: string | null; seen: Record<string, string>; current: string };
let intros: Promise<Intros | null> | null = null; // fetched once; kept up to date as pages are explained

const vkey = (v: string) => v.split(".").map((x) => parseInt(x, 10) || 0);
function newer(a: string, b: string): boolean {
  const x = vkey(a), y = vkey(b);
  for (let i = 0; i < Math.max(x.length, y.length); i++) if ((x[i] ?? 0) !== (y[i] ?? 0)) return (x[i] ?? 0) > (y[i] ?? 0);
  return false;
}

/** #111: what to say on its own when this page opens: an intro the first time, or what's changed since it was
 *  last explained (null: nothing, so it stays closed). */
function toTell(h: HelpEntry, it: Intros): { intro: boolean; news: HelpChange[] } | null {
  const at = it.seen[h.path] ?? it.since;
  if (!at) return { intro: true, news: [] };
  const news = (h.changes ?? []).filter((c) => newer(c.version, at) && !newer(c.version, it.current));
  return news.length ? { intro: false, news } : null;
}

function Body({ h }: { h: HelpEntry }) {
  return (
    <>
      <p className="text-sm">{h.what}</p>
      <ul className="mt-2 list-disc space-y-1 pl-5 text-sm">
        {h.how.map((x) => (
          <li key={x}>{x}</li>
        ))}
      </ul>
    </>
  );
}

/** The ? after each page's title: what this page is and how to use it. It finds the page's first heading itself,
 *  so pages don't each need to include it. */
export function PageHelp() {
  const { pathname } = useLocation();
  const [open, setOpen] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  const [slot, setSlot] = useState<HTMLElement | null>(null);
  const [pos, setPos] = useState<{ top: number; left: number } | null>(null);
  const [tell, setTell] = useState<{ intro: boolean; news: HelpChange[] } | null>(null);
  const h = helpFor(pathname);
  useEffect(() => {
    setOpen(false);
    setTell(null);
  }, [pathname]);
  useEffect(() => {
    const main = document.querySelector("main");
    if (!main || !h) return;
    let el: HTMLElement | null = null;
    // Pages render their heading after loading, and may re-render it, so keep watching.
    const attach = () => {
      const h1 = main.querySelector("h1");
      if (!h1 || (el && h1.contains(el))) return;
      el?.remove();
      el = document.createElement("span");
      el.className = "relative ml-11 inline-flex align-middle";
      el.style.top = "-0.12em"; // align with the title's letters, not its baseline
      h1.appendChild(el);
      setSlot(el);
    };
    attach();
    const mo = new MutationObserver(attach);
    mo.observe(main, { childList: true, subtree: true });
    return () => {
      mo.disconnect();
      el?.remove();
      setSlot(null);
    };
  }, [pathname, h]);
  // Opens by itself once the ? is in place, unless What's new is showing (it opens on the next page instead).
  useEffect(() => {
    if (!h || !slot) return;
    let live = true;
    intros ??= api.get<Intros>("/api/intros").catch(() => null);
    intros.then((it) => {
      const t = it && toTell(h, it);
      if (!live || !t || document.querySelector('[aria-labelledby="whatsnew-title"]')) return;
      const r = slot.getBoundingClientRect();
      setPos({ top: r.bottom + 8, left: Math.max(8, Math.min(r.left, window.innerWidth - 400)) });
      setTell(t);
      setOpen(true);
      intros = api.post<Intros>("/api/intros", { path: h.path }).catch(() => null); // once, even if they just move on
    });
    return () => {
      live = false;
    };
  }, [h, slot]);
  if (!h || !slot) return null;
  const place = (el: HTMLElement) => {
    const r = el.getBoundingClientRect();
    setPos({ top: r.bottom + 8, left: Math.max(8, Math.min(r.left, window.innerWidth - 400)) });
  };
  const close = () => {
    setOpen(false);
    setTell(null);
  };
  const toggle = (e: React.MouseEvent<HTMLButtonElement>) => {
    place(e.currentTarget);
    if (open) close();
    else setOpen(true);
  };
  return createPortal(
    <>
      <button
        ref={trigger}
        type="button"
        aria-label={`Help: ${h.title}`}
        aria-expanded={open}
        onClick={toggle}
        className="h-6 w-6 rounded-full border border-slate-300 bg-white text-xs font-bold text-slate-500 hover:border-brand-500 hover:text-brand-700 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-300"
      >
        ?
      </button>
      {open && pos && (
        <div
          role="dialog"
          onKeyDown={(e) => {
            if (e.key === "Escape") {
              e.stopPropagation();
              close();
              trigger.current?.focus();
            }
          }}
          aria-label={`About ${h.title}`}
          tabIndex={0}
          style={{ top: pos.top, left: pos.left, maxHeight: `calc(100vh - ${pos.top + 8}px)` }}
          className="fixed z-50 w-[calc(100vw-1rem)] max-w-96 overflow-y-auto whitespace-normal rounded-xl border border-slate-200 bg-white p-4 text-left text-base font-normal text-slate-700 shadow-xl dark:border-slate-600 dark:bg-slate-800 dark:text-slate-200"
        >
          {tell && !tell.intro ? (
            <>
              <div className="mb-1 font-semibold">What's new in {h.title}</div>
              {tell.news.map((c) => (
                <p key={c.version + c.note} className="mt-1 text-sm">
                  <span className="mr-1 rounded bg-brand-100 px-1.5 py-0.5 text-xs font-semibold text-brand-800 dark:bg-brand-900/50 dark:text-brand-200">
                    {c.version}
                  </span>
                  {c.note}
                </p>
              ))}
            </>
          ) : (
            <>
              <div className="mb-1 font-semibold">{tell?.intro ? `New here? This is ${h.title}` : h.title}</div>
              <Body h={h} />
            </>
          )}
          <div className="mt-3 flex items-center justify-between gap-3">
            <Link to="/help" onClick={close} className="text-xs text-brand-700 hover:underline dark:text-brand-300">
              All help →
            </Link>
            {tell && (
              <button type="button" className="btn-primary px-3 py-1 text-xs" onClick={close}>
                Got it
              </button>
            )}
          </div>
          {tell?.intro && <p className="mt-2 text-xs muted">This shows once per page. The ? brings it back any time.</p>}
        </div>
      )}
    </>,
    slot,
  );
}

/** Manage → Help: how WorkStation works, then every page's help. */
export default function HelpPage() {
  const [reset, setReset] = useState(false);
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Help</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">How WorkStation works, and what each page is for. The ? at the top of any page shows its part of this.</p>
        <button
          type="button"
          className="mt-2 text-xs text-brand-700 hover:underline dark:text-brand-300"
          onClick={() => {
            intros = api.post<Intros>("/api/intros/reset").catch(() => null);
            setReset(true);
          }}
        >
          {reset ? "✓ Each page will introduce itself again" : "Show page intros again"}
        </button>
      </div>
      <section className="card space-y-2 p-5 text-sm">
        <h2 className="text-lg font-semibold">How it works</h2>
        <p>
          WorkStation runs on your laptop and lives in the tray. Every 15 minutes, while it's running, it reads what's new in your Microsoft 365 (mail,
          Teams, calendar, files, Engage, tasks, notes) through your own Logic App, stores it here, sorts it by client and topic, and uses your AI model
          to work out what needs you. It only reads; it never sends or changes anything. Closing the window leaves it running; Quit in the tray stops it.
        </p>
        <p>
          <strong>Ask vs Ask in a topic:</strong> the Ask page searches everything across all your work. A topic's Ask tab answers about that client or
          topic only, using its conversations, files, notes and links, so answers stay on point.
        </p>
      </section>
      <div className="grid gap-4 md:grid-cols-2">
        {HELP.map((h) => (
          <section key={h.path} className="card p-5">
            <h2 className="mb-1 font-semibold">{h.path === "/topics/" ? h.title : <Link to={h.path} className="hover:underline">{h.title}</Link>}</h2>
            <Body h={h} />
          </section>
        ))}
      </div>
    </div>
  );
}
