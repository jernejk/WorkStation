import { useEffect, useState } from "react";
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
  const [prompt, setPrompt] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [n, setN] = useState(0);
  const key = JSON.stringify(task);

  useEffect(() => {
    let live = true;
    setD(null);
    setErr(null);
    api
      .post<Drafted>("/api/copilot/prompt", JSON.parse(key))
      .then((r) => live && (setD(r), setPrompt(r.prompt)))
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

  async function copy() {
    await navigator.clipboard.writeText(prompt);
    setCopied(true);
    setTimeout(() => setCopied(false), 2500);
  }
  async function copyAndOpen(tool: Tool) {
    await copy();
    if (d) window.open(tool === "cowork" ? d.cowork_url : d.chat_url, "_blank", "noopener");
  }
  const other: Tool = d?.tool === "cowork" ? "chat" : "cowork";

  return createPortal(
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4" onMouseDown={onClose}>
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="copilot-h"
        className="w-full max-w-2xl space-y-3 rounded-xl border border-slate-200 bg-white p-5 shadow-2xl dark:border-slate-600 dark:bg-slate-800"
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
        {d && (
          <>
            {d.why && <p className="rounded-lg bg-violet-50 px-3 py-2 text-sm text-violet-900 dark:bg-violet-900/30 dark:text-violet-100">{d.why}</p>}
            <label className="block text-xs font-semibold uppercase tracking-wider text-slate-400" htmlFor="copilot-prompt">
              Suggested prompt (edit it if you like)
            </label>
            <textarea id="copilot-prompt" className="input h-56 w-full font-mono text-xs leading-relaxed" value={prompt} onChange={(e) => setPrompt(e.target.value)} />
            {d.links.length > 0 && (
              <p className="text-xs muted">
                Links in it: {d.links.map((l) => l.name).join(" · ")}. Copilot opens them with your own access.
              </p>
            )}
            <div className="flex flex-wrap items-center gap-2 pt-1">
              <button type="button" className="btn-primary" onClick={() => copyAndOpen(d.tool)}>
                Copy and open {TOOL_LABEL[d.tool]} ↗
              </button>
              <button type="button" className="btn-secondary" onClick={copy}>
                {copied ? "✓ Copied" : "Copy"}
              </button>
              <button type="button" className="btn-secondary" onClick={() => copyAndOpen(other)}>
                Use {TOOL_LABEL[other]} instead ↗
              </button>
              <span className="flex-1" />
              <button type="button" className="text-xs text-brand-700 hover:underline dark:text-brand-300" onClick={() => setN((x) => x + 1)}>
                Write it again
              </button>
            </div>
            <p className="text-xs muted">Paste the prompt into {TOOL_LABEL[d.tool]} and press send. WorkStation never sends anything for you.</p>
          </>
        )}
      </div>
    </div>,
    document.body,
  );
}
