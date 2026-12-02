import type { TaskItem } from "../api/types";
import { dateTime } from "../lib/format";
import { CLIENT_STYLE } from "../lib/topics";
import { LOCALE } from "../lib/locale";

const DAY = 86400000;

function due(iso: string | null): { text: string; tone: string } | null {
  if (!iso) return null;
  const d = new Date(iso);
  const start = new Date();
  start.setHours(0, 0, 0, 0);
  const days = Math.floor((d.getTime() - start.getTime()) / DAY);
  const label = d.toLocaleDateString(LOCALE, { day: "numeric", month: "short" });
  if (days < 0) return { text: `Overdue · ${label}`, tone: "bg-red-100 text-red-800 dark:bg-red-900/40 dark:text-red-200" };
  if (days === 0) return { text: "Due today", tone: "bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-200" };
  if (days === 1) return { text: "Due tomorrow", tone: "bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-200" };
  if (days < 7) return { text: `Due ${d.toLocaleDateString(LOCALE, { weekday: "short" })} ${label}`, tone: "bg-slate-100 text-slate-700 dark:bg-slate-700 dark:text-slate-200" };
  return { text: `Due ${label}`, tone: "bg-slate-100 text-slate-600 dark:bg-slate-700 dark:text-slate-300" };
}

function TaskRow({ t, showWhere }: { t: TaskItem; showWhere: boolean }) {
  const d = due(t.due_at);
  const app = t.source === "planner" ? "Planner" : t.flagged_email ? "Flagged email" : "To Do";
  return (
    <li className="flex items-start gap-3 py-2.5">
      <span
        className={`mt-1 inline-block h-3.5 w-3.5 shrink-0 rounded-full border-2 ${
          t.status === "in_progress" ? "border-brand-500 bg-brand-500/40" : "border-slate-400 dark:border-slate-500"
        }`}
        title={t.status === "in_progress" ? "In progress" : "Not started"}
        aria-hidden
      />
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-start gap-x-2">
          {t.web_url ? (
            <a
              href={t.web_url}
              target="_blank"
              rel="noreferrer"
              className="reading font-medium text-slate-900 hover:text-brand-700 hover:underline dark:text-slate-100 dark:hover:text-brand-300"
              title={`Open in ${app}`}
            >
              {t.title}
            </a>
          ) : (
            <span className="reading font-medium">{t.title}</span>
          )}
          {t.priority === "urgent" && <span className="text-xs font-semibold text-red-600 dark:text-red-400">! Urgent</span>}
          {t.priority === "important" && <span className="text-xs font-semibold text-amber-700 dark:text-amber-300">! Important</span>}
        </div>
        <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs muted">
          {d && (
            <span className={`rounded px-1.5 py-0.5 font-medium ${d.tone}`} title={dateTime(t.due_at)}>
              {d.text}
            </span>
          )}
          <span>
            {app}
            {t.container && t.container !== app && ` · ${t.container}`}
          </span>
          {t.status === "in_progress" && <span>· in progress</span>}
          {showWhere && t.client && <span className={`rounded px-1.5 py-0.5 ${CLIENT_STYLE}`}>{t.client}</span>}
          {showWhere && t.project && (
            <span className="rounded bg-brand-50 px-1.5 py-0.5 text-brand-700 dark:bg-brand-950 dark:text-brand-300">{t.project}</span>
          )}
        </div>
        {t.notes && <p className="reading mt-1 line-clamp-2 text-xs text-slate-600 dark:text-slate-300">{t.notes}</p>}
      </div>
    </li>
  );
}

/** Planner tasks assigned to me and To Do tasks. */
export default function TaskList({ tasks, showWhere = true }: { tasks: TaskItem[]; showWhere?: boolean }) {
  return (
    <ul className="divide-y divide-slate-100 text-sm dark:divide-slate-700/60">
      {tasks.map((t) => (
        <TaskRow key={t.id} t={t} showWhere={showWhere} />
      ))}
    </ul>
  );
}
