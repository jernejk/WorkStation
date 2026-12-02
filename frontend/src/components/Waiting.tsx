import { useEffect, useState } from "react";
import { api } from "../api/client";
import { readingMs } from "../lib/format";

type Lines = { facts: string[]; tips: string[] };
let lines: Promise<Lines> | null = null; // fetched once, shared by every wait

function shuffled<T>(xs: T[]): T[] {
  const a = [...xs];
  for (let i = a.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [a[i], a[j]] = [a[j], a[i]];
  }
  return a;
}

/** Facts and tips taking turns, in a fresh random order for each wait. */
function useExtras() {
  const [extras, setExtras] = useState<{ kind: "fact" | "tip"; text: string }[]>([]);
  useEffect(() => {
    lines ??= api.get<Lines>("/api/waiting-lines").catch(() => ({ facts: [], tips: [] }));
    let live = true;
    lines.then(({ facts, tips }) => {
      const f = shuffled(facts);
      const t = shuffled(tips);
      const out: { kind: "fact" | "tip"; text: string }[] = [];
      for (let i = 0; i < Math.max(f.length, t.length); i++) {
        if (t[i]) out.push({ kind: "tip", text: t[i] });
        if (f[i]) out.push({ kind: "fact", text: f[i] });
      }
      if (live) setExtras(Math.random() < 0.5 ? out : out.reverse());
    });
    return () => {
      live = false;
    };
  }, []);
  return extras;
}

const STEP_MS = 2600;

/**
 * While WorkStation works on something: what it's doing, a line at a time; if it's still going once those run out, the
 * last line stays and an entirely true historical fact or a useful tip takes a turn, each up long enough to read (unless `extras`
 * is off, as in setup, which shows its own facts). With `delay`, nothing shows until it's been that long, so quick
 * answers don't flash it.
 */
export default function Waiting({ steps, className = "", delay = 0, extras = true }: { steps: string[]; className?: string; delay?: number; extras?: boolean }) {
  const [shown, setShown] = useState(delay <= 0);
  useEffect(() => {
    if (shown) return;
    const t = setTimeout(() => setShown(true), delay);
    return () => clearTimeout(t);
  }, [shown, delay]);
  return shown ? <Lines steps={steps} className={className} extrasOn={extras} /> : null;
}

function Lines({ steps, className, extrasOn }: { steps: string[]; className: string; extrasOn: boolean }) {
  const [n, setN] = useState(0);
  const [x, setX] = useState(0);
  const extras = useExtras();
  const stepping = n < steps.length - 1;

  useEffect(() => {
    if (!stepping) return;
    const t = setTimeout(() => setN((v) => v + 1), STEP_MS);
    return () => clearTimeout(t);
  }, [n, stepping]);
  const extra = extrasOn && !stepping && extras.length ? extras[x % extras.length] : null;
  useEffect(() => {
    if (!extra || extras.length < 2) return;
    const t = setTimeout(() => setX((v) => v + 1), readingMs(extra.text));
    return () => clearTimeout(t);
  }, [extra, extras.length]);
  return (
    <div className={`space-y-3 text-sm ${className}`}>
      <div className="flex items-center gap-3 muted" role="status" aria-live="polite">
        <span className="inline-block h-4 w-4 shrink-0 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden />
        <span key={n} className="animate-[fadein_.4s_ease-out]">
          {steps[Math.min(n, steps.length - 1)]}
        </span>
      </div>
      {extra && (
        <div
          key={x}
          className={`animate-[fadein_.5s_ease-out] rounded-lg px-3 py-2.5 ${
            extra.kind === "fact"
              ? "border border-dashed border-amber-400/70 bg-amber-50 dark:border-amber-600/60 dark:bg-amber-950/30"
              : "border border-brand-200 bg-brand-50 dark:border-brand-800 dark:bg-brand-950/40"
          }`}
        >
          <div
            className={`text-[11px] font-bold uppercase tracking-wider ${
              extra.kind === "fact" ? "text-amber-700 dark:text-amber-400" : "text-brand-700 dark:text-brand-300"
            }`}
          >
            {extra.kind === "fact" ? "Did you know?" : "Tip"}
          </div>
          {extra.text}
        </div>
      )}
    </div>
  );
}
