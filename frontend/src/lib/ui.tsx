import { useEffect, useState, type ReactNode } from "react";
import type { Status } from "../api/types";

/** Compact (one line per item) or comfortable (the summary line too). One setting for the whole app. */
export type Density = "compact" | "comfortable";
const KEY = "saw_density";
const EVENT = "saw:density";

export function useDensity(): [Density, (d: Density) => void] {
  const [d, setD] = useState<Density>(() => (localStorage.getItem(KEY) as Density) || "compact");
  useEffect(() => {
    const on = () => setD((localStorage.getItem(KEY) as Density) || "compact");
    window.addEventListener(EVENT, on);
    return () => window.removeEventListener(EVENT, on);
  }, []);
  return [
    d,
    (v: Density) => {
      localStorage.setItem(KEY, v);
      window.dispatchEvent(new Event(EVENT));
    },
  ];
}

export function DensityToggle() {
  const [d, set] = useDensity();
  return (
    <span className="inline-flex overflow-hidden rounded-lg border border-slate-200 text-xs dark:border-slate-600" role="group" aria-label="Density">
      {(["comfortable", "compact"] as const).map((v) => (
        <button
          key={v}
          type="button"
          aria-pressed={d === v}
          onClick={() => set(v)}
          className={`px-2.5 py-1 ${d === v ? "bg-brand-600 text-white dark:bg-brand-500" : "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-700"}`}
          title={v === "compact" ? "One line per item" : "Show the summary line too"}
        >
          {v === "compact" ? "Compact" : "Comfortable"}
        </button>
      ))}
    </span>
  );
}

/** "21m", "3h", "2d", "5w": for the right-hand edge of a row. */
export function short(iso: string | null | undefined): string {
  if (!iso) return "";
  const mins = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000));
  if (mins < 60) return `${Math.max(1, mins)}m`;
  const h = Math.round(mins / 60);
  if (h < 24) return `${h}h`;
  const d = Math.round(h / 24);
  return d < 14 ? `${d}d` : `${Math.round(d / 7)}w`;
}

export function initials(name: string | null | undefined): string {
  const clean = (name || "").replace(/\(.*?\)/g, "").trim();
  if (!clean) return "?";
  const parts = clean.includes(",") ? clean.split(",").reverse() : clean.split(/\s+/);
  const words = parts.map((p) => p.trim()).filter(Boolean);
  return ((words[0]?.[0] ?? "") + (words.length > 1 ? words[words.length - 1][0] : "")).toUpperCase();
}

const AV = ["bg-indigo-500", "bg-sky-500", "bg-emerald-500", "bg-amber-500", "bg-pink-500", "bg-violet-500", "bg-teal-500", "bg-rose-500"];
function hue(s: string) {
  let h = 0;
  for (const c of s) h = (h * 31 + c.charCodeAt(0)) >>> 0;
  return AV[h % AV.length];
}

/** Overlapping initials for the people on an item (names in the tooltip). */
export function Avatars({ names, max = 3 }: { names: (string | null | undefined)[]; max?: number }) {
  const list = [...new Set(names.filter((n): n is string => !!n && !!n.trim()))];
  if (!list.length) return null;
  const shown = list.slice(0, max);
  return (
    <span className="inline-flex shrink-0 items-center" title={list.join(", ")} aria-label={list.join(", ")}>
      {shown.map((n, i) => (
        <span
          key={n}
          aria-hidden
          className={`inline-flex h-5 w-5 items-center justify-center rounded-full text-[9px] font-bold text-white ring-2 ring-white dark:ring-slate-800 ${hue(n)} ${i ? "-ml-1.5" : ""}`}
        >
          {initials(n)}
        </span>
      ))}
      {list.length > max && <span className="ml-1 text-[11px] text-slate-400">+{list.length - max}</span>}
    </span>
  );
}

/** The coloured left edge that stands for a status. */
export const EDGE: Partial<Record<Status, string>> = {
  waiting_on_me: "bg-amber-500",
  waiting_on_others: "bg-brand-500",
};

export function Edge({ status, overdue = false, label }: { status?: Status | null; overdue?: boolean; label?: string }) {
  const cls = overdue ? "bg-red-500" : (status && EDGE[status]) || "bg-transparent";
  return <span className={`w-[3px] shrink-0 self-stretch rounded ${cls}`} title={label} aria-hidden />;
}

export function Kbd({ children }: { children: ReactNode }) {
  return <kbd className="rounded border border-b-2 border-slate-300 px-1 text-[10px] text-slate-500 dark:border-slate-600 dark:text-slate-400">{children}</kbd>;
}

/** My name, fetched once, so rows can leave me out of their people. */
let meName: string | null = null;
let mePromise: Promise<void> | null = null;
export function useMeName(): string | null {
  const [n, setN] = useState(meName);
  useEffect(() => {
    if (meName !== null) return;
    mePromise ??= fetch("/api/status")
      .then((r) => r.json())
      .then((s) => {
        meName = s?.me?.name ?? "";
      })
      .catch(() => {
        meName = "";
      });
    mePromise.then(() => setN(meName));
  }, []);
  return n;
}

/** Move focus between rows (j/k, arrows) in document order. */
export function moveFocus(from: HTMLElement, step: 1 | -1) {
  const rows = Array.from(document.querySelectorAll<HTMLElement>("[data-row]"));
  const i = rows.indexOf(from);
  rows[i + step]?.focus();
}
