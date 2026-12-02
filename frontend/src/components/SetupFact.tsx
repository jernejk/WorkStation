import { useEffect, useState } from "react";
import { api } from "../api/client";
import { readingMs } from "../lib/format";

let facts: Promise<string[]> | null = null; // one shuffled order for the whole of setup

function shuffled<T>(xs: T[]): T[] {
  const a = [...xs];
  for (let i = a.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [a[i], a[j]] = [a[j], a[i]];
  }
  return a;
}


/**
 * The conductor, in a pose for this page of setup (frontend/public/setup/<pose>.png, else the usual mascot), with an
 * entirely true historical fact. Each page gets a different fact; while the page is waiting on something (`busy`) for
 * long enough to read one, the facts take turns.
 */
export default function SetupFact({ index, pose, busy = false }: { index: number; pose: string; busy?: boolean }) {
  const [list, setList] = useState<string[]>([]);
  const [shift, setShift] = useState(0);
  const [src, setSrc] = useState(`/setup/${pose}.png`);

  useEffect(() => {
    facts ??= api
      .get<{ facts: string[] }>("/api/waiting-lines")
      .then((r) => shuffled(r.facts))
      .catch(() => []);
    let live = true;
    facts.then((f) => live && setList(f));
    return () => {
      live = false;
    };
  }, []);
  useEffect(() => setSrc(`/setup/${pose}.png`), [pose]);
  const fact = list.length ? list[(index * 7 + shift) % list.length] : null;
  useEffect(() => {
    if (!busy || list.length < 2 || !fact) return;
    const t = window.setTimeout(() => setShift((s) => s + 1), readingMs(fact));
    return () => clearTimeout(t);
  }, [busy, list.length, fact]);
  return (
    <div className="flex items-center gap-4 rounded-xl border border-dashed border-amber-400/70 bg-amber-50 p-3 dark:border-amber-600/60 dark:bg-amber-950/30">
      <img
        src={src}
        onError={() => src !== "/station-masters.png" && setSrc("/station-masters.png")}
        alt=""
        aria-hidden
        className="h-28 w-28 shrink-0 object-contain sm:h-32 sm:w-32"
      />
      <div className="min-w-0 text-sm" aria-live="off">
        <div className="text-[11px] font-bold uppercase tracking-wider text-amber-700 dark:text-amber-400">Did you know?</div>
        {fact ? (
          <p key={fact} className="animate-[fadein_.5s_ease-out]">
            {fact}
          </p>
        ) : (
          <p className="muted">…</p>
        )}
      </div>
    </div>
  );
}
