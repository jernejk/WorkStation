import type { CalEvent } from "../api/types";
import { bookingRange, time } from "../lib/format";
import { usePrep } from "./MeetingPrep";
import { useDrawer } from "./ThreadDrawer";
import ThreadRow from "./ThreadRow";

/** "With Microsoft 2, Kestrel 1 · Northwind 1 (partner) · Contoso 4": who's coming, by organisation; outside first. */
function Attendees({ e }: { e: CalEvent }) {
  const external = e.attendee_orgs.filter((o) => !o.internal && !o.partner);
  const partners = e.attendee_orgs.filter((o) => o.partner);
  const internal = e.attendee_orgs.filter((o) => o.internal);
  const list = (rows: CalEvent["attendee_orgs"]) => rows.map((o) => `${o.name} ${o.count}`).join(", ");
  const names = e.attendees.filter((a) => a.name || a.email).map((a) => a.name || a.email).join(", ");
  if (!e.attendee_orgs.length) return null;
  const rest = [partners.length ? `${list(partners)} (partner${partners.length === 1 ? "" : "s"})` : "", list(internal)].filter(Boolean).join(" · ");
  return (
    <span title={names}>
      {external.length > 0 ? (
        <>
          With <span className="font-medium text-slate-700 dark:text-slate-200">{list(external)}</span>
          {rest && <> · {rest}</>}
        </>
      ) : partners.length > 0 ? (
        <>With {rest}</>
      ) : (
        <>Internal: {list(internal)}</>
      )}
    </span>
  );
}

export default function EventCard({ e, showContext = true }: { e: CalEvent; showContext?: boolean }) {
  const { open } = useDrawer();
  const { openPrep, preparedAt } = usePrep();
  const now = Date.now();
  const live = new Date(e.start).getTime() <= now && new Date(e.end).getTime() > now;
  const past = new Date(e.end).getTime() <= now;

  if (e.personal) {
    return (
      <div className="flex gap-4 rounded-lg px-3 py-2 text-sm text-slate-400 dark:text-slate-500">
        <div className="w-32 shrink-0 tabular-nums">
          {time(e.start)} – {time(e.end)}
        </div>
        <div>Private appointment</div>
      </div>
    );
  }

  return (
    <div
      className={`rounded-xl border p-4 ${
        live
          ? "border-brand-400 bg-brand-50 dark:border-brand-600 dark:bg-brand-950/40"
          : "border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-800"
      } ${past ? "opacity-70" : ""}`}
    >
      <div className="flex flex-wrap items-start gap-4">
        <div className="w-32 shrink-0 text-sm font-semibold tabular-nums text-slate-700 dark:text-slate-200">
          {e.all_day ? "All day" : e.background ? bookingRange(e, now) : `${time(e.start)} – ${time(e.end)}`}
          {live && !e.background && <div className="mt-1 text-xs font-medium text-brand-600 dark:text-brand-400">Happening now</div>}
        </div>
        <div className="min-w-0 flex-1">
          <div className="font-semibold">{e.subject}</div>
          <div className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-xs text-slate-500 dark:text-slate-400">
            {e.client && !e.project?.toLowerCase().startsWith(e.client.toLowerCase()) && (
              <span className="rounded bg-slate-100 px-1.5 py-0.5 text-slate-700 dark:bg-slate-700 dark:text-slate-200">{e.client}</span>
            )}
            {e.project && (
              <span className="rounded bg-brand-50 px-1.5 py-0.5 text-brand-700 dark:bg-brand-950 dark:text-brand-300">{e.project}</span>
            )}
            {e.organizer && !e.organised_by_me && <span>Organiser: {e.organizer}</span>}
            {!e.solo && <Attendees e={e} />}
            {e.location && <span>📍 {e.location}</span>}
            {!e.solo && !e.organised_by_me && e.response && e.response !== "organizer" && e.response !== "accepted" && (
              <span className="text-amber-600 dark:text-amber-400">You: {e.response === "none" ? "not responded" : e.response}</span>
            )}
          </div>
        </div>
        <div className="flex shrink-0 gap-2">
          {!e.solo && !past && !e.all_day && !e.background && (
            <button
              className="btn-secondary px-3 py-1 text-xs"
              onClick={() => openPrep(e)}
              title={
                preparedAt(e.id)
                  ? "Open the saved brief for this meeting (refresh it from there)"
                  : "A brief for this meeting: who's coming, open loops, talking points, documents"
              }
            >
              {preparedAt(e.id) ? "✓ Brief" : "Prep me"}
            </button>
          )}
          {e.recap_thread && (
            <button className="btn-secondary px-3 py-1 text-xs" onClick={() => open(e.recap_thread!)}>
              Recap
            </button>
          )}
          {e.join_url && !past && (
            <a href={e.join_url} target="_blank" rel="noreferrer" className="btn-primary px-3 py-1 text-xs">
              Join
            </a>
          )}
        </div>
      </div>
      {showContext && e.context && e.context.length > 0 && (
        <div className="mt-3 border-t border-slate-200 pt-2 dark:border-slate-700">
          <div className="eyebrow mb-1 px-3">Open on this topic</div>
          {e.context.map((t) => (
            <ThreadRow key={t.key} t={t} showProject={false} compact />
          ))}
        </div>
      )}
    </div>
  );
}
