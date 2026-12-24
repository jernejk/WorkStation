import { useDirectOutlook } from "../lib/outlook";
import NotConnected from "../components/NotConnected";
import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { useSearchParams } from "react-router-dom";
import { api, NoAnswer, NOT_ANSWERING } from "../api/client";
import { streamAsk, type AskFile, type AskMessage, type AskSession, type AskSessionDetail, type AskStep } from "../api/askTypes";
import LoadProblem from "../components/LoadProblem";
import Markdown from "../components/Markdown";
import { useDrawer } from "../components/ThreadDrawer";
import { useToast } from "../components/Toast";
import { useApi } from "../lib/useApi";

const STARTERS = [
  "What needs me today?",
  "What's outstanding on Kestrel?",
  "Summarise what happened while I was away this week",
  "Who am I waiting on?",
];

const NOT_SENT = "Your question may not have been sent, so it's back in the box below.";

function Spinner() {
  return (
    <span
      aria-hidden
      className="inline-block h-4 w-4 animate-spin rounded-full border-2 border-brand-200 border-t-brand-600 dark:border-brand-900 dark:border-t-brand-400"
    />
  );
}

function Steps({ steps, defaultOpen = false }: { steps: AskStep[]; defaultOpen?: boolean }) {
  if (!steps.length) return null;
  return (
    <details className="mt-2 text-xs text-slate-500 dark:text-slate-400" open={defaultOpen}>
      <summary className="cursor-pointer select-none hover:text-slate-700 dark:hover:text-slate-200">
        What I looked at ({steps.length})
      </summary>
      <ul className="mt-1 space-y-0.5 pl-4">
        {steps.map((s, i) => (
          <li key={i} className="list-disc">
            {s.label}
            {s.ms > 0 && <span className="text-slate-400 dark:text-slate-500"> · {(s.ms / 1000).toFixed(1)} s</span>}
          </li>
        ))}
      </ul>
    </details>
  );
}

const ACCEPT = ".docx,.docm,.pptx,.xlsx,.xlsm,.pdf,.txt,.md,.csv,.tsv,.json,.xml,.html,.yaml,.yml,.log,.vtt,.png,.jpg,.jpeg,.gif,.webp";

function FileChip({ f, onRemove, light = false }: { f: { name: string; kind?: string; busy?: boolean; error?: string }; onRemove?: () => void; light?: boolean }) {
  return (
    <span
      className={`inline-flex max-w-[16rem] items-center gap-1 rounded-full px-2.5 py-1 text-xs ${
        f.error
          ? "bg-red-50 text-red-700 dark:bg-red-950/40 dark:text-red-300"
          : light
            ? "bg-white/20 text-white"
            : "bg-slate-100 text-slate-700 dark:bg-slate-700 dark:text-slate-200"
      }`}
      title={f.error ?? f.name}
    >
      <span aria-hidden>{f.busy ? "⏳" : f.kind === "image" ? "🖼" : "📎"}</span>
      <span className="truncate">{f.error ? `${f.name}: ${f.error}` : f.name}</span>
      {onRemove && (
        <button type="button" className="ml-0.5 font-bold opacity-70 hover:opacity-100" onClick={onRemove} aria-label={`Remove ${f.name}`}>
          ×
        </button>
      )}
    </span>
  );
}

type Pending = { key: string; name: string; busy?: boolean; error?: string; file?: AskFile };

function readBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result));
    r.onerror = () => reject(r.error);
    r.readAsDataURL(file);
  });
}

function Bubble({ m }: { m: AskMessage }) {
  if (m.role === "user") {
    return (
      <div className="flex justify-end">
        <div className="max-w-[80%] whitespace-pre-wrap break-words rounded-2xl rounded-br-sm bg-brand-600 px-4 py-2 text-sm text-white dark:bg-brand-700">
          {m.content}
          {!!m.attachments?.length && (
            <div className="mt-2 flex flex-wrap gap-1.5">
              {m.attachments.map((a) => (
                <FileChip key={a.id} f={a} light />
              ))}
            </div>
          )}
        </div>
      </div>
    );
  }
  return (
    <div className="flex justify-start">
      <div className="max-w-[85%] break-words rounded-2xl rounded-bl-sm border border-slate-200 bg-white px-4 py-3 text-slate-800 dark:border-slate-700 dark:bg-slate-900/60 dark:text-slate-100">
        <Markdown text={m.content} />
        <Steps steps={m.steps} />
      </div>
    </div>
  );
}

/** Editing a conversation's name in place: Enter or leaving the box saves, Escape cancels. */
function RenameBox({ value, onSave, onCancel, className }: { value: string; onSave: (title: string) => void; onCancel: () => void; className?: string }) {
  const [text, setText] = useState(value);
  const done = useRef(false);
  const finish = (save: boolean) => {
    if (done.current) return;
    done.current = true;
    const t = text.trim();
    if (save && t && t !== value) onSave(t);
    else onCancel();
  };
  return (
    <input
      autoFocus
      aria-label="Conversation name"
      maxLength={200}
      className={`input min-w-0 ${className ?? ""}`}
      value={text}
      onFocus={(e) => e.target.select()}
      onChange={(e) => setText(e.target.value)}
      onKeyDown={(e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          finish(true);
        } else if (e.key === "Escape") {
          e.preventDefault();
          finish(false);
        }
      }}
      onBlur={() => finish(true)}
    />
  );
}

/** The Ask page, or (with projectId or clientId) a topic's or client's Ask tab: its own conversations, answered about it. */
export default function AskPage({ projectId, clientId }: { projectId?: number; clientId?: number } = {}) {
  const scoped = !!(projectId || clientId);
  const direct = useDirectOutlook();
  const [params, setParams0] = useSearchParams();
  // Only touch "session", so a topic page keeps its tab.
  const setParams = (next: { session?: string }) =>
    setParams0((p) => {
      const out = new URLSearchParams(p);
      if (next.session) out.set("session", next.session);
      else out.delete("session");
      return out;
    });
  const sessionId = params.get("session") ? Number(params.get("session")) : null;
  const sessions = useApi<AskSession[]>(
    projectId ? `/api/ask/sessions?project_id=${projectId}` : clientId ? `/api/ask/sessions?client_id=${clientId}` : "/api/ask/sessions",
  );
  const [loaded, setDetail] = useState<AskSessionDetail | null>(null);
  const detail = loaded?.session.id === sessionId ? loaded : null; // never another conversation's messages
  const [input, setInput] = useState("");
  // The conversation being answered here. `made` is one just made for the question, until its address is open.
  const [asking, setAsking] = useState<{ id: number | null; made?: number } | null>(null);
  const busy = !!asking;
  const here = !!asking && (sessionId === asking.id || sessionId === asking.made);
  // Asked before this page was opened, in another window, or here before the connection dropped.
  const working = !here && !!detail?.answering;
  // An answer asked for here arrives by itself. Otherwise read what WorkStation has, again and again while it's working.
  const chat = useApi<AskSessionDetail>(sessionId && !(here && detail) ? `/api/ask/sessions/${sessionId}` : null, working ? 3000 : 0);
  const [status, setStatus] = useState<string | null>(null);
  const [waiting, setWaiting] = useState<string | null>(null);
  const [answered, setAnswered] = useState(false);
  const waitingHere = (busy && !answered) || (working && !chat.error);
  const [liveSteps, setLiveSteps] = useState<string[]>([]);
  const [problem, setProblem] = useState<{ id: number | null; text: string } | null>(null); // why there's no answer
  const [down, setDown] = useState(false); // a question couldn't be sent
  const [files, setFiles] = useState<Pending[]>([]);
  const [dragging, setDragging] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const stream = useRef<AbortController | null>(null);
  const { open } = useDrawer();
  const notify = useToast();

  useEffect(() => {
    if (chat.data) setDetail(chat.data);
  }, [chat.data]);

  useEffect(() => setDown(false), [sessions.loadedAt, chat.loadedAt]); // it's answering again

  // Opening another conversation stops listening here. WorkStation still finishes the answer, so it's there on coming back.
  useEffect(() => {
    if (!asking) return;
    if (asking.made && asking.made === sessionId) setAsking({ id: sessionId });
    else if (!here) stream.current?.abort();
  }, [asking, here, sessionId]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [detail?.messages.length, status]);

  function select(id: number | null) {
    setParams(id ? { session: String(id) } : {});
    // Not while renaming: a double-click to rename starts with a click that selects.
    setTimeout(() => !renamingRef.current && inputRef.current?.focus(), 0);
  }

  async function remove(s: AskSession) {
    if (!window.confirm(`Delete “${s.title}”?`)) return;
    try {
      await api.del(`/api/ask/sessions/${s.id}`);
      if (s.id === sessionId) setParams({});
    } catch (e) {
      notify((e as Error).message, { kind: "error" });
    }
    sessions.reload();
  }

  const [renaming, setRenaming] = useState<{ id: number; where: "list" | "header" } | null>(null);
  const renamingRef = useRef(renaming);
  renamingRef.current = renaming;

  async function rename(id: number, title: string) {
    setRenaming(null);
    try {
      const s = await api.patch<AskSession>(`/api/ask/sessions/${id}`, { title });
      setDetail((d) => (d && d.session.id === id ? { ...d, session: { ...d.session, ...s } } : d));
    } catch (e) {
      notify((e as Error).message, { kind: "error" });
    }
    sessions.reload();
  }

  async function attach(list: FileList | File[]) {
    for (const file of Array.from(list).slice(0, 10)) {
      const key = `${file.name}-${file.size}-${Math.random()}`;
      setFiles((fs) => [...fs, { key, name: file.name, busy: true }]);
      try {
        if (file.size > 15 * 1024 * 1024) throw new Error("over 15 MB");
        const data = await readBase64(file);
        const got = await api.post<AskFile>("/api/ask/attachments", { name: file.name, data });
        setFiles((fs) => fs.map((x) => (x.key === key ? { key, name: got.name, file: got } : x)));
      } catch (e) {
        setFiles((fs) => fs.map((x) => (x.key === key ? { key, name: file.name, error: (e as Error).message } : x)));
      }
    }
    inputRef.current?.focus();
  }

  const ready = files.filter((f) => f.file).map((f) => f.file!.id);
  const uploading = files.some((f) => f.busy);

  /** Ask a question, or `again` one that got no answer. It's already in the conversation, so WorkStation doesn't add it twice. */
  async function send(text: string, again?: AskMessage) {
    const content = again?.content ?? (text.trim() || (ready.length ? "Summarise the attached file" + (ready.length > 1 ? "s" : "") + "." : ""));
    if (!content || busy || working || uploading) return;
    const ids = again ? (again.attachments ?? []).map((a) => a.id) : ready;
    const held = files;
    // WorkStation never got it, so it's ready to send again, before anything typed since.
    const putBack = () => {
      setInput((typed) => [text, typed].filter(Boolean).join("\n\n"));
      setFiles((added) => [...held, ...added]);
    };
    inputRef.current?.focus(); // the button that was pressed goes away or stops working
    if (!again) {
      setFiles([]);
      setInput("");
    }
    setAsking({ id: sessionId });
    setProblem(null);
    setDown(false);
    setStatus("Starting…");
    setWaiting(null);
    setAnswered(false);
    setLiveSteps([]);
    const listening = new AbortController();
    stream.current = listening;
    let sid = sessionId;
    let asked = !!again; // WorkStation has the question
    let finished = false; // it has answered, or said why it can't
    const update = (change: (d: AskSessionDetail) => AskSessionDetail) => setDetail((d) => (d?.session.id === sid ? change(d) : d));
    const add = (m: AskMessage) => update((d) => (d.messages.some((x) => x.id === m.id) ? d : { ...d, messages: [...d.messages, m] }));
    try {
      if (!sid) {
        const s = await api.post<AskSession>("/api/ask/sessions", projectId ? { project_id: projectId } : clientId ? { client_id: clientId } : {});
        if (listening.signal.aborted) return putBack(); // another conversation was opened meanwhile
        sid = s.id;
        setDetail({ session: s, messages: [] });
        setAsking({ id: null, made: s.id });
        setParams({ session: String(s.id) });
      }
      await streamAsk(sid, content, (e) => {
        if (e.event === "session") {
          update((d) => ({ ...d, session: e.data }));
          sessions.reload();
        } else if (e.event === "user") {
          asked = true;
          add(e.data);
        } else if (e.event === "status") {
          setStatus(e.data.text);
          if (e.data.text !== "Thinking…") setLiveSteps((s) => [...s, e.data.text.replace(/…$/, "")]);
        } else if (e.event === "waiting") {
          setWaiting(e.data.text);
        } else if (e.event === "message") {
          finished = true;
          add(e.data);
          setAnswered(true); // WorkStation may still be naming the conversation; the answer is in
        } else if (e.event === "error") {
          finished = true;
          setProblem({ id: sid, text: e.data.message });
        }
      }, listening.signal, ids);
      asked = true;
    } catch (e) {
      if (listening.signal.aborted) return;
      const dropped = e instanceof NoAnswer;
      if (!asked) {
        putBack();
        setDown(dropped);
      }
      if (!asked || !dropped) setProblem({ id: sid, text: dropped ? NOT_SENT : (e as Error).message });
    } finally {
      // When the connection drops, WorkStation carries on with the answer. Take it that it is until it says otherwise.
      update((d) => ({ ...d, answering: asked && !finished }));
      setAsking(null);
      setStatus(null);
      sessions.reload();
    }
  }

  function onKey(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      send(input);
    }
  }

  const messages = detail?.messages ?? [];
  const session = detail?.session;
  const last = messages[messages.length - 1];
  const unanswered = !here && !working && last?.role === "user" ? last : null;
  const trouble = problem?.id === sessionId ? problem.text : unanswered && "This question didn't get an answer.";
  const notAnswering = chat.error ?? (down ? NOT_ANSWERING : null);

  return (
    <>
    {!scoped && (
      <div className="mb-4">
        <h1 className="text-2xl font-bold">Ask</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Ask questions in plain English across everything WorkStation has: mail, Teams, meetings, files, Engage, tasks and notes, plus Microsoft 365
          Copilot search. Conversations are kept so you can follow up. To ask about one client or topic only, use the Ask tab on its page.
        </p>
          <NotConnected what="Teams, files, tasks, Viva Engage, OneNote and Microsoft 365 Copilot search" />
      </div>
    )}
    <div className={`flex ${scoped ? "h-[72vh]" : "h-[calc(100vh-10rem)]"} min-h-[480px] gap-6`}>
      <aside className="card flex w-72 shrink-0 flex-col overflow-hidden" aria-label="Ask conversations">
        <div className="border-b border-slate-200 p-3 dark:border-slate-700">
          <button type="button" className="btn-primary w-full" onClick={() => select(null)}>
            New conversation
          </button>
        </div>
        <ul className="flex-1 space-y-0.5 overflow-y-auto p-2">
          {!sessions.data && (
            <li className="muted text-sm">
              {sessions.loading && <p className="px-2 py-3">Loading…</p>}
              <LoadProblem error={sessions.error === notAnswering ? null : sessions.error} reload={sessions.reload} />
            </li>
          )}
          {sessions.data?.length === 0 && <li className="muted px-2 py-3 text-sm">No conversations yet.</li>}
          {sessions.data?.map((s) => (
            <li key={s.id} className="group flex items-center gap-1">
              {renaming?.id === s.id && renaming.where === "list" ? (
                <RenameBox value={s.title} className="flex-1 py-1.5 text-sm" onSave={(t) => rename(s.id, t)} onCancel={() => setRenaming(null)} />
              ) : (
              <button
                type="button"
                onClick={(e) => e.detail < 2 && select(s.id)}
                onDoubleClick={() => setRenaming({ id: s.id, where: "list" })}
                aria-current={s.id === sessionId ? "page" : undefined}
                className={`min-w-0 flex-1 truncate rounded-lg px-3 py-2 text-left text-sm ${
                  s.id === sessionId
                    ? "bg-brand-50 font-semibold text-brand-700 dark:bg-brand-950/50 dark:text-brand-300"
                    : "text-slate-700 hover:bg-slate-100 dark:text-slate-200 dark:hover:bg-slate-700"
                }`}
                title={`${s.title}\nDouble-click to rename`}
              >
                {s.title}
              </button>
              )}
              <button
                type="button"
                onClick={() => setRenaming({ id: s.id, where: "list" })}
                aria-label={`Rename conversation ${s.title}`}
                title="Rename"
                className="rounded px-1.5 py-1 text-xs text-slate-400 opacity-0 hover:bg-slate-100 hover:text-slate-700 focus:opacity-100 group-hover:opacity-100 dark:text-slate-500 dark:hover:bg-slate-700 dark:hover:text-slate-200"
              >
                ✎
              </button>
              <button
                type="button"
                onClick={() => remove(s)}
                aria-label={`Delete conversation ${s.title}`}
                className="rounded px-2 py-1 text-xs text-slate-400 opacity-60 hover:bg-red-50 hover:text-red-600 focus:opacity-100 group-hover:opacity-100 dark:text-slate-500 dark:hover:bg-red-950/40 dark:hover:text-red-400"
              >
                ✕
              </button>
            </li>
          ))}
        </ul>
      </aside>

      <section className="card flex min-w-0 flex-1 flex-col overflow-hidden" aria-label="Chat">
        <header className="flex items-center justify-between gap-3 border-b border-slate-200 px-5 py-3 dark:border-slate-700">
          <div className="min-w-0 flex-1">
            <div className="eyebrow">Ask WorkStation</div>
            {session && renaming?.id === session.id && renaming.where === "header" ? (
              <RenameBox value={session.title} className="mt-0.5 w-full text-lg font-bold" onSave={(t) => rename(session.id, t)} onCancel={() => setRenaming(null)} />
            ) : (
              <div className="group flex min-w-0 items-center gap-1.5">
                <h1 className="truncate text-lg font-bold text-slate-900 dark:text-white">{session?.title || "New conversation"}</h1>
                {session && (
                  <button
                    type="button"
                    onClick={() => setRenaming({ id: session.id, where: "header" })}
                    aria-label="Rename this conversation"
                    title="Rename"
                    className="shrink-0 rounded px-1.5 py-0.5 text-sm text-slate-400 opacity-60 hover:bg-slate-100 hover:text-slate-700 focus:opacity-100 group-hover:opacity-100 dark:hover:bg-slate-700 dark:hover:text-slate-200"
                  >
                    ✎
                  </button>
                )}
              </div>
            )}
          </div>
          {session?.thread_key && (
            <button type="button" className="btn-secondary shrink-0 px-3 py-1" onClick={() => open(session.thread_key!)}>
              Open conversation
            </button>
          )}
        </header>

        <div className="flex-1 space-y-4 overflow-y-auto px-5 py-5" aria-live="polite">
          {!!sessionId && !detail && chat.loading && <p className="muted text-sm">Loading…</p>}
          {messages.length === 0 && !busy && (!sessionId || detail) && (
            <div className="mx-auto max-w-xl py-10 text-center">
              <p className="text-base font-semibold text-slate-800 dark:text-slate-100">What do you want to know?</p>
              <p className="muted mt-1 text-sm">
                I check your conversations, clients, topics and calendar first, then {direct ? "Outlook" : "Microsoft 365"} if I need to. I can't send or change anything.
              </p>
              <div className="mt-5 grid gap-2 sm:grid-cols-2">
                {STARTERS.map((q) => (
                  <button
                    key={q}
                    type="button"
                    onClick={() => send(q)}
                    className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-left text-sm text-slate-700 hover:border-brand-400 hover:bg-brand-50 dark:border-slate-700 dark:bg-slate-900/40 dark:text-slate-200 dark:hover:border-brand-500 dark:hover:bg-brand-950/40"
                  >
                    {q}
                  </button>
                ))}
              </div>
            </div>
          )}
          {messages.map((m) => (
            <Bubble key={m.id} m={m} />
          ))}
          {(here ? !answered && !trouble : working && !chat.error) && (
            <div className="flex justify-start" role="status">
              <div className="max-w-[85%] rounded-2xl rounded-bl-sm border border-slate-200 bg-white px-4 py-3 text-sm dark:border-slate-700 dark:bg-slate-900/60">
                <div className="flex items-center gap-2 text-slate-700 dark:text-slate-200">
                  <Spinner />
                  <span>{here ? waiting || status || "Working…" : "Still working on the answer…"}</span>
                </div>
                {here && liveSteps.length > 0 && (
                  <Steps steps={liveSteps.map((label) => ({ tool: "", args: {}, label, ms: 0 }))} defaultOpen />
                )}
              </div>
            </div>
          )}
          {trouble && !notAnswering && (
            <div
              role="alert"
              className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded-lg border border-red-200 bg-red-50 px-4 py-2 text-sm text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300"
            >
              <span className="min-w-0 flex-1 basis-40 break-words">{trouble}</span>
              {unanswered && (
                <button type="button" className="btn-secondary shrink-0 px-3 py-1" onClick={() => send("", unanswered)}>
                  Try again
                </button>
              )}
            </div>
          )}
          <LoadProblem error={notAnswering} reload={() => Promise.all([chat.reload(), sessions.reload()])} />
          <div ref={endRef} />
        </div>

        <form
          className={`border-t border-slate-200 p-4 dark:border-slate-700 ${dragging ? "bg-brand-50 dark:bg-brand-950/40" : ""}`}
          onSubmit={(e) => {
            e.preventDefault();
            send(input);
          }}
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            if (e.dataTransfer.files.length) attach(e.dataTransfer.files);
          }}
        >
          {files.length > 0 && (
            <div className="mb-2 flex flex-wrap gap-1.5" aria-label="Attached files">
              {files.map((f) => (
                <FileChip key={f.key} f={{ ...f, kind: f.file?.kind }} onRemove={() => setFiles((fs) => fs.filter((x) => x.key !== f.key))} />
              ))}
            </div>
          )}
          <div className="flex items-end gap-3">
          <input
            ref={fileRef}
            type="file"
            multiple
            accept={ACCEPT}
            className="hidden"
            onChange={(e) => {
              if (e.target.files?.length) attach(e.target.files);
              e.target.value = "";
            }}
          />
          <button
            type="button"
            className="btn-secondary h-[2.75rem] px-3"
            onClick={() => fileRef.current?.click()}
            title="Attach files: Word, PowerPoint, Excel, PDF, text or images (or drop them here)"
            aria-label="Attach files"
          >
            📎
          </button>
          <label htmlFor="ask-input" className="sr-only">
            Your question
          </label>
          <textarea
            id="ask-input"
            ref={inputRef}
            rows={2}
            className="input min-h-[2.75rem] flex-1 resize-y"
            placeholder="Ask about your work… (Enter to send, Shift+Enter for a new line; drop files to attach)"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={onKey}
          />
          <button type="submit" className="btn-primary inline-flex items-center gap-2" disabled={busy || working || uploading || (!input.trim() && !ready.length)}>
            {waitingHere && <Spinner />}
            {waitingHere ? "Working…" : uploading ? "Reading…" : "Send"}
          </button>
          </div>
        </form>
      </section>
    </div>
    </>
  );
}
