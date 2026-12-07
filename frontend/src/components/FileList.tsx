import { useMemo, useState, type ReactNode } from "react";
import type { DocFile } from "../api/types";
import { ago, dateTime } from "../lib/format";
import { useDrawer } from "./ThreadDrawer";
import { TopicRemoveButton } from "./TopicRemoval";

type Origin = "folder" | "shared" | "search";

const ORIGIN_LABEL: Record<Origin, string> = {
  folder: "My folders",
  shared: "In conversations",
  search: "Found in SharePoint/OneDrive",
};

function kind(name: string, source: DocFile["source"]): { icon: string; label: string } {
  const ext = name.toLowerCase().split(".").pop() ?? "";
  if (/^docx?$/.test(ext) || name === "Word document") return { icon: "W", label: "Word" };
  if (/^xlsx?|csv$/.test(ext) || name === "Excel workbook") return { icon: "X", label: "Excel" };
  if (/^pptx?$/.test(ext) || name === "PowerPoint deck") return { icon: "P", label: "PowerPoint" };
  if (ext === "pdf" || name === "PDF") return { icon: "PDF", label: "PDF" };
  if (/^(mp4|mov|webm)$/.test(ext) || name === "Video") return { icon: "▶", label: "Video" };
  if (name === "Loop component" || ext === "loop") return { icon: "∞", label: "Loop" };
  if (ext === "aspx") return { icon: "◧", label: "Page" };
  if (source === "mail") return { icon: "📎", label: "Attachment" };
  return { icon: "▤", label: "File" };
}

const ICON_STYLE: Record<string, string> = {
  W: "bg-blue-100 text-blue-800 dark:bg-blue-900/40 dark:text-blue-200",
  X: "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-200",
  P: "bg-orange-100 text-orange-800 dark:bg-orange-900/40 dark:text-orange-200",
  PDF: "bg-red-100 text-red-800 dark:bg-red-900/40 dark:text-red-200",
};

function where(f: DocFile): string {
  if (f.origin === "folder" && f.folder_path) return f.folder_path.split("/").join(" › ");
  if (f.source === "mail") return "Email attachment";
  if (f.source === "link") return "Link";
  return f.source === "onedrive" ? "OneDrive" : "SharePoint";
}

function FileRow({ f, showShares }: { f: DocFile; showShares: boolean }) {
  const { open } = useDrawer();
  const k = kind(f.name, f.source);
  const share = f.shares?.[0];
  return (
    <li className="flex items-start gap-3 py-2">
      <span
        className={`mt-0.5 inline-flex h-6 min-w-6 shrink-0 items-center justify-center rounded px-1 text-[10px] font-bold ${
          ICON_STYLE[k.icon] ?? "bg-slate-100 text-slate-600 dark:bg-slate-700 dark:text-slate-300"
        }`}
        title={k.label}
        aria-hidden
      >
        {k.icon}
      </span>
      <div className="min-w-0 flex-1 text-sm">
        {f.web_url ? (
          <a
            href={f.web_url}
            target="_blank"
            rel="noreferrer"
            className="block truncate font-medium text-slate-900 hover:text-brand-700 hover:underline dark:text-slate-100 dark:hover:text-brand-300"
            title={`Open ${f.name}`}
          >
            {f.name}
            {f.is_folder && " (folder)"} <svg aria-hidden viewBox="0 0 20 20" className="inline h-3 w-3 align-baseline text-slate-400" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M7 13 13 7M8 7h5v5" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </a>
        ) : (
          <span className="block truncate font-medium">{f.name}</span>
        )}
        <span className="mt-0.5 flex flex-wrap gap-x-1.5 text-xs muted">
          {showShares && share ? (
            <>
              <span>
                {share.how === "attachment" ? "Attached" : "Shared"} by {share.shared_by ?? "someone"} in
              </span>
              <button
                type="button"
                className="max-w-[16rem] truncate text-brand-700 hover:underline dark:text-brand-300"
                onClick={() => open(share.thread)}
                title="Open the conversation"
              >
                {share.title || "a conversation"}
              </button>
              <span title={dateTime(share.shared_at)}>· {ago(share.shared_at)}</span>
              {(f.shares?.length ?? 0) > 1 && <span>· shared {f.shares!.length}×</span>}
            </>
          ) : (
            <>
              <span className="truncate" title={f.folder_path ?? undefined}>
                {where(f)}
              </span>
              {f.modified_at && (
                <span title={dateTime(f.modified_at)}>
                  · {f.modified_by ? `edited by ${f.modified_by} ` : "edited "}
                  {ago(f.modified_at)}
                </span>
              )}
            </>
          )}
        </span>
      </div>
      <TopicRemoveButton kind="file" itemKey={f.id} title={f.name} />
    </li>
  );
}

/** Documents for a topic, client or conversation: my folders, shared in conversations, found by search. */
export default function FileList({
  files,
  title = "Documents",
  empty = "No documents yet.",
  limit = 12,
  filters = true,
  action,
}: {
  files: DocFile[];
  title?: string;
  empty?: string;
  limit?: number;
  filters?: boolean;
  /** e.g. a link to the full list, shown top right. */
  action?: ReactNode;
}) {
  const [origin, setOrigin] = useState<Origin | "">("");
  const [all, setAll] = useState(false);
  const inOrigin = (f: DocFile, o: Origin) =>
    o === "shared" ? !!f.shares?.length : o === "folder" ? f.origin === "folder" : f.origin === "search" && !f.shares?.length;
  const counts = useMemo(() => {
    const c: Record<Origin, number> = { folder: 0, shared: 0, search: 0 };
    for (const f of files) for (const o of Object.keys(c) as Origin[]) if (inOrigin(f, o)) c[o] += 1;
    return c;
  }, [files]);
  const shown = files.filter((f) => !origin || inOrigin(f, origin));
  const visible = all ? shown : shown.slice(0, limit);
  const id = title.replace(/\W+/g, "-").toLowerCase();
  const origins = (Object.keys(ORIGIN_LABEL) as Origin[]).filter((o) => counts[o]);
  return (
    <section className="card p-4" aria-labelledby={id}>
      <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
        <h3 id={id} className="text-sm font-semibold text-slate-700 dark:text-slate-200">
          {title} <span className="muted font-normal">({files.length})</span>
        </h3>
        {action}
        {filters && origins.length > 1 && (
          <div role="group" aria-label="Show documents from" className="flex flex-wrap gap-1">
            {(["", ...origins] as (Origin | "")[]).map((o) => (
              <button
                key={o || "all"}
                type="button"
                onClick={() => setOrigin(o)}
                aria-pressed={origin === o}
                className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${
                  origin === o
                    ? "bg-brand-600 text-white dark:bg-brand-500"
                    : "bg-slate-100 text-slate-600 hover:bg-slate-200 dark:bg-slate-700 dark:text-slate-300 dark:hover:bg-slate-600"
                }`}
              >
                {o ? `${ORIGIN_LABEL[o]} (${counts[o]})` : "All"}
              </button>
            ))}
          </div>
        )}
      </div>
      {visible.length ? (
        <ul className="divide-y divide-slate-100 dark:divide-slate-700/60">
          {visible.map((f) => (
            <FileRow key={f.id} f={f} showShares={origin !== "folder" && origin !== "search"} />
          ))}
        </ul>
      ) : (
        <p className="text-sm muted">{empty}</p>
      )}
      {shown.length > limit && (
        <button
          type="button"
          className="mt-1 text-sm font-medium text-brand-700 hover:underline dark:text-brand-300"
          onClick={() => setAll((v) => !v)}
          aria-expanded={all}
        >
          {all ? "Show fewer" : `Show all ${shown.length}`}
        </button>
      )}
    </section>
  );
}
