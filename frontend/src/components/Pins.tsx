import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { ProjectSummary } from "../api/types";
import { useApi } from "../lib/useApi";

export type Pinned = { menu: { id: number; name: string; kind: string }[]; home: ProjectSummary[] };

/** Tell the sidebar and Today that pins changed. */
const EVENT = "saw:pins";

export function usePinned(refreshMs = 0) {
  const r = useApi<Pinned>("/api/pinned", refreshMs);
  useEffect(() => {
    const on = () => r.reload();
    window.addEventListener(EVENT, on);
    return () => window.removeEventListener(EVENT, on);
  }, [r.reload]); // eslint-disable-line react-hooks/exhaustive-deps
  return r;
}

/** Pin a topic to the sidebar and/or Today. */
export function PinButtons({ projectId }: { projectId: number }) {
  const { data } = usePinned();
  const [busy, setBusy] = useState(false);
  if (!data) return null;
  const menu = data.menu.some((p) => p.id === projectId);
  const home = data.home.some((p) => p.id === projectId);
  const set = async (body: { menu?: boolean; home?: boolean }) => {
    setBusy(true);
    try {
      await api.put(`/api/config/projects/${projectId}/pin`, body);
      window.dispatchEvent(new Event(EVENT));
    } finally {
      setBusy(false);
    }
  };
  const cls = (on: boolean) =>
    `rounded-full border px-2.5 py-0.5 text-xs font-medium disabled:opacity-50 ${
      on
        ? "border-brand-500 bg-brand-50 text-brand-700 dark:border-brand-400 dark:bg-brand-950 dark:text-brand-200"
        : "border-slate-300 text-slate-600 hover:border-brand-400 hover:text-brand-700 dark:border-slate-600 dark:text-slate-300"
    }`;
  return (
    <span className="inline-flex gap-1.5">
      <button type="button" className={cls(menu)} aria-pressed={menu} disabled={busy} onClick={() => set({ menu: !menu })} title="Show this topic in the sidebar">
        📌 {menu ? "In the menu" : "Pin to menu"}
      </button>
      <button type="button" className={cls(home)} aria-pressed={home} disabled={busy} onClick={() => set({ home: !home })} title="Show this topic on Today">
        🏠 {home ? "On Today" : "Pin to Today"}
      </button>
    </span>
  );
}
