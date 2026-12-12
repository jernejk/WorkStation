import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api } from "../api/client";
import Waiting from "./Waiting";

type Tool = "chat" | "cowork";
interface Drafted {
  tool: Tool;
  why: string | null;
  prompt: string;
  links: { name: string; url: string; kind: string }[];
  chat_url: string;
  cowork_url: string;
}
export interface CopilotTask {
  thread: string;
  text: string;
  kind: "asks" | "mine";
  due?: string | null;
  from?: string | null;
}

const TOOL_LABEL: Record<Tool, string> = { chat: "Copilot Chat", cowork: "Cowork" };

// As in copilot_prompt._with_links, a longer path, query or file name isn't the same link.
function hasLink(text: string, url: string) {
  if (text.includes(`](${url})`) || text.includes(`<${url}>`)) return true;
  const literal = url.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  return new RegExp(String.raw`(?:^|[\s\["']|(?<!\])\()${literal}(?=[)>\]"'.,;:!?]*(?:\s|$))`).test(text);
}

async function writePrompt(text: string) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

function openTab(url: string) {
  // Opening with "noopener" returns null even on success. Detach the blank tab before it navigates.
  let tab: Window | null = null;
  try {
    tab = window.open("", "_blank");
    if (!tab || tab.closed) return false;
    tab.opener = null;
    tab.location.replace(url);
    return true;
  } catch {
    tab?.close();
    return false;
  }
}

/** "✨ Copilot" chip for an ask WorkStation thinks Copilot could help with. */
export function CopilotChip({ tool, onClick }: { tool: Tool; onClick: () => void }) {
  return (
    <button
      type="button"
      tabIndex={-1}
      onClick={(e) => {
        e.stopPropagation();
        onClick();
      }}
      title={`${TOOL_LABEL[tool]} could help with this: start it with a ready-made prompt`}
      className="shrink-0 rounded-full bg-violet-50 px-2 py-0.5 text-[11px] font-medium text-violet-700 hover:bg-violet-100 dark:bg-violet-900/40 dark:text-violet-200"
    >
      ✨ {TOOL_LABEL[tool]}
    </button>
  );
}

/** The Start in Copilot dialog: why, the suggested prompt to copy, and buttons to open Copilot Chat or Cowork. */
export function StartInCopilot({ task, onClose }: { task: CopilotTask; onClose: () => void }) {
  const [d, setD] = useState<Drafted | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [n, setN] = useState(0);
  const key = JSON.stringify(task);

  useEffect(() => {
    let live = true;
    setD(null);
    setErr(null);
    api
      .post<Drafted>("/api/copilot/prompt", JSON.parse(key))
      .then((r) => live && setD(r))
      .catch((e) => live && setErr(e instanceof Error ? e.message : String(e)));
    return () => {
      live = false;
    };
  }, [key, n]);
  useEffect(() => {
    const esc = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [onClose]);

  return createPortal(
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4" onMouseDown={onClose}>
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="copilot-h"
        className="max-h-full w-full max-w-2xl space-y-3 overflow-y-auto rounded-xl border border-slate-200 bg-white p-5 shadow-2xl dark:border-slate-600 dark:bg-slate-800"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 id="copilot-h" className="text-lg font-semibold">
              ✨ Start in {d ? TOOL_LABEL[d.tool] : "Copilot"}
            </h2>
            <p className="mt-0.5 text-sm muted">{task.text}</p>
          </div>
          <button type="button" className="text-slate-400 hover:text-slate-700 dark:hover:text-slate-200" onClick={onClose} aria-label="Close">
            ✕
          </button>
        </div>
        {err && <p className="text-sm text-red-600">{err}</p>}
        {!d && !err && <Waiting steps={["Reading the conversation…", "Gathering the files and links that go with it…", "Writing a prompt for Copilot…"]} />}
        {d && <PromptEditor draft={d} rewrite={() => setN((x) => x + 1)} />}
      </div>
    </div>,
    document.body,
  );
}

function PromptEditor({ draft, rewrite }: { draft: Drafted; rewrite: () => void }) {
  const [prompt, setPrompt] = useState(draft.prompt);
  const [addMissing, setAddMissing] = useState(true);
  const [copyState, setCopyState] = useState<"idle" | "copying" | "copied" | "failed">("idle");
  const [tab, setTab] = useState<{ tool: Tool; opened: boolean } | null>(null);
  const editor = useRef<HTMLTextAreaElement>(null);
  const missing = draft.links.filter((link) => !hasLink(prompt, link.url));
  const included = addMissing ? draft.links : draft.links.filter((link) => !missing.includes(link));
  const busy = copyState === "copying";
  const other = draft.tool === "cowork" ? "chat" : "cowork";
  const url = (tool: Tool) => tool === "cowork" ? draft.cowork_url : draft.chat_url;

  useEffect(() => {
    if (copyState === "failed") {
      editor.current?.focus();
      editor.current?.select();
    }
  }, [copyState]);

  function clearResult() {
    setCopyState("idle");
    setTab(null);
  }

  async function copy(tool?: Tool) {
    const refs = addMissing ? missing.map((link) => `- ${link.name}: ${link.url}`) : [];
    const heading = prompt.includes("\nSources:\n") ? "\n" : "\n\nSources:\n";
    const text = refs.length ? prompt + heading + refs.join("\n") : prompt;
    setPrompt(text);
    setCopyState("copying");
    // Start both on the click. Waiting for the clipboard first can cost the browser's permission to open a tab.
    const writing = writePrompt(text);
    setTab(tool ? { tool, opened: openTab(url(tool)) } : null);
    setCopyState((await writing) ? "copied" : "failed");
  }

  return (
    <>
      {draft.why && <p className="rounded-lg bg-violet-50 px-3 py-2 text-sm text-violet-900 dark:bg-violet-900/30 dark:text-violet-100">{draft.why}</p>}
      <label className="block text-xs font-semibold uppercase tracking-wider text-slate-600 dark:text-slate-300" htmlFor="copilot-prompt">
        {copyState === "failed" ? "Copy the prompt manually" : "Suggested prompt (edit it if you like)"}
      </label>
      {copyState === "failed" && (
        <p role="alert" className="text-sm text-red-700 dark:text-red-300">
          WorkStation couldn’t copy the prompt. Select all the text in the box and press Ctrl+C.
        </p>
      )}
      <textarea
        ref={editor}
        id="copilot-prompt"
        className="input h-72 max-h-[40vh] w-full font-mono text-xs leading-relaxed"
        value={prompt}
        readOnly={busy}
        onChange={(e) => {
          setPrompt(e.target.value);
          clearResult();
        }}
      />
      {missing.length > 0 && (
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={addMissing} disabled={busy} onChange={(e) => {
            setAddMissing(e.target.checked);
            clearResult();
          }} />
          Add {missing.length} missing {missing.length === 1 ? "link" : "links"} when I copy
        </label>
      )}
      {included.length > 0 && <p className="break-words text-xs muted">Links to copy: {included.map((l) => l.name).join(" · ")}</p>}
      <div className="flex flex-wrap items-center gap-2 pt-1">
        <button type="button" className="btn-primary" disabled={busy} onClick={() => copy(draft.tool)}>
          Copy and open {TOOL_LABEL[draft.tool]} ↗
        </button>
        <button type="button" className="btn-secondary" disabled={busy} onClick={() => copy()}>
          Copy
        </button>
        <button type="button" className="btn-secondary" disabled={busy} onClick={() => copy(other)}>
          Use {TOOL_LABEL[other]} instead ↗
        </button>
        <span className="flex-1" />
        <button type="button" className="text-xs text-brand-700 hover:underline dark:text-brand-300" onClick={rewrite}>
          Write it again
        </button>
      </div>
      <p role="status" className="text-sm">
        {busy && "Copying… "}
        {copyState === "copied" && "Prompt copied. "}
        {tab && (tab.opened ? <>Opened a tab for {TOOL_LABEL[tab.tool]}.</> : (
          <>The tab didn’t open. <a className="underline" href={url(tab.tool)} target="_blank" rel="noopener noreferrer">Open {TOOL_LABEL[tab.tool]} ↗</a></>
        ))}
      </p>
      <p className="text-xs muted">Paste the prompt into {TOOL_LABEL[tab?.tool ?? draft.tool]} and press send. WorkStation never sends anything for you.</p>
    </>
  );
}
