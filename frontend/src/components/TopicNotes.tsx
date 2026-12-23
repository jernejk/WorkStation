import { useRef, useState } from "react";
import { api } from "../api/client";
import { ago } from "../lib/format";
import { useApi } from "../lib/useApi";
import EmptyState from "./EmptyState";
import LoadProblem from "./LoadProblem";
import Markdown from "./Markdown";

const TOOLS: { label: string; title: string; wrap: [string, string]; line?: boolean }[] = [
  { label: "B", title: "Bold", wrap: ["**", "**"] },
  { label: "I", title: "Italic", wrap: ["_", "_"] },
  { label: "H", title: "Heading", wrap: ["### ", ""], line: true },
  { label: "•", title: "Bulleted list", wrap: ["- ", ""], line: true },
  { label: "1.", title: "Numbered list", wrap: ["1. ", ""], line: true },
  { label: "🔗", title: "Link", wrap: ["[", "](https://)"] },
];

/** Wrap the selection (or each selected line) in Markdown, keeping the cursor where you'd expect. */
function format(el: HTMLTextAreaElement, t: (typeof TOOLS)[number], set: (v: string) => void) {
  const { selectionStart: a, selectionEnd: b, value } = el;
  let next: string, cursor: number;
  if (t.line) {
    const start = value.lastIndexOf("\n", a - 1) + 1;
    const lines = value.slice(start, b).split("\n").map((l, i) => (t.label === "1." ? `${i + 1}. ` : t.wrap[0]) + l);
    const block = lines.join("\n");
    next = value.slice(0, start) + block + value.slice(b);
    cursor = start + block.length;
  } else {
    const sel = value.slice(a, b) || (t.label === "🔗" ? "text" : "");
    next = value.slice(0, a) + t.wrap[0] + sel + t.wrap[1] + value.slice(b);
    cursor = a + t.wrap[0].length + sel.length;
  }
  set(next);
  requestAnimationFrame(() => {
    el.focus();
    el.setSelectionRange(cursor, cursor);
  });
}

export interface TopicItem {
  id: number;
  kind: "note" | "link";
  title: string | null;
  url: string | null;
  text: string | null;
  created_at: string | null;
  updated_at: string | null;
}

type Draft = { kind: "note" | "link"; title: string; url: string; text: string };
const EMPTY: Draft = { kind: "note", title: "", url: "", text: "" };

function Editor({ initial, onSave, onCancel }: { initial: Draft; onSave: (d: Draft) => Promise<void>; onCancel?: () => void }) {
  const [d, setD] = useState(initial);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [preview, setPreview] = useState(false);
  const area = useRef<HTMLTextAreaElement>(null);
  const ok = d.kind === "link" ? /^https?:\/\//i.test(d.url.trim()) : !!(d.text.trim() || d.title.trim());
  return (
    <form
      className="space-y-2"
      onSubmit={async (e) => {
        e.preventDefault();
        if (!ok) return;
        setBusy(true);
        setErr(null);
        try {
          await onSave(d);
          setD({ ...EMPTY, kind: d.kind });
        } catch (x) {
          setErr((x as Error).message);
        } finally {
          setBusy(false);
        }
      }}
    >
      <div className="flex flex-wrap gap-2" role="group" aria-label="Kind">
        {(["note", "link"] as const).map((k) => (
          <button
            key={k}
            type="button"
            aria-pressed={d.kind === k}
            onClick={() => setD({ ...d, kind: k })}
            className={`rounded-full px-3 py-1 text-xs font-medium ${
              d.kind === k ? "bg-brand-600 text-white dark:bg-brand-500" : "bg-slate-100 text-slate-700 dark:bg-slate-700 dark:text-slate-200"
            }`}
          >
            {k === "note" ? "Note" : "Link"}
          </button>
        ))}
      </div>
      {d.kind === "link" && (
        <input className="input" aria-label="Address" placeholder="https://…" value={d.url} onChange={(e) => setD({ ...d, url: e.target.value })} />
      )}
      <input className="input" aria-label="Title" placeholder={d.kind === "link" ? "Title (optional)" : "Title (optional)"} value={d.title} onChange={(e) => setD({ ...d, title: e.target.value })} />
      <div className="flex flex-wrap items-center gap-1" role="toolbar" aria-label="Formatting">
        {TOOLS.map((t) => (
          <button
            key={t.title}
            type="button"
            title={t.title}
            aria-label={t.title}
            disabled={preview}
            onClick={() => area.current && format(area.current, t, (text) => setD((x) => ({ ...x, text })))}
            className="h-7 min-w-7 rounded border border-slate-200 px-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-100 disabled:opacity-40 dark:border-slate-600 dark:text-slate-200 dark:hover:bg-slate-700"
          >
            {t.label}
          </button>
        ))}
        <button type="button" className="ml-auto text-xs text-brand-700 hover:underline dark:text-brand-300" onClick={() => setPreview(!preview)}>
          {preview ? "Edit" : "Preview"}
        </button>
      </div>
      {preview ? (
        <div className="reading min-h-[14rem] rounded-lg border border-slate-200 p-3 text-sm dark:border-slate-600">
          {d.text.trim() ? <Markdown text={d.text} /> : <span className="muted">Nothing to preview.</span>}
        </div>
      ) : (
        <textarea
          ref={area}
          className="input min-h-[14rem] resize-y font-[inherit]"
          aria-label={d.kind === "link" ? "Why it matters" : "Note"}
          placeholder={d.kind === "link" ? "Why it matters (optional)" : "What I want to remember about this. Markdown works: **bold**, _italic_, - lists, [links](https://…)"}
          value={d.text}
          onChange={(e) => setD({ ...d, text: e.target.value })}
          onKeyDown={(e) => {
            if ((e.ctrlKey || e.metaKey) && (e.key === "b" || e.key === "i")) {
              e.preventDefault();
              format(e.currentTarget, TOOLS[e.key === "b" ? 0 : 1], (text) => setD((x) => ({ ...x, text })));
            }
          }}
        />
      )}
      <div className="flex gap-2">
        <button className="btn-primary" disabled={!ok || busy}>
          {busy ? "Saving…" : "Save"}
        </button>
        {onCancel && (
          <button type="button" className="btn-secondary" onClick={onCancel}>
            Cancel
          </button>
        )}
      </div>
      {err && <p className="text-sm text-red-600">{err}</p>}
    </form>
  );
}

/** My own notes and links on a topic, or on a client (#113). Ask on it uses them too. */
export default function TopicNotes({ projectId, clientId }: { projectId?: number; clientId?: number }) {
  const path = clientId ? `/api/clients/${clientId}/items` : `/api/projects/${projectId}/items`;
  const { data, error, loadedAt, reload } = useApi<TopicItem[]>(path);
  const [editing, setEditing] = useState<number | null>(null);
  const toDraft = (i: TopicItem): Draft => ({ kind: i.kind, title: i.title ?? "", url: i.url ?? "", text: i.text ?? "" });
  return (
    <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,3fr)_minmax(24rem,2fr)]">
      <section className="card" aria-label="Notes and links">
        <LoadProblem className="m-4" error={error} loadedAt={loadedAt} reload={reload} />
        {!data ? (
          !error && <p className="p-4 text-sm muted">Loading…</p>
        ) : data.length ? (
          <ul className="divide-y divide-slate-100 dark:divide-slate-700/60">
            {data.map((i) => (
              <li key={i.id} className="px-4 py-3 text-sm">
                {editing === i.id ? (
                  <Editor
                    initial={toDraft(i)}
                    onCancel={() => setEditing(null)}
                    onSave={async (d) => {
                      await api.put(`${path}/${i.id}`, d);
                      setEditing(null);
                      reload();
                    }}
                  />
                ) : (
                  <div className="flex items-start gap-3">
                    <span aria-hidden className="mt-0.5 text-base">{i.kind === "link" ? "🔗" : "📝"}</span>
                    <div className="min-w-0 flex-1">
                      {i.kind === "link" ? (
                        <a href={i.url!} target="_blank" rel="noreferrer" className="break-words font-medium text-brand-700 hover:underline dark:text-brand-300">
                          {i.title || i.url} ↗
                        </a>
                      ) : (
                        i.title && <div className="font-medium">{i.title}</div>
                      )}
                      {i.text && (
                        <div className="reading mt-0.5 text-slate-700 dark:text-slate-300">
                          <Markdown text={i.text} />
                        </div>
                      )}
                      <div className="mt-1 text-xs muted">{i.updated_at ? `edited ${ago(i.updated_at)}` : `added ${ago(i.created_at)}`}</div>
                    </div>
                    <div className="flex shrink-0 gap-2 text-xs">
                      <button type="button" className="text-slate-500 hover:underline" onClick={() => setEditing(i.id)} aria-label={`Edit ${i.title || i.kind}`}>
                        Edit
                      </button>
                      <button
                        type="button"
                        className="text-red-600 hover:underline"
                        aria-label={`Delete ${i.title || i.kind}`}
                        onClick={async () => {
                          if (!window.confirm("Delete this?")) return;
                          await api.del(`${path}/${i.id}`);
                          reload();
                        }}
                      >
                        Delete
                      </button>
                    </div>
                  </div>
                )}
              </li>
            ))}
          </ul>
        ) : (
          <div className="p-4">
            <EmptyState>No notes or links yet.</EmptyState>
          </div>
        )}
      </section>
      <section className="card p-4" aria-label="Add a note or link">
        <h2 className="mb-1 text-sm font-semibold">Add</h2>
        <p className="mb-3 text-xs muted">Kept on this machine. Ask on this {clientId ? "client" : "topic"} reads them too.</p>
        <Editor
          initial={EMPTY}
          onSave={async (d) => {
            await api.post(path, d);
            reload();
          }}
        />
      </section>
    </div>
  );
}
