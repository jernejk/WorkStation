import { useDialog } from "../lib/useDialog";
import { StartInCopilot, type CopilotTask } from "./CopilotStart";
import { createContext, useCallback, useContext, useImperativeHandle, useRef, useState, type ReactNode, type RefObject } from "react";
import { api, threadPath } from "../api/client";
import type { Ask, DocFile, Status, Thread, ThreadItem } from "../api/types";
import DraftEmail from "./DraftEmail";
import { TeamsReply } from "./TeamsReply";
import FileList from "./FileList";
import { KIND_STYLE, TopicOptions, useTopics } from "../lib/topics";
import { useApi } from "../lib/useApi";
import { ASIDE_LABEL, SOURCE_APP, SOURCE_LABEL, STATUS_HINT, STATUS_LABEL, dateTime } from "../lib/format";
import SourceIcon from "./SourceIcon";
import StatusPill from "./StatusPill";
import AskAboutButton from "./AskAboutButton";
import Schedule, { ScheduledChip } from "./Schedule";

type DrawerOptions = { draft?: boolean; about?: string };
type Selection = DrawerOptions & { key: string; opening: number };
type ActiveDrawer = { key: string; reload: () => Promise<void> };

/** `open(key, { draft: true })` opens the conversation with Draft an email ready; `about` is the item it answers. */
const Ctx = createContext<{ open: (key: string, opts?: DrawerOptions) => void; version: number; refresh: () => void }>({
  open: () => {},
  version: 0,
  refresh: () => {},
});

export function useDrawer() {
  return useContext(Ctx);
}

/** A small ✨ that opens Start in Copilot for one ask or promise. */
function CopilotButton({ onClick }: { onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      title="Start in Copilot: a ready-made prompt for Copilot Chat or Cowork"
      aria-label="Start in Copilot"
      className="rounded px-1 text-xs text-violet-600 hover:bg-violet-50 dark:text-violet-300 dark:hover:bg-violet-900/40"
    >
      ✨
    </button>
  );
}

function List({ title, items, render }: { title: string; items: unknown[]; render: (x: any, i: number) => ReactNode }) {
  if (!items.length) return null;
  return (
    <div>
      <div className="eyebrow mb-1">{title}</div>
      <ul className="space-y-1 text-sm">{items.map(render)}</ul>
    </div>
  );
}

/** An item I've put aside stays in the conversation's own view, greyed, with what I marked it. */
const asideClass = (a: Ask) => (a.state ? "text-slate-400 dark:text-slate-500" : undefined);
function Aside({ state }: { state: string }) {
  return (
    <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] text-slate-500 dark:bg-slate-700 dark:text-slate-300" title="You marked this item in Asked of me; it's off the lists">
      {ASIDE_LABEL[state] ?? state}
    </span>
  );
}

export function DrawerProvider({ children }: { children: ReactNode }) {
  const [selection, setSelection] = useState<Selection | null>(null);
  const active = useRef<ActiveDrawer>(null);
  const [version, setVersion] = useState(0);
  const refresh = useCallback(() => setVersion((v) => v + 1), []);
  // Following a link to this same conversation is still a new selection.
  const opening = useRef(0);
  const open = useCallback((key: string, opts?: DrawerOptions) => {
    setSelection({ key, ...opts, opening: ++opening.current });
  }, []);
  // A completed action can close only the drawer it started in, even after reopening the same thread.
  const close = useCallback(() => setSelection((current) => current === selection ? null : current), [selection]);

  return (
    <Ctx.Provider value={{ open, version, refresh }}>
      {children}
      {selection && <ThreadDrawer key={selection.opening} selection={selection} active={active} close={close} />}
    </Ctx.Provider>
  );
}

function ThreadDrawer({ selection, active, close }: { selection: Selection; active: RefObject<ActiveDrawer>; close: () => void }) {
  const { key, about = "" } = selection;
  const { refresh } = useDrawer();
  const { data, error, reload } = useApi<{ thread: Thread; items: ThreadItem[]; files?: DocFile[] }>(`${threadPath(key)}/items`);
  const { topics: projects, clients } = useTopics();
  const [actionError, setActionError] = useState<string | null>(null);
  const [copilot, setCopilot] = useState<CopilotTask | null>(null);
  const [showAll, setShowAll] = useState(false);
  const [drafting, setDrafting] = useState(!!selection.draft);
  const [teamsReply, setTeamsReply] = useState(false);
  const [scheduling, setScheduling] = useState(false);

  const dialog = useDialog(true, close);
  useImperativeHandle(active, () => ({ key, reload }), [key, reload]);

  async function patch(body: object) {
    setActionError(null);
    try {
      await api.patch(threadPath(key), body);
      // A save can finish after this drawer closed and the same conversation opened again.
      if (active.current?.key === key) await active.current.reload();
      refresh();
    } catch (e) {
      setActionError((e as Error).message);
    }
  }

  const t = data?.thread;
  const items = data?.items ?? [];
  const visible = showAll ? items : items.slice(-15);

  async function markPersonal() {
    const ok = confirm(
      "Mark the other people in this conversation as personal?\n\nThis conversation, and any others that are only with them, will be deleted from WorkStation and never collected again. You can undo this in Settings, but deleted messages won't come back.",
    );
    if (!ok) return;
    setActionError(null);
    try {
      await api.post("/api/personal", { thread_key: key });
      close();
      refresh();
    } catch (e) {
      setActionError((e as Error).message);
    }
  }

  return (
    <>
      {copilot && <StartInCopilot task={copilot} onClose={() => setCopilot(null)} />}
      {key && (
        <div {...dialog} className="fixed inset-0 z-40 flex justify-end" role="dialog" aria-modal="true" aria-labelledby="drawer-subject">
          <div className="absolute inset-0 bg-slate-900/30" onClick={close} />
          <div className="relative flex h-full w-full max-w-2xl flex-col overflow-hidden bg-white shadow-xl dark:bg-slate-800">
            <div className="relative flex flex-wrap items-start justify-between gap-2 border-b border-slate-200 px-3 py-4 sm:flex-nowrap sm:gap-4 sm:px-6 dark:border-slate-700">
              <div className="min-w-0 basis-full pr-10 sm:basis-auto sm:pr-0">
                <div className="eyebrow flex items-center gap-1.5">
                  {t ? (
                    <>
                      <SourceIcon source={t.source} className="h-3.5 w-3.5" /> {SOURCE_LABEL[t.source]}
                      {t.place && ` · ${t.place}`}
                    </>
                  ) : (
                    error ? "Conversation unavailable" : "Loading…"
                  )}
                </div>
                <h2 id="drawer-subject" className="mt-1 break-words text-lg font-bold leading-snug">{t ? t.title || "(no subject)" : "Conversation"}</h2>
              </div>
              <button
                type="button"
                onClick={() => setScheduling(true)}
                className="btn-secondary shrink-0 px-3 py-1 text-sm"
                title="Remind me about it, or block time on my calendar to do it"
              >
                ⏰ Schedule
              </button>
              <button
                onClick={markPersonal}
                className="btn-secondary shrink-0 px-3 py-1 text-sm"
                title="Personal, not work: delete it and never collect conversations with these people"
              >
                Personal
              </button>
              <AskAboutButton threadKey={key} onDone={close} onError={setActionError} />
              <button onClick={close} className="btn-secondary absolute right-3 top-4 px-3 py-1 sm:static" aria-label="Close" title="Close (Esc)">
                ✕
              </button>
            </div>
            {(actionError || error) && (
              <p role="alert" className="px-6 py-4 text-sm text-red-700 dark:text-red-300">
                {actionError || error} {error && <button className="underline" onClick={reload}>Try again</button>}
              </p>
            )}
            {t && (
              <div className="flex-1 space-y-5 overflow-y-auto px-6 py-5">
                <div className="flex flex-wrap items-center gap-2">
                  <StatusPill status={t.status} />
                  {t.scheduled && (
                    <button type="button" onClick={() => setScheduling(true)} title="Change or cancel it">
                      <ScheduledChip s={t.scheduled} />
                    </button>
                  )}
                  <select
                    className="input w-auto py-1"
                    value={t.status}
                    onChange={(e) => patch({ status: e.target.value })}
                    aria-label="Status"
                    title={`${STATUS_HINT[t.status]}. Done, Acknowledged and Dismissed all take it off your lists; hover those buttons on Asked of me or Conversations to see how they differ.`}
                  >
                    {(["waiting_on_me", "waiting_on_others", "fyi", "done", "acknowledged", "dismissed"] as Status[]).map((s) => (
                      <option key={s} value={s}>
                        {STATUS_LABEL[s]}
                      </option>
                    ))}
                  </select>
                  <select
                    className="input w-auto py-1"
                    value={t.project_id ?? ""}
                    onChange={(e) =>
                      e.target.value ? patch({ project_id: Number(e.target.value) }) : patch({ clear_project: true })
                    }
                    aria-label="Topic"
                  >
                    <option value="">No topic</option>
                    <TopicOptions topics={projects} clients={clients} includeThemes={false} />
                  </select>
                  <select
                    className="input w-auto py-1"
                    value={t.client_id ?? ""}
                    onChange={(e) => (e.target.value ? patch({ client_id: Number(e.target.value) }) : patch({ clear_client: true }))}
                    aria-label="Client"
                  >
                    <option value="">No client</option>
                    {clients.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.name}
                      </option>
                    ))}
                  </select>
                  {(t.project_locked || t.status_locked || t.client_locked) && (
                    <button
                      className="text-xs text-brand-600 hover:underline dark:text-brand-400"
                      onClick={() => patch({ unlock_project: true, unlock_status: true, unlock_client: true })}
                      title="Undo what you set by hand (client, topic and status), and let WorkStation work them out again"
                    >
                      Let WorkStation decide again
                    </button>
                  )}
                  {t.web_url && (
                    <a href={t.web_url} target="_blank" rel="noreferrer" className="ml-auto text-sm font-medium text-brand-600 hover:underline dark:text-brand-400">
                      Open in {SOURCE_APP[t.source] ?? "Outlook"} ↗
                    </a>
                  )}
                  {t.source === "chat" && (
                    <button
                      type="button"
                      className={`btn-secondary px-3 py-1 text-sm ${t.web_url ? "" : "ml-auto"}`}
                      onClick={() => setTeamsReply(true)}
                      title="Have WorkStation's AI write your next message in this chat, for you to check"
                    >
                      ↩ Reply in Teams
                    </button>
                  )}
                  {!drafting && (
                    <button
                      type="button"
                      className={`btn-secondary px-3 py-1 text-sm ${t.web_url || t.source === "chat" ? "" : "ml-auto"}`}
                      onClick={() => setDrafting(true)}
                      title={t.source === "mail" ? "Have WorkStation's AI write a reply for you to check" : "Have WorkStation's AI write an email to the people in this conversation"}
                    >
                      ✉ {t.source === "mail" ? "Draft a reply" : "Write an email"}
                    </button>
                  )}
                </div>

                {drafting && <DraftEmail key={t.key} thread={t.key} isMail={t.source === "mail"} about={about} onClose={() => setDrafting(false)} />}
                {scheduling && (
                  <Schedule
                    thread={t.key}
                    onClose={() => {
                      setScheduling(false);
                      reload();
                    }}
                  />
                )}
                {teamsReply && <TeamsReply thread={t.key} title={t.title || "Chat"} about={about || undefined} webUrl={t.web_url} onClose={() => setTeamsReply(false)} />}

                {t.themes.length > 0 && (
                  <div className="flex flex-wrap items-center gap-1.5 text-xs">
                    <span className="muted">Themes:</span>
                    {t.themes.map((th) => (
                      <span key={th.id} className={`rounded px-1.5 py-0.5 ${KIND_STYLE.theme}`}>
                        <span aria-hidden># </span>
                        {th.name}
                      </span>
                    ))}
                  </div>
                )}

                <div className="card space-y-4 p-4">
                  <div>
                    <div className="eyebrow mb-1">
                      What matters {t.analysis_source === "heuristic" && <span className="normal-case">(quick read, not yet analysed)</span>}
                    </div>
                    <p className="reading text-sm">{t.summary || "No summary yet."}</p>
                  </div>
                  <List
                    title="Asked of you"
                    items={t.asks}
                    render={(a, i) => (
                      <li key={i} className={asideClass(a)}>
                        • {a.text} {a.from && <span className="muted">— {a.from}</span>} {a.due && !a.state && <span className="text-amber-600">(due {a.due})</span>}{" "}
                        {a.state ? <Aside state={a.state} /> : <CopilotButton onClick={() => setCopilot({ thread: t.key, text: a.text, kind: "asks", due: a.due, from: a.from })} />}
                      </li>
                    )}
                  />
                  <List
                    title="You said you'd"
                    items={t.my_commitments}
                    render={(a, i) => (
                      <li key={i} className={asideClass(a)}>
                        • {a.text} {a.due && !a.state && <span className="text-amber-600">(due {a.due})</span>}{" "}
                        {a.state ? <Aside state={a.state} /> : <CopilotButton onClick={() => setCopilot({ thread: t.key, text: a.text, kind: "mine", due: a.due })} />}
                      </li>
                    )}
                  />
                  <List
                    title="Others said they'd"
                    items={t.their_commitments}
                    render={(a, i) => (
                      <li key={i} className={asideClass(a)}>
                        • {a.text} {a.who && <span className="muted">— {a.who}</span>} {a.state && <Aside state={a.state} />}
                      </li>
                    )}
                  />
                  <List title="Decisions" items={t.decisions} render={(d, i) => <li key={i}>• {d}</li>} />
                </div>

                {(data?.files?.length ?? 0) > 0 && (
                  <FileList files={data!.files!} title="Files in this conversation" filters={false} limit={6} />
                )}

                <div>
                  <div className="mb-2 flex items-center justify-between">
                    <div className="eyebrow">Conversation ({items.length})</div>
                    {items.length > 15 && !showAll && (
                      <button className="text-xs text-brand-600 hover:underline dark:text-brand-400" onClick={() => setShowAll(true)}>
                        Show all {items.length}
                      </button>
                    )}
                  </div>
                  <div className="space-y-3">
                    {visible.map((i) => (
                      <div
                        key={i.id}
                        className={`rounded-lg border p-3 text-sm ${
                          i.from_me
                            ? "ml-8 border-brand-200 bg-brand-50 dark:border-brand-800 dark:bg-brand-950/40"
                            : "mr-8 border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-900/40"
                        }`}
                      >
                        <div className="mb-1 flex justify-between gap-2 text-xs text-slate-500 dark:text-slate-400">
                          <span className="font-semibold text-slate-700 dark:text-slate-200">{i.from_me ? "You" : i.sender_name}</span>
                          <span>{dateTime(i.ts)}</span>
                        </div>
                        <div className="whitespace-pre-wrap break-words leading-relaxed text-slate-700 dark:text-slate-200">
                          {i.body ? (i.body.length > 1500 ? i.body.slice(0, 1500) + "…" : i.body) : <span className="muted">(automated or no new text)</span>}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </>
  );
}
