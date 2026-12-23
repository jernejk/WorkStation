import { useState } from "react";
import { dateTime, time } from "../lib/format";

type Props = { error: string | null; loadedAt?: string | null; reload: () => Promise<unknown>; className?: string };

/**
 * Why something couldn't load, with Try again. What loaded earlier stays on the page, so it also says how old that is.
 * Shows nothing when there's no error, so it goes by itself once there's an answer.
 */
export default function LoadProblem({ error, loadedAt, reload, className = "" }: Props) {
  const [trying, setTrying] = useState(false);
  if (!error) return null;
  const again = async () => {
    setTrying(true);
    // Failing again can be instant, so leave "Trying…" up long enough to see that it did.
    await Promise.all([reload(), new Promise((r) => setTimeout(r, 500))]);
    setTrying(false);
  };
  const today = !!loadedAt && new Date(loadedAt).toDateString() === new Date().toDateString();
  return (
    <div
      role="alert"
      className={`flex flex-wrap items-center gap-x-4 gap-y-2 rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-900 dark:border-amber-800 dark:bg-amber-950/50 dark:text-amber-100 ${className}`}
    >
      <div className="min-w-0 flex-1 basis-40 break-words">
        <p>{error}</p>
        {loadedAt && <p className="mt-0.5 text-xs">Last updated {today ? time(loadedAt) : dateTime(loadedAt)}.</p>}
      </div>
      <button type="button" className="btn-secondary shrink-0 px-3 py-1.5" onClick={again} disabled={trying}>
        {trying ? "Trying…" : "Try again"}
      </button>
    </div>
  );
}
