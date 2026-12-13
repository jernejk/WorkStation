import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api } from "../api/client";
import { useAfterTopicChange } from "./Toast";
import { KIND_LABEL, useTopics } from "../lib/topics";

export type TopicPick = { kind: "topic"; id: number } | { kind: "client"; id: number } | { kind: "none" } | { kind: "auto" } | { kind: "theme"; id: number; on: boolean };

/**
 * The client/topic chip on a row. Click it (or press t on the row) to correct it: a searchable list of topics,
 * then themes (tick to tag), client only, none, and (when it was set by hand) "Let WorkStation decide". Typing a name
 * that isn't a topic offers to create it (#112), for this row's client if it has one.
 */
export default function TopicChip({
  project,
  client,
  projectId,
  clientId,
  locked = false,
  onPick,
  label,
  maxW = "max-w-[20rem]",
  topicOnly = false,
  themes,
}: {
  project?: string | null;
  client?: string | null;
  projectId?: number | null;
  clientId?: number | null;
  locked?: boolean;
  onPick: (p: TopicPick) => Promise<unknown>;
  label?: string;
  /** Tailwind max-width for the chip (default 20rem); the full name shows on hover. */
  maxW?: string;
  /** Leave the client in the tooltip and accessible name when there's a topic. */
  topicOnly?: boolean;
  /** Themes tagged on it; pass to let themes be tagged here (conversations and Copilot sessions). */
  themes?: { id: number; name: string }[];
}) {
  const btn = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const text = project ? (client && !project.toLowerCase().startsWith(client.toLowerCase()) ? `${client} · ${project}` : project) : client;
  const visible = topicOnly && project ? project : text;
  const themeText = themes?.length
    ? text
      ? `◇${themes.length > 1 ? ` ${themes.length}` : ""}` // beside a topic, just a marker; the names are on hover
      : `◇ ${themes[0].name}${themes.length > 1 ? ` +${themes.length - 1}` : ""}`
    : "";
  const full = [text, ...(themes ?? []).map((t) => `◇ ${t.name}`)].filter(Boolean).join("\n");
  return (
    <>
      <button
        ref={btn}
        type="button"
        data-topic-chip
        disabled={busy}
        onClick={(e) => {
          e.stopPropagation();
          setOpen((v) => !v);
        }}
        className={`inline-flex ${maxW} shrink-0 items-center gap-1 truncate rounded-full px-2 py-0.5 text-[11px] font-medium ${
          text || themeText
            ? "bg-brand-50 text-brand-700 hover:ring-1 hover:ring-brand-400 dark:bg-brand-950 dark:text-brand-300"
            : "border border-dashed border-slate-300 text-slate-400 hover:border-brand-400 hover:text-brand-600 dark:border-slate-600"
        }`}
        title={`${full ? `${full}\n` : ""}Click to change the client or topic${themes ? " or tag a theme" : ""}${label ? ` for ${label}` : ""} (t)`}
        aria-label={`${text ?? "No topic"}: change the client or topic`}
        aria-expanded={open}
      >
        {locked && <span aria-label="set by you">📌</span>}
        <span className="truncate">{busy ? "Saving…" : visible ?? (themeText ? "" : locked ? "No topic" : "＋ topic")}</span>
        {!busy && themeText && <span className="shrink-0 rounded-full bg-violet-100 px-1.5 text-violet-700 dark:bg-violet-900/50 dark:text-violet-200">{themeText}</span>}
      </button>
      {open && (
        <Picker
          anchor={btn.current}
          current={{ projectId: projectId ?? null, clientId: clientId ?? null }}
          themes={themes}
          locked={locked}
          onClose={() => {
            setOpen(false);
            btn.current?.focus();
          }}
          onPick={async (p) => {
            setOpen(false);
            setBusy(true);
            try {
              await onPick(p);
            } finally {
              setBusy(false);
            }
          }}
        />
      )}
    </>
  );
}

/** Wide enough for long topic names, but never wider than the window. */
function pickerWidth() {
  return Math.min(440, window.innerWidth - 16);
}

/** Topics, themes, clients, then none / let WorkStation decide, then a new topic: a line between each group. */
function group(key: string) {
  return key === "none" || key === "auto" ? "x" : key[0];
}

function Picker({
  anchor,
  current,
  themes,
  locked,
  onClose,
  onPick,
}: {
  anchor: HTMLElement | null;
  current: { projectId: number | null; clientId: number | null };
  themes?: { id: number; name: string }[];
  locked: boolean;
  onClose: () => void;
  onPick: (p: TopicPick) => void;
}) {
  const { topics, clients, reload } = useTopics();
  const afterChange = useAfterTopicChange();
  const [q, setQ] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [pos, setPos] = useState<{ left: number; top: number }>({ left: -9999, top: -9999 });
  const box = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);

  useLayoutEffect(() => {
    if (!anchor) return;
    const a = anchor.getBoundingClientRect();
    const w = pickerWidth();
    const h = box.current?.offsetHeight ?? 320;
    const left = Math.max(8, Math.min(a.right - w, window.innerWidth - w - 8));
    const top = a.bottom + 4 + h > window.innerHeight - 8 ? Math.max(8, a.top - h - 4) : a.bottom + 4;
    setPos({ left, top });
  }, [anchor, topics.length]);
  useEffect(() => {
    input.current?.focus();
    const away = (e: MouseEvent) => !box.current?.contains(e.target as Node) && !anchor?.contains(e.target as Node) && onClose();
    const esc = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", away);
      document.removeEventListener("keydown", esc);
    };
  }, [anchor, onClose]);

  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  const hit = (s: string) => words.every((w) => s.toLowerCase().includes(w));
  const clientName = useMemo(() => Object.fromEntries(clients.map((c) => [c.id, c.name])), [clients]);
  const mains = topics.filter((t) => t.active && t.kind !== "theme" && hit(`${t.name} ${clientName[t.client_id ?? -1] ?? ""}`));
  // The current client's topics first, then the rest.
  mains.sort((a, b) => Number(b.client_id === current.clientId) - Number(a.client_id === current.clientId) || a.name.localeCompare(b.name));
  const cls = clients.filter((c) => hit(`${c.name} client`));
  // Themes are tags alongside the topic: ticked ones are on; choosing one adds or removes it.
  const tagged = new Set((themes ?? []).map((t) => t.id));
  const ths = themes ? topics.filter((t) => t.active && t.kind === "theme" && hit(`${t.name} theme`)) : [];
  const options: { key: string; label: string; hint?: string; pick: TopicPick; on?: boolean }[] = [
    ...mains.map((t) => ({
      key: `t${t.id}`,
      label: t.name,
      hint: t.kind === "engagement" ? clientName[t.client_id ?? -1] : KIND_LABEL[t.kind].toLowerCase(),
      pick: { kind: "topic", id: t.id } as TopicPick,
      on: t.id === current.projectId,
    })),
    ...ths.map((t) => ({
      key: `h${t.id}`,
      label: `◇ ${t.name}`,
      hint: tagged.has(t.id) ? "theme · remove" : "theme · add",
      pick: { kind: "theme", id: t.id, on: !tagged.has(t.id) } as TopicPick,
      on: tagged.has(t.id),
    })),
    ...cls.map((c) => ({ key: `c${c.id}`, label: `${c.name} (client only)`, pick: { kind: "client", id: c.id } as TopicPick, on: !current.projectId && c.id === current.clientId })),
    ...(hit("no client or topic none")
      ? [{ key: "none", label: "No client or topic", hint: themes?.length ? "and no themes" : undefined, pick: { kind: "none" } as TopicPick }]
      : []),
    ...(locked ? [{ key: "auto", label: "↺ Let WorkStation decide", pick: { kind: "auto" } as TopicPick }] : []),
  ];
  // #112: a name that isn't a topic yet can be made one here, for this row's client if it has one.
  const typed = q.trim();
  const exists = topics.some((t) => t.name.toLowerCase() === typed.toLowerCase());
  if (typed.length >= 2 && !exists) {
    const forClient = current.clientId != null ? clientName[current.clientId] : undefined;
    options.push({ key: "new", label: `＋ New topic "${typed}"`, hint: forClient ? `for ${forClient}` : undefined, pick: { kind: "none" } });
  }
  const choose = async (o: (typeof options)[number]) => {
    if (o.key !== "new") return onPick(o.pick);
    setErr(null);
    try {
      const { id } = await api.post<{ id: number }>("/api/config/projects", {
        name: typed,
        kind: "engagement",
        client_id: current.clientId ?? null,
      });
      await reload();
      onPick({ kind: "topic", id });
      afterChange(`Added ${typed}.`);
    } catch (e) {
      setErr((e as Error).message);
    }
  };
  const [active, setActive] = useState(0);
  useEffect(() => setActive(0), [q]);

  return createPortal(
    <div
      ref={box}
      style={{ left: pos.left, top: pos.top, width: pickerWidth() }}
      className="fixed z-50 rounded-xl border border-slate-200 bg-white py-1.5 text-sm shadow-xl dark:border-slate-600 dark:bg-slate-800"
      onClick={(e) => e.stopPropagation()}
      onKeyDown={(e) => e.stopPropagation()}
    >
      <div className="px-2 pb-1.5">
        <input
          ref={input}
          className="input h-8 py-0 text-sm"
          placeholder="Find a client or topic, or type a new one"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          aria-label="Find a client or topic"
          onKeyDown={(e) => {
            if (e.key === "ArrowDown") (e.preventDefault(), setActive((i) => Math.min(i + 1, options.length - 1)));
            else if (e.key === "ArrowUp") (e.preventDefault(), setActive((i) => Math.max(i - 1, 0)));
            else if (e.key === "Enter" && options[active]) (e.preventDefault(), choose(options[active]));
            else if (e.key === "Escape") onClose();
          }}
        />
      </div>
      <ul className="max-h-72 overflow-y-auto" role="listbox" aria-label="Clients and topics">
        {options.map((o, i) => (
          <li key={o.key} role="option" aria-selected={i === active}>
            <button
              type="button"
              title={o.hint ? `${o.label} (${o.hint})` : o.label}
              onMouseEnter={() => setActive(i)}
              onClick={() => choose(o)}
              className={`flex w-full items-baseline gap-2 px-3 py-1.5 text-left ${i === active ? "bg-brand-50 dark:bg-brand-950/60" : ""} ${
                o.key === "auto" || o.key === "new" ? "text-brand-700 dark:text-brand-300" : ""
              } ${i > 0 && group(o.key) !== group(options[i - 1].key) ? "border-t border-slate-100 dark:border-slate-700" : ""}`}
            >
              <span className="min-w-0 flex-1 break-words">
                {o.on && "✓ "}
                {o.label}
              </span>
              {o.hint && <span className="max-w-[40%] shrink-0 truncate text-[11px] text-slate-400">{o.hint}</span>}
            </button>
          </li>
        ))}
        {!options.length && <li className="px-3 py-2 text-slate-400">Nothing matches.</li>}
      </ul>
      {err && <p className="px-3 pt-1 text-xs text-red-600 dark:text-red-400">{err}</p>}
    </div>,
    document.body,
  );
}
