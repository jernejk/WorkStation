import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { StatusInfo } from "../api/types";
import { useApi } from "../lib/useApi";
import { releaseNotesSince } from "../lib/releaseNotes";
import ReleaseNotes from "./ReleaseNotes";
import { WhatsNewVideo, type FeatureVideoInfo } from "./FeatureVideo";

type Pending = {
  current: string;
  since: string | null;
  sections: { version: string; items: string[] }[];
  open_sections?: number;
  /** How far behind their version is, and what the conductor says about it. */
  away?: { stops: number; versions: string[]; days: number | null; heading: string; remark: string };
  fact: string | null;
  video?: FeatureVideoInfo | null;
  pledges: number;
  objections: number;
};

/** The conductor's ticket inspection after an update: what's new since their version, then the oath. */
export default function WhatsNew() {
  const { data } = useApi<{ pending: Pending | null }>("/api/whats-new");
  const { data: status } = useApi<StatusInfo>("/api/status");
  const [hidden, setHidden] = useState(false);
  const [sworn, setSworn] = useState(false);
  const [objected, setObjected] = useState(false);
  const [busy, setBusy] = useState(false);
  const [all, setAll] = useState(false);
  const [earlier, setEarlier] = useState(false);
  const { data: changelog } = useApi<{ markdown: string }>(all ? "/api/changelog" : null);
  const board = useRef<HTMLButtonElement>(null);
  const p = data?.pending;

  useEffect(() => {
    if (!p || hidden) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setHidden(true); // back next time WorkStation opens
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [p, hidden]);
  useEffect(() => {
    if (sworn) board.current?.focus();
  }, [sworn]);

  if (!p || hidden) return null;
  const given = status?.me?.given;
  const versions = new Set(p.away?.versions ?? p.sections.map((s) => s.version));
  const shown = p.sections.slice(0, p.open_sections ?? 3);
  const older = p.sections.slice(shown.length);
  const everything = releaseNotesSince(changelog?.markdown ?? "", versions);

  async function aboard() {
    setBusy(true);
    try {
      await api.post("/api/whats-new/oath", { objected });
      setHidden(true);
    } finally {
      setBusy(false);
    }
  }

  const count = p.pledges
    ? `Pledges so far: ${p.pledges}${p.objections ? ` (${p.objections} under protest)` : ""}`
    : "Your first pledge";

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4" role="dialog" aria-modal="true" aria-labelledby="whatsnew-title">
      <div className={`flex max-h-[90vh] w-full ${p.video ? "max-w-3xl" : "max-w-2xl"} flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl dark:border-slate-700 dark:bg-slate-800`}>
        <div className="flex items-center gap-4 border-b border-slate-200 bg-gradient-to-r from-amber-100/80 to-transparent px-5 py-4 dark:border-slate-700 dark:from-amber-500/15">
          <img src="/station-masters.png" alt="" className="h-16 w-16 shrink-0" />
          <div>
            <div className="text-[11px] font-bold uppercase tracking-wider text-amber-700 dark:text-amber-400">Ticket inspection</div>
            <h2 id="whatsnew-title" className="text-xl font-bold">
              {p.away?.heading ?? `All aboard ${p.current}`}
            </h2>
            <div className="text-xs muted">{p.since ? `What's new since your version (${p.since})` : "What's new in this version"}</div>
            {p.away?.remark && <div className="mt-1 text-sm italic text-amber-800 dark:text-amber-300">{p.away.remark}</div>}
          </div>
        </div>

        <div className="space-y-3 overflow-y-auto px-5 py-4 text-sm">
          {p.video && <WhatsNewVideo video={p.video} />}
          {(earlier ? p.sections : shown).map((s) => (
            <div key={s.version}>
              {p.sections.length > 1 && <div className="eyebrow mb-1">{s.version}</div>}
              <ReleaseNotes text={s.items.map((i) => `- ${i}`).join("\n")} />
            </div>
          ))}
          {older.length > 0 && (
            <button type="button" className="block text-xs font-medium text-brand-700 hover:underline dark:text-brand-300" onClick={() => setEarlier(!earlier)} aria-expanded={earlier}>
              {earlier ? "Hide the earlier stops" : `and ${older.length} earlier ${older.length === 1 ? "stop" : "stops"} →`}
            </button>
          )}
          <button type="button" className="text-xs font-medium text-brand-700 hover:underline dark:text-brand-300" onClick={() => setAll(!all)} aria-expanded={all}>
            {all ? "Hide the full list" : "See everything that changed →"}
          </button>
          {all && everything && (
            <div className="rounded-lg border border-slate-200 p-3 dark:border-slate-700">
              <ReleaseNotes text={everything} />
            </div>
          )}

          {p.fact && (
            <div className="rounded-lg border border-dashed border-amber-400/70 bg-amber-50 px-3 py-2.5 dark:border-amber-600/60 dark:bg-amber-950/30">
              <div className="text-[11px] font-bold uppercase tracking-wider text-amber-700 dark:text-amber-400">Did you know?</div>
              {p.fact}
            </div>
          )}

          <label className="flex cursor-pointer items-start gap-2.5 rounded-lg border border-brand-300 bg-brand-50 px-3 py-2.5 dark:border-brand-700 dark:bg-brand-950/40">
            <input type="checkbox" className="mt-0.5 h-4 w-4 accent-brand-600" checked={sworn} onChange={(e) => setSworn(e.target.checked)} />
            <span>
              I{given ? `, ${given},` : ""} solemnly swear that the fact above is true, and that Loryan is awesome.
            </span>
          </label>
        </div>

        <div className="flex items-center gap-3 border-t border-slate-200 px-5 py-3 dark:border-slate-700">
          <span className={`mr-auto text-xs ${objected ? "font-medium text-amber-700 dark:text-amber-400" : "muted"}`} aria-live="polite">
            {objected ? "Objection overruled. Oath taken on your behalf." : count}
          </span>
          {!sworn && (
            <button
              type="button"
              className="btn-secondary"
              onClick={() => {
                setObjected(true);
                setSworn(true);
              }}
            >
              I object
            </button>
          )}
          <button ref={board} type="button" className="btn-primary" disabled={!sworn || busy} onClick={aboard}>
            All aboard
          </button>
        </div>
      </div>
    </div>
  );
}
