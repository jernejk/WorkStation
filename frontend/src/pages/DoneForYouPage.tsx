import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { ActionEntry, ActionsResponse, ItemState } from "../api/types";
import EmptyState from "../components/EmptyState";
import LoadProblem from "../components/LoadProblem";
import SourceIcon from "../components/SourceIcon";
import { useDrawer } from "../components/ThreadDrawer";
import { useToast } from "../components/Toast";
import { ago, dateTime } from "../lib/format";
import { useApi } from "../lib/useApi";
import { slotRange } from "../lib/schedule";

const STATE_NAME: Record<string, string> = { open: "open", done: "done", not_needed: "no longer needed", on_hold: "on hold", proposed: "asked about", tidied: "tidied", merged: "merged" };
const STATES: ItemState[] = ["open", "done", "not_needed", "on_hold"];
const LISTS = [
  { v: "", label: "All lists" },
  { v: "asks", label: "Asked of me" },
  { v: "mine", label: "I said I'd" },
  { v: "theirs", label: "Waiting on others" },
];
const WHO = [
  { v: "", label: "Anyone" },
  { v: "workstation", label: "WorkStation" },
  { v: "me", label: "You" },
];
const ACTIONS = [
  { v: "", label: "Everything" },
  { v: "changed", label: "Marked or changed" },
  { v: "undone", label: "Undone" },
  { v: "tidied", label: "Tidied up" },
  { v: "merged", label: "Merged" },
  { v: "proposed", label: "Suggested" },
  { v: "confirmed", label: "Confirmed" },
  { v: "explained", label: "Explanations" },
  { v: "switched", label: "AI model switched" },
  { v: "drafted", label: "Email drafts" },
  { v: "posted", label: "Teams replies" },
  { v: "booked", label: "Calendar blocks" },
];
const PAGE = 50;
const CHECK_LEVEL: Record<string, string> = { cautious: "Cautious", balanced: "Balanced", keen: "Keen" };
const CONFIDENCE: Record<string, string> = { high: "the evidence was clear", medium: "the evidence was fairly clear", low: "the evidence made it likely" };

/** "You marked it done", "WorkStation suggested it's done", and so on. */
function said(e: ActionEntry): string {
  const who = e.actor === "me" ? "You" : "WorkStation";
  const to = STATE_NAME[e.to_state ?? ""] ?? e.to_state ?? "";
  switch (e.action) {
    case "changed":
      if (e.to_state === "open") return `${who} opened it again`;
      return e.about_id ? `${who} changed it to ${to}` : `${who} marked it ${to}`;
    case "undone":
      return `${who} undid a change: it's ${to} again`;
    case "tidied":
      return `${who} tidied it away as finished`;
    case "merged":
      return `${who} merged it with the same item from another conversation`;
    case "proposed":
      return `${who} asked about it`;
    case "confirmed":
      return `${who} confirmed it's ${to}`;
    case "explained":
      return `${who} explained why`;
    case "switched":
      return e.subject?.from ? `${who} switched your AI model to ${e.subject.to}` : `${who} set up your AI model: ${e.subject?.to}`;
    case "drafted":
      return `${who} saved ${e.subject?.mode === "new" ? "an email" : "a reply"} to your Outlook Drafts`;
    case "posted":
      return `${who} posted a reply in Teams`;
    case "booked":
      return `${who} booked a block on your calendar`;
    case "unbooked":
      return `${who} took a block off your calendar`;
  }
}

/** A Teams reply posted on your click (saw/drafts.py): what was posted and where, with Undo for a few minutes. */
function PostEntry({ e, onChanged }: { e: ActionEntry; onChanged: () => void }) {
  const drawer = useDrawer();
  const notify = useToast();
  const [busy, setBusy] = useState(false);
  const sub = e.subject ?? { kind: "teams_post" };
  const takenBack = e.action === "undone";
  const fresh = Date.now() - new Date(e.at).getTime() < 10 * 60 * 1000;
  async function undo() {
    setBusy(true);
    try {
      await api.post(`/api/teams/post/${e.id}/undo`);
      notify("Taken back: it's been deleted from the chat.");
      onChanged();
    } catch (err) {
      notify(`Couldn't take it back. ${(err as Error).message}`, { kind: "error" });
    } finally {
      setBusy(false);
    }
  }
  return (
    <li className="card space-y-2 p-4 text-sm">
      <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
        <span className="font-semibold">{takenBack ? `${e.actor === "me" ? "You" : "WorkStation"} took back a Teams reply` : said(e)}</span>
        <span className="text-xs text-slate-400" title={dateTime(e.at)}>
          {ago(e.at)}
        </span>
        {e.undone_by && <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] text-slate-600 dark:bg-slate-700 dark:text-slate-300">taken back since</span>}
      </div>
      <div className="rounded-lg bg-slate-50 px-3 py-2 dark:bg-slate-800/60">
        <p className="whitespace-pre-wrap text-slate-900 dark:text-white">{sub.text}</p>
        <p className="mt-1 flex flex-wrap items-center gap-x-2 text-xs text-slate-500 dark:text-slate-400">
          {sub.thread_key && (
            <button type="button" onClick={() => drawer.open(sub.thread_key!)} className="hover:text-brand-700 hover:underline dark:hover:text-brand-300">
              {sub.title || "The chat"}
            </button>
          )}
          {sub.about && <span>· About: {sub.about}</span>}
        </p>
      </div>
      {!takenBack && (
        <div className="flex flex-wrap items-center gap-3 text-xs">
          {fresh && !e.undone_by && sub.message_id && (
            <button type="button" className="rounded-md border border-slate-200 px-2 py-1 font-medium hover:bg-slate-100 disabled:opacity-50 dark:border-slate-600 dark:hover:bg-slate-700" onClick={undo} disabled={busy}>
              Undo
            </button>
          )}
          {sub.web_url && (
            <a href={sub.web_url} target="_blank" rel="noreferrer" className="text-brand-700 hover:underline dark:text-brand-300">
              Open in Teams ↗
            </a>
          )}
        </div>
      )}
    </li>
  );
}

/** A block of time booked on my own calendar (saw/schedule.py), or taken off again: what and when, with Undo for 10 minutes. */
function BlockEntry({ e, onChanged }: { e: ActionEntry; onChanged: () => void }) {
  const drawer = useDrawer();
  const notify = useToast();
  const [busy, setBusy] = useState(false);
  const sub = e.subject ?? { kind: "calendar_block" };
  const booked = e.action === "booked";
  const fresh = Date.now() - new Date(e.at).getTime() < 10 * 60 * 1000;
  const when = sub.start ? slotRange(sub.start, sub.end ?? null) : "";
  const headline = `${booked ? "Booked a block on your calendar" : "Took a block off your calendar"}: ${sub.event_title || "Focus time"}${when ? `, ${when}` : ""}`;
  async function undo() {
    if (sub.item_id == null) return;
    setBusy(true);
    try {
      await api.post(`/api/schedule/${sub.item_id}/undo`);
      notify("Taken off your calendar.");
      onChanged();
      drawer.refresh(); // the cards' pills, and an open conversation, show it gone
    } catch (err) {
      notify(`Couldn't take it off your calendar. ${(err as Error).message}`, { kind: "error" });
    } finally {
      setBusy(false);
    }
  }
  return (
    <li className="card space-y-2 p-4 text-sm">
      <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
        <span className="font-semibold">{headline}</span>
        <span className="text-xs text-slate-400" title={dateTime(e.at)}>
          {ago(e.at)}
        </span>
        {e.undone_by && <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] text-slate-600 dark:bg-slate-700 dark:text-slate-300">taken off since</span>}
      </div>
      {(sub.text || sub.thread_key) && (
        <div className="rounded-lg bg-slate-50 px-3 py-2 dark:bg-slate-800/60">
          {sub.text && <p className="text-slate-900 dark:text-white">{sub.text}</p>}
          {sub.thread_key && (
            <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
              <button type="button" onClick={() => drawer.open(sub.thread_key!)} className="hover:text-brand-700 hover:underline dark:hover:text-brand-300">
                {sub.title || "The conversation"}
              </button>
            </p>
          )}
        </div>
      )}
      <div className="flex flex-wrap items-center gap-3 text-xs">
        {/* Undo only for an event Outlook named, and not once it's been undone or deleted (undone_by covers both). */}
        {booked && fresh && !e.undone_by && sub.item_id != null && sub.event_id && (
          <button type="button" className="rounded-md border border-slate-200 px-2 py-1 font-medium hover:bg-slate-100 disabled:opacity-50 dark:border-slate-600 dark:hover:bg-slate-700" onClick={undo} disabled={busy}>
            Undo
          </button>
        )}
        {booked && !e.undone_by && sub.web_url && (
          <a href={sub.web_url} target="_blank" rel="noreferrer" className="text-brand-700 hover:underline dark:text-brand-300">
            Open in Outlook ↗
          </a>
        )}
        <span className="text-slate-500 dark:text-slate-400">{booked ? "Busy, with no one invited." : "Nothing else on your calendar was changed."}</span>
      </div>
    </li>
  );
}

/** An email draft saved in Outlook (saw/drafts.py, #194): what it was and where it is. Never sent by WorkStation. */
function DraftEntry({ e }: { e: ActionEntry }) {
  const drawer = useDrawer();
  const sub = e.subject ?? { kind: "email_draft" };
  const to = Array.isArray(sub.to) ? sub.to.join(", ") : sub.to;
  return (
    <li className="card space-y-2 p-4 text-sm">
      <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
        <span className="font-semibold">{said(e)}</span>
        <span className="text-xs text-slate-400" title={dateTime(e.at)}>
          {ago(e.at)}
        </span>
      </div>
      <div className="rounded-lg bg-slate-50 px-3 py-2 dark:bg-slate-800/60">
        <p className="text-slate-900 dark:text-white">{sub.subject || "(no subject)"}</p>
        <p className="mt-1 flex flex-wrap items-center gap-x-2 text-xs text-slate-500 dark:text-slate-400">
          {to && <span>To {to}</span>}
          {sub.thread_key && (
            <>
              {to && <span aria-hidden>·</span>}
              <button type="button" onClick={() => drawer.open(sub.thread_key!)} className="hover:text-brand-700 hover:underline dark:hover:text-brand-300">
                {sub.title || "The conversation"}
              </button>
            </>
          )}
        </p>
      </div>
      <p className="text-xs text-slate-500 dark:text-slate-400">
        It's in your Drafts until you send or delete it there.{" "}
        {sub.web_url && (
          <a href={sub.web_url} target="_blank" rel="noreferrer" className="text-brand-700 hover:underline dark:text-brand-300">
            Open in Outlook ↗
          </a>
        )}
      </p>
    </li>
  );
}

/** An AI model switch (saw/model_keeper.py): there's no item and nothing to undo, so just what happened and why. */
function ModelEntry({ e }: { e: ActionEntry }) {
  const sub = e.subject ?? { kind: "ai_model" };
  return (
    <li className="card space-y-2 p-4 text-sm">
      <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
        <span className="font-semibold">{said(e)}</span>
        <span className="text-xs text-slate-400" title={dateTime(e.at)}>
          {ago(e.at)}
        </span>
      </div>
      <p className="text-xs text-slate-500 dark:text-slate-400">
        {sub.from ? `From ${sub.from}` : "New"}
        {sub.account && (
          <>
            {" "}
            on <code>{sub.account}</code>
          </>
        )}
        . Settings → AI model shows what's in use.
      </p>
      {e.reason && (
        <p>
          <span className="text-slate-500 dark:text-slate-400">Why: </span>
          {e.reason}
        </p>
      )}
    </li>
  );
}

const chip = (on: boolean) =>
  `rounded-full px-2.5 py-1 text-xs font-medium ${on ? "bg-brand-600 text-white dark:bg-brand-500" : "bg-slate-100 text-slate-700 hover:bg-slate-200 dark:bg-slate-700 dark:text-slate-200 dark:hover:bg-slate-600"}`;
const button =
  "rounded-md border border-slate-200 px-2 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100 disabled:opacity-50 dark:border-slate-600 dark:text-slate-200 dark:hover:bg-slate-700";

function Entry({ e, onChanged }: { e: ActionEntry; onChanged: () => void }) {
  const drawer = useDrawer();
  const notify = useToast();
  const [busy, setBusy] = useState(false);
  const [writing, setWriting] = useState(false);
  const [note, setNote] = useState(e.note ?? "");
  const it = e.item;

  async function run(what: string, path: string, body?: unknown) {
    setBusy(true);
    try {
      await api.post(path, body);
      notify(what);
      setWriting(false);
      onChanged();
    } catch (err) {
      notify(`Couldn't do that. ${(err as Error).message}`, { kind: "error" });
    } finally {
      setBusy(false);
    }
  }

  return (
    <li className="card space-y-2 p-4 text-sm">
      <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
        <span className="font-semibold">{said(e)}</span>
        <span className="text-xs text-slate-400" title={dateTime(e.at)}>
          {ago(e.at)}
        </span>
        {e.undone_by && <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] text-slate-600 dark:bg-slate-700 dark:text-slate-300">undone since</span>}
        {it.exists && it.state && !e.undone_by && it.state !== e.to_state && e.action !== "explained" && (
          <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] text-slate-600 dark:bg-slate-700 dark:text-slate-300">
            now {STATE_NAME[it.state] ?? it.state}
          </span>
        )}
      </div>

      <div className="rounded-lg bg-slate-50 px-3 py-2 dark:bg-slate-800/60">
        <p className="text-slate-900 dark:text-white">{it.text}</p>
        <p className="mt-1 flex flex-wrap items-center gap-x-2 text-xs text-slate-500 dark:text-slate-400">
          <span>{it.list_label}</span>
          <span aria-hidden>·</span>
          {it.thread ? (
            <button type="button" onClick={() => drawer.open(it.thread!)} className="inline-flex items-center gap-1 hover:text-brand-700 hover:underline dark:hover:text-brand-300">
              {it.source && <SourceIcon source={it.source} className="h-3.5 w-3.5" />}
              {it.title || "(no subject)"}
            </button>
          ) : (
            <span title="The conversation is no longer in WorkStation">{it.title || "(no subject)"} (gone)</span>
          )}
          {it.exists && it.gone && <span>· no longer listed by WorkStation</span>}
        </p>
      </div>

      {e.reason && (
        <p>
          <span className="text-slate-500 dark:text-slate-400">Why: </span>
          {e.reason}
        </p>
      )}
      {e.check?.level && (
        <p className="text-xs muted" title="How keen WorkStation was set to be (Settings → Spotting finished items), and how sure the AI model was">
          Suggested on {CHECK_LEVEL[e.check.level] ?? e.check.level}
          {e.check.confidence ? `, ${CONFIDENCE[e.check.confidence] ?? e.check.confidence}` : ""}
        </p>
      )}
      {e.evidence.length > 0 && (
        <ul className="space-y-1.5">
          {e.evidence.map((q, i) => (
            <li key={i} className="border-l-2 border-slate-200 pl-3 dark:border-slate-600">
              <p className="italic text-slate-700 dark:text-slate-200">“{q.quote}”</p>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                {[q.who, q.when ? dateTime(q.when) : null].filter(Boolean).join(", ")}
                {q.thread_key && (
                  <>
                    {(q.who || q.when) && " · "}
                    <button type="button" onClick={() => drawer.open(q.thread_key!)} className="hover:text-brand-700 hover:underline dark:hover:text-brand-300">
                      {q.title || "Open the conversation"}
                    </button>
                  </>
                )}
              </p>
            </li>
          ))}
        </ul>
      )}
      {e.note && !writing && (
        <p>
          <span className="text-slate-500 dark:text-slate-400">{e.action === "explained" ? "" : "Your explanation: "}</span>
          {e.note}
        </p>
      )}

      {writing ? (
        <form
          className="space-y-2"
          onSubmit={(ev) => {
            ev.preventDefault();
            run("Explanation saved. WorkStation will learn from it overnight.", `/api/actions/${e.id}/explain`, { note });
          }}
        >
          <textarea
            autoFocus
            rows={2}
            value={note}
            onChange={(ev) => setNote(ev.target.value)}
            placeholder="Why it was right or wrong, e.g. “Jo sorted this on the call”"
            className="w-full rounded-md border border-slate-300 bg-white px-2 py-1.5 text-sm dark:border-slate-600 dark:bg-slate-900"
          />
          <div className="flex gap-2">
            <button type="submit" disabled={busy || !note.trim()} className="rounded-md bg-brand-600 px-3 py-1 text-xs font-semibold text-white hover:bg-brand-700 disabled:opacity-50">
              Save
            </button>
            <button type="button" onClick={() => (setWriting(false), setNote(e.note ?? ""))} className={button}>
              Cancel
            </button>
          </div>
        </form>
      ) : (
        e.action !== "explained" && (
          <div className="flex flex-wrap items-center gap-2">
            {e.can_undo && (
              <button type="button" disabled={busy} onClick={() => run("Undone.", `/api/actions/${e.id}/undo`)} className={button}>
                Undo
              </button>
            )}
            {it.exists && (
              <select
                disabled={busy}
                value=""
                aria-label="Change to"
                onChange={(ev) => ev.target.value && run(`Changed to ${STATE_NAME[ev.target.value]}.`, `/api/actions/${e.id}/change`, { state: ev.target.value })}
                className={`${button} bg-white dark:bg-slate-800`}
              >
                <option value="">Change to…</option>
                {STATES.filter((st) => st !== it.state).map((st) => (
                  <option key={st} value={st}>
                    {STATE_NAME[st]}
                  </option>
                ))}
              </select>
            )}
            <button type="button" disabled={busy} onClick={() => setWriting(true)} className={button}>
              {e.note ? "Edit explanation" : "Add explanation"}
            </button>
          </div>
        )
      )}
    </li>
  );
}

export default function DoneForYouPage() {
  const [list, setList] = useState("");
  const [who, setWho] = useState("");
  const [action, setAction] = useState("");
  const [limit, setLimit] = useState(PAGE);
  const params = new URLSearchParams({ limit: String(limit) });
  if (list) params.set("list", list);
  if (who) params.set("who", who);
  if (action) params.set("action", action);
  const { data, error, loading, loadedAt, reload } = useApi<ActionsResponse>(`/api/actions?${params}`);
  const { version } = useDrawer();
  useEffect(() => {
    if (version) reload();
  }, [version, reload]);
  useEffect(() => setLimit(PAGE), [list, who, action]);
  const filtered = Boolean(list || who || action);

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-bold">Done for you</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          What's been done to the items in <Link to="/asks" className="text-brand-700 hover:underline dark:text-brand-300">Asked of me</Link>, by you or by
          WorkStation, newest first. Undo anything, change it, or say why. Drafts saved in Outlook, Teams replies, blocks booked on your calendar and AI model
          switches are listed here too.
        </p>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        {LISTS.map((x) => (
          <button key={x.v} type="button" onClick={() => setList(x.v)} className={chip(list === x.v)}>
            {x.label}
          </button>
        ))}
        <span className="mx-1 h-4 w-px bg-slate-200 dark:bg-slate-600" aria-hidden />
        {WHO.map((x) => (
          <button key={x.v} type="button" onClick={() => setWho(x.v)} className={chip(who === x.v)}>
            {x.label}
          </button>
        ))}
        <select
          value={action}
          onChange={(ev) => setAction(ev.target.value)}
          aria-label="What was done"
          className="rounded-md border border-slate-300 bg-white px-2 py-1 text-xs dark:border-slate-600 dark:bg-slate-800"
        >
          {ACTIONS.map((x) => (
            <option key={x.v} value={x.v}>
              {x.label}
            </option>
          ))}
        </select>
      </div>

      <LoadProblem error={error} loadedAt={loadedAt} reload={reload} />
      {loading && <p className="muted text-sm">Loading…</p>}
      {data && data.actions.length === 0 &&
        (filtered ? (
          <EmptyState>Nothing matches these filters.</EmptyState>
        ) : (
          <div className="card space-y-2 p-5 text-sm">
            <p className="font-semibold">Nothing here yet.</p>
            <p>
              When you mark an item in Asked of me done, no longer needed or on hold, it's listed here, so you can undo it later or say why you did it.
            </p>
            <p>
              Soon WorkStation will also tidy up items that are clearly finished, like a promise you kept by sending the file, or an ask someone else answered. Each one
              will show here with WorkStation's reason and the messages it went on, so you can check it and undo it if it got it wrong.
            </p>
          </div>
        ))}
      {data && data.actions.length > 0 && (
        <>
          <ul className="space-y-3">
            {data.actions.map((e) =>
              e.kind === "ai_model" ? <ModelEntry key={e.id} e={e} /> : e.kind === "email_draft" ? <DraftEntry key={e.id} e={e} /> : e.kind === "teams_post" ? <PostEntry key={e.id} e={e} onChanged={reload} /> : e.kind === "calendar_block" ? <BlockEntry key={e.id} e={e} onChanged={reload} /> : <Entry key={`${e.id}-${e.note ?? ""}`} e={e} onChanged={reload} />,
            )}
          </ul>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Showing {data.actions.length} of {data.total}.{" "}
            {data.has_more && limit < 1000 && (
              <button type="button" onClick={() => setLimit((n) => n + PAGE)} className="font-medium text-brand-700 hover:underline dark:text-brand-300">
                Show more
              </button>
            )}
          </p>
        </>
      )}
    </div>
  );
}
