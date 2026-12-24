import { useEffect, useState, type ReactNode } from "react";
import { NavLink, useLocation, useNavigate } from "react-router-dom";
import { useApi } from "../lib/useApi";
import { usePinned } from "./Pins";
import type { StatusInfo } from "../api/types";
import { ago } from "../lib/format";
import { CreditMeters } from "./Credits";
import { PageHelp } from "./Help";
import { helpFor } from "../lib/help";
import { useUsage } from "../lib/usage";
import WhatsNew from "./WhatsNew";
import { UpdateNote } from "./UpdateNow";
import CollectionWarning from "./CollectionWarning";
import { useConnectionChanged } from "../lib/outlook";

function navClass({ isActive }: { isActive: boolean }): string {
  return [
    "block rounded-lg px-3 py-2 text-sm font-medium transition-colors",
    isActive
      ? "bg-brand-600 text-white"
      : "text-slate-600 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-300 dark:hover:bg-slate-700 dark:hover:text-white",
  ].join(" ");
}

/** Outline icons (24×24, stroke), one per page. */
const ICON = {
  today: "M3 10h18M7 3v3m10-3v3M5 6h14a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1zm3 8h2v2H8z",
  asks: "M9 6h11M9 12h11M9 18h11M4 6l1 1 2-2M4 12l1 1 2-2M4 18l1 1 2-2",
  conversations: "M4 5h16v10H9l-5 4zM8 9h8M8 12h5",
  people: "M9 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7zm-6 9c0-3.3 2.7-6 6-6s6 2.7 6 6m1-9a3 3 0 1 0-1-5.8M21 20c0-2.6-1.7-4.8-4-5.6",
  files: "M7 3h7l5 5v13H7zm7 0v5h5M10 13h6m-6 4h6",
  search: "M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14zm9 3-4-4",
  ask: "M12 21a9 9 0 1 0-8.1-5.1L3 21l5.1-.9A9 9 0 0 0 12 21zM9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .8-1 1.5v.2M12 17h.01",
  copilot: "M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8zM19 16l.8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8z",
  patterns: "M4 20V10m6 10V4m6 16v-7m4 7H2",
  crimes: "M9 3h6l1 4H8zM6 7h12l-1 4H7zm3 4v9m6-9v9M5 20h14",
  burn: "M12 21a6 6 0 0 0 6-6c0-4-3-6.5-4-11-2 2-3 4-3 6.5-1-.7-1.6-1.8-1.8-3C7.5 10 6 12.3 6 15a6 6 0 0 0 6 6zm0 0a2.5 2.5 0 0 0 2.5-2.5c0-1.8-1.5-2.8-2.5-4.5-1 1.7-2.5 2.7-2.5 4.5A2.5 2.5 0 0 0 12 21z",
  topics: "M4 7a2 2 0 0 1 2-2h4l2 2h6a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2z",
  me: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zm-7 9c0-3.9 3.1-7 7-7s7 3.1 7 7",
  settings: "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zm7.4-3a7.4 7.4 0 0 0-.1-1.3l2-1.5-2-3.4-2.3.9a7.5 7.5 0 0 0-2.3-1.3L14.4 3h-4l-.4 2.4c-.8.3-1.6.8-2.3 1.3l-2.3-.9-2 3.4 2 1.5a7.4 7.4 0 0 0 0 2.6l-2 1.5 2 3.4 2.3-.9c.7.6 1.5 1 2.3 1.3l.4 2.4h4l.4-2.4c.8-.3 1.6-.8 2.3-1.3l2.3.9 2-3.4-2-1.5c.1-.4.1-.9.1-1.3z",
  help: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM9.5 9a2.5 2.5 0 1 1 3.6 2.2c-.7.4-1.1 1-1.1 1.8v.3M12 17h.01",
  doneForYou: "M3 12a9 9 0 1 0 3-6.7M3 4v5h5M12 8v4l3 2",
  about: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zm0-10v6m0-9h.01",
};

/** The menu, grouped by what you're doing. */
const NAV: { title: string; items: { to: string; label: string; icon: string }[] }[] = [
  { title: "Your day", items: [{ to: "/", label: "Today", icon: ICON.today }, { to: "/asks", label: "Asked of me", icon: ICON.asks }] },
  {
    title: "Find",
    items: [
      { to: "/conversations", label: "Conversations", icon: ICON.conversations },
      { to: "/people", label: "People", icon: ICON.people },
      { to: "/files", label: "Files", icon: ICON.files },
      { to: "/search", label: "Search", icon: ICON.search },
      { to: "/ask", label: "Ask", icon: ICON.ask },
      { to: "/copilot", label: "Copilot", icon: ICON.copilot },
    ],
  },
  {
    title: "You",
    items: [
      { to: "/topics", label: "Topics", icon: ICON.topics },
      { to: "/me", label: "Profile", icon: ICON.me },
      { to: "/patterns", label: "Work patterns", icon: ICON.patterns },
      { to: "/name-crimes", label: "Name crimes", icon: ICON.crimes },
      { to: "/token-burn", label: "Token burn", icon: ICON.burn },
    ],
  },
  {
    title: "Manage",
    items: [
      { to: "/done-for-you", label: "Done for you", icon: ICON.doneForYou },
      { to: "/settings", label: "Settings", icon: ICON.settings },
      { to: "/help", label: "Help", icon: ICON.help },
      { to: "/about", label: "About", icon: ICON.about },
    ],
  },
];

function NavIcon({ d }: { d: string }) {
  return (
    <svg aria-hidden viewBox="0 0 24 24" className="h-4 w-4 shrink-0 opacity-80" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round">
      <path d={d} />
    </svg>
  );
}

function Section({ children }: { children: ReactNode }) {
  return (
    <div className="px-3 pb-1 pt-4 text-[11px] font-semibold uppercase tracking-wider text-slate-400 dark:text-slate-500">
      {children}
    </div>
  );
}

export default function Layout({ children }: { children: ReactNode }) {
  const { data: status, reload: reloadStatus } = useApi<StatusInfo>("/api/status", 30000);
  useConnectionChanged(reloadStatus); // a new sign-in or a switch clears the other's warning at once
  const { data: pinned } = usePinned(120000);
  const run = status?.active_run;
  const last = status?.last_run;
  const navigate = useNavigate();
  const [navQ, setNavQ] = useState("");
  const location = useLocation();
  const today = location.pathname === "/";
  const [menuOpen, setMenuOpen] = useState(false);
  // On narrow Today screens the sidebar would leave almost no room for the conversation.
  const header = today ? "max-sm:max-h-[80vh] max-sm:w-full max-sm:flex-row max-sm:flex-wrap max-sm:items-center max-sm:overflow-y-auto max-sm:border-b" : "";
  const menu = today ? (menuOpen ? "max-sm:flex-none max-sm:basis-full" : "max-sm:hidden") : "";
  useEffect(() => setMenuOpen(false), [location]);
  useUsage();

  // "/" or Ctrl/Cmd+K jumps to search from anywhere (except while typing in a field).
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      const el = e.target as HTMLElement | null;
      const typing = !!el && (el.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName));
      const combo = (e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k";
      if (!combo && (e.key !== "/" || typing)) return;
      e.preventDefault();
      const target = (document.getElementById("search-q") ?? document.getElementById("nav-search")) as HTMLInputElement | null;
      target?.focus();
      target?.select();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <div className={`flex h-full ${today ? "max-sm:flex-col" : ""}`}>
      <aside className={`flex w-60 shrink-0 flex-col border-r border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-800 ${header}`}>
        <div className={`flex items-center gap-3 px-5 py-5 ${today ? "max-sm:p-3" : ""}`}>
          <img src="/app-logo.svg" alt="" className="h-8 w-8 shrink-0" />
          <div className={`text-lg font-bold leading-tight ${today ? "max-sm:sr-only" : ""}`}>
            <span className="text-slate-900 dark:text-white">Work</span>
            <span className="text-brand-600 dark:text-brand-500">Station</span>
          </div>
          {today && (
            <button type="button" className="btn-secondary px-3 py-1.5 sm:hidden" aria-expanded={menuOpen} aria-controls="main-nav" onClick={() => setMenuOpen(!menuOpen)}>
              Menu
            </button>
          )}
        </div>
        <form
          role="search"
          className={`px-3 pb-2 ${today ? "max-sm:min-w-0 max-sm:flex-1 max-sm:pb-0" : ""}`}
          onSubmit={(e) => {
            e.preventDefault();
            const q = navQ.trim();
            navigate(q ? `/search?q=${encodeURIComponent(q)}` : "/search");
            setNavQ("");
            (document.activeElement as HTMLElement | null)?.blur();
          }}
        >
          <label htmlFor="nav-search" className="sr-only">
            Search everything
          </label>
          <div className="relative">
            <input
              id="nav-search"
              type="search"
              value={navQ}
              onChange={(e) => setNavQ(e.target.value)}
              placeholder="Search…"
              className="input py-1.5 pr-8"
            />
            <kbd
              className="pointer-events-none absolute right-2 top-1/2 -translate-y-1/2 rounded border border-slate-300 px-1 text-[10px] text-slate-400 dark:border-slate-600"
              aria-hidden
            >
              /
            </kbd>
          </div>
        </form>
        <nav id="main-nav" className={`flex-1 space-y-1 overflow-y-auto px-3 ${menu}`}>
          {pinned?.menu.length ? (
            <>
              <Section>Pinned</Section>
              {pinned.menu.map((p) => (
                <NavLink key={p.id} to={`/topics/${p.id}`} className={navClass} title={p.name}>
                  <span className="block truncate">📌 {p.name}</span>
                </NavLink>
              ))}
            </>
          ) : null}
          {NAV.map((g) => (
            <div key={g.title}>
              <Section>{g.title}</Section>
              {g.items.map((i) => (
                <NavLink key={i.to} to={i.to} end={i.to === "/"} className={navClass} title={helpFor(i.to)?.what}>
                  <span className="flex items-center gap-2.5">
                    <NavIcon d={i.icon} />
                    {i.label}
                  </span>
                </NavLink>
              ))}
            </div>
          ))}
        </nav>
        <div className={`space-y-3 px-4 pt-4 empty:hidden ${today ? "max-sm:basis-full max-sm:py-2" : ""}`}>
          {status?.update?.available && <UpdateNote />}
          {status?.ai_check?.reason === "signin" && (
            <div className="rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-100">
              <div className="font-semibold">Azure sign-in needed</div>
              <div className="mt-0.5">WorkStation can't keep your AI model up to date until you sign in again.</div>
              <NavLink to="/settings#model" className="mt-0.5 inline-block font-semibold underline">
                Sign in
              </NavLink>
            </div>
          )}
        </div>
        <div className={`space-y-3 border-t border-slate-200 px-4 py-4 text-sm dark:border-slate-700 ${menu}`}>
          <CreditMeters />
          <div className="text-xs text-slate-500 dark:text-slate-400">
            {run ? (
              <span className="inline-flex items-center gap-1.5">
                <span className="h-2 w-2 animate-pulse rounded-full bg-brand-500" /> Run in progress…
              </span>
            ) : last ? (
              <span className="inline-flex items-center gap-1.5">
                <span
                  className={`h-2 w-2 rounded-full ${
                    last.status === "ok" ? "bg-emerald-500" : last.status === "partial" ? "bg-amber-500" : "bg-red-500"
                  }`}
                />
                Last run {last.status === "error" ? "failed" : ""} {ago(last.finished_at)}
              </span>
            ) : (
              "No runs yet"
            )}
          </div>
        </div>
      </aside>
      <main className="min-w-0 flex-1 overflow-auto">
        {status?.collection && <CollectionWarning h={status.collection} onChecked={reloadStatus} />}
        <PageHelp />
        <div className={`mx-auto w-full max-w-[1600px] px-8 py-8 ${today ? "max-sm:relative max-sm:px-3" : ""}`}>{children}</div>
      </main>
      <WhatsNew />
    </div>
  );
}
