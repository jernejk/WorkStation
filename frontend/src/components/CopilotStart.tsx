import { useDialog } from "../lib/useDialog";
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

// Match whole links, including in Markdown and at the end of a sentence (see _with_links).
function hasLink(prompt: string, url: string) {
  const literal = url.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  // A closing bracket is punctuation only when the token ends there, e.g. "(url)." versus "url)/revision".
  return new RegExp(String.raw`(?:^|[\s(<\[{"'‘“])${literal}[.,;:!?…)\]}>"'’”]*(?=\s|$)`).test(prompt);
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
  const [prompt, setPrompt] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const text = useRef<HTMLTextAreaElement>(null);
  const [copyState, setCopyState] = useState<"idle" | "pending" | "copied" | "manual">("idle");
  const [destination, setDestination] = useState<Tool | null>(null);
  const pending = copyState === "pending";
  const included = d?.links.filter(link => hasLink(prompt, link.url)) ?? [];
  const [n, setN] = useState(0);
  const key = JSON.stringify(task);

  useEffect(() => {
    let live = true;
    setD(null);
    setCopyState("idle");
    setDestination(null);
    setErr(null);
    api
      .post<Drafted>("/api/copilot/prompt", JSON.parse(key))
      .then((r) => live && (setD(r), setPrompt(r.prompt)))
      .catch((e) => live && setErr(e instanceof Error ? e.message : String(e)));
    return () => {
      live = false;
    };
  }, [key, n]);
  const dialog = useDialog(true, onClose);

  const url = (tool: Tool) => tool === "cowork" ? d!.cowork_url : d!.chat_url;

  async function copy(tool?: Tool) {
    if (!d || pending) return;
    setDestination(tool ?? null);
    setCopyState("pending");
    try {
      await navigator.clipboard.writeText(prompt);
    } catch {
      setCopyState("manual");
      text.current?.focus();
      text.current?.select();
      return;
    }
    if (!text.current) return; // closed while waiting for clipboard permission
    setCopyState("copied");
    if (tool) {
      // With noopener, even a successful open may return null. Keep a direct link available either way.
      try {
        window.open(url(tool), "_blank", "noopener");
      } catch {
        // A blocked window doesn't undo the successful copy.
      }
    }
  }
  const other: Tool = d?.tool === "cowork" ? "chat" : "cowork";

  return createPortal(
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4" onMouseDown={onClose}>
      <div {...dialog}
        role="dialog"
        aria-modal="true"
        aria-labelledby="copilot-h"
        className="max-h-full w-full max-w-2xl space-y-3 overflow-y-auto [overflow-wrap:anywhere] rounded-xl border border-slate-200 bg-white p-5 shadow-2xl dark:border-slate-600 dark:bg-slate-800"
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
              {copyState === "manual" ? "Copy this prompt manually" : "Suggested prompt (edit it if you like)"}
            </label>
            <textarea
              id="copilot-prompt" ref={text} className="input h-48 w-full font-mono text-xs leading-relaxed sm:h-56"
              value={prompt} readOnly={pending}
              onChange={(e) => {
                setPrompt(e.target.value);
                setCopyState("idle");
                setDestination(null);
              }}
            />
            {copyState === "manual" && (
              <p role="alert" className="rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:bg-amber-900/30 dark:text-amber-100">
                Couldn’t copy automatically. Use your device’s Copy command on the selected text above.
              </p>
            )}
            {included.length > 0 && (
              <p className="text-xs muted">
                <strong>Links in this prompt ({included.length})</strong> · {included.map(l => l.name).join(" · ")}
              </p>
            )}
            <div className="flex flex-wrap items-center gap-2 pt-1">
              <button type="button" className="btn-primary" disabled={pending || !prompt.trim()} onClick={() => copy(d.tool)}>
                Copy and open {TOOL_LABEL[d.tool]} ↗
              </button>
              <button type="button" className="btn-secondary" disabled={pending || !prompt.trim()} onClick={() => copy()}>
                {copyState === "copied" ? "✓ Copied" : pending ? "Copying…" : "Copy"}
              </button>
              <button type="button" className="btn-secondary" disabled={pending || !prompt.trim()} onClick={() => copy(other)}>
                Use {TOOL_LABEL[other]} instead ↗
              </button>
              <span className="flex-1" />
              <button type="button" className="text-xs text-brand-700 hover:underline dark:text-brand-300" disabled={pending} onClick={() => setN((x) => x + 1)}>
                Write it again
              </button>
            </div>
            {destination && !pending ? (
              <p role="status" className="text-sm">
                {copyState === "copied" ? "Copied. If no window opened, " : "Once you’ve copied it, "}
                <a className="font-medium text-brand-700 underline dark:text-brand-300" href={url(destination)} target="_blank" rel="noreferrer">
                  open {TOOL_LABEL[destination]} ↗
                </a>{" "}and paste the prompt.
              </p>
            ) : (
              <p className="text-xs muted">Paste the prompt into {TOOL_LABEL[d.tool]} and press send. WorkStation never sends anything for you.</p>
            )}
          </>
        )}
      </div>
    </div>,
    document.body,
  );
}
