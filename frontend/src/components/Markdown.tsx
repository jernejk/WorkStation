import { Fragment, type ReactNode } from "react";
import { useDrawer } from "./ThreadDrawer";

const LINK_CLASS = "font-medium text-brand-600 underline-offset-2 hover:underline dark:text-brand-400";

/** Inline markdown: **bold**, `code` and [text](url). Everything is rendered as React text, never raw HTML. */
export function Inline({ text }: { text: string }) {
  const { open } = useDrawer();
  const out: ReactNode[] = [];
  const re = /\*\*([^*]+)\*\*|`([^`]+)`|\[([^\]]+)\]\(([^)\s]+)\)|(?<![\w*])\*([^*\s][^*]*?)\*(?![\w*])/g;
  let last = 0;
  let m: RegExpExecArray | null;
  let i = 0;
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index));
    if (m[1] !== undefined) {
      out.push(
        <strong key={i++}>
          <Inline text={m[1]} />
        </strong>,
      );
    } else if (m[5] !== undefined) {
      out.push(<em key={i++}>{m[5]}</em>);
    } else if (m[2] !== undefined) {
      out.push(
        <code key={i++} className="rounded bg-slate-100 px-1 text-[0.85em] dark:bg-slate-700">
          {m[2]}
        </code>,
      );
    } else {
      const label = m[3];
      const href = m[4];
      if (href.startsWith("thread:")) {
        const key = href.slice(7);
        out.push(
          <button key={i++} type="button" className={LINK_CLASS} onClick={() => open(key)} title="Open conversation">
            {label}
          </button>,
        );
      } else if (/^https?:\/\//i.test(href)) {
        out.push(
          <a key={i++} href={href} target="_blank" rel="noreferrer noopener" className={LINK_CLASS}>
            {label} ↗
          </a>,
        );
      } else {
        out.push(label);
      }
    }
    last = re.lastIndex;
  }
  if (last < text.length) out.push(text.slice(last));
  return <>{out}</>;
}

type Align = "left" | "center" | "right" | undefined;
type ListLine = { text: string; depth: number };
type Block =
  | { kind: "p" | "h" | "quote"; lines: string[] }
  | { kind: "ul" | "ol"; items: ListLine[] }
  | { kind: "code"; text: string }
  | { kind: "hr" }
  | { kind: "table"; head: string[]; align: Align[]; rows: string[][] };

const SEPARATOR = /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/;

/** A table row's cells: split on pipes that aren't escaped (\|), without the outer pipes. */
function cells(line: string): string[] {
  const s = line.trim().replace(/^\|/, "").replace(/(?<!\\)\|$/, "");
  return s.split(/(?<!\\)\|/).map((c) => c.trim().replace(/\\\|/g, "|"));
}

function align(sep: string): Align[] {
  return cells(sep).map((c) => (c.startsWith(":") && c.endsWith(":") ? "center" : c.endsWith(":") ? "right" : c.startsWith(":") ? "left" : undefined));
}

function blocks(src: string): Block[] {
  const out: Block[] = [];
  const lines = src.replace(/\r\n/g, "\n").split("\n");
  let cur = null as Block | null;
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i].trimEnd();
    const fence = /^\s*(```|~~~)/.exec(line);
    if (fence) {
      const body: string[] = [];
      while (++i < lines.length && !lines[i].trimStart().startsWith(fence[1])) body.push(lines[i]);
      out.push({ kind: "code", text: body.join("\n") });
      cur = null;
      continue;
    }
    if (line.includes("|") && i + 1 < lines.length && SEPARATOR.test(lines[i + 1]) && lines[i + 1].includes("-")) {
      const head = cells(line);
      const rows: string[][] = [];
      const al = align(lines[i + 1]);
      i += 1;
      while (i + 1 < lines.length && lines[i + 1].trim() && lines[i + 1].includes("|")) rows.push(cells(lines[++i]));
      out.push({ kind: "table", head, align: al, rows });
      cur = null;
      continue;
    }
    const bullet = /^(\s*)[-*+•]\s+(.*)$/.exec(line);
    const numbered = /^(\s*)\d+[.)]\s+(.*)$/.exec(line);
    const heading = /^#{1,6}\s+(.*)$/.exec(line);
    const quote = /^\s*>\s?(.*)$/.exec(line);
    if (!line.trim()) {
      cur = null;
    } else if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) {
      out.push({ kind: "hr" });
      cur = null;
    } else if (heading) {
      out.push({ kind: "h", lines: [heading[1]] });
      cur = null;
    } else if (quote) {
      if (cur?.kind === "quote") cur.lines.push(quote[1]);
      else out.push((cur = { kind: "quote", lines: [quote[1]] }));
    } else if (bullet || numbered) {
      const m = (bullet || numbered)!;
      const depth = Math.min(Math.floor(m[1].replace(/\t/g, "    ").length / 2), 4);
      // An indented item of either kind stays in the list it's under.
      if ((cur?.kind === "ul" || cur?.kind === "ol") && (depth > 0 || cur.kind === (bullet ? "ul" : "ol"))) cur.items.push({ text: m[2], depth });
      else out.push((cur = { kind: bullet ? "ul" : "ol", items: [{ text: m[2], depth }] }));
    } else if (cur?.kind === "p") {
      cur.lines.push(line);
    } else {
      out.push((cur = { kind: "p", lines: [line] }));
    }
  }
  return out;
}

function Lines({ lines }: { lines: string[] }) {
  return (
    <>
      {lines.map((l, j) => (
        <Fragment key={j}>
          {j > 0 && <br />}
          <Inline text={l} />
        </Fragment>
      ))}
    </>
  );
}

export default function Markdown({ text, wide = false }: { text: string; /** Use the full width instead of a comfortable reading width. */ wide?: boolean }) {
  // Text keeps a comfortable reading width; tables and code may use all the room there is.
  const measure = wide ? "" : "max-w-[75ch]";
  return (
    <div className="space-y-3 text-sm leading-relaxed">
      {blocks(text).map((b, i) => {
        if (b.kind === "h")
          return (
            <p key={i} className={`${measure} font-semibold text-slate-900 dark:text-white`}>
              <Inline text={b.lines[0]} />
            </p>
          );
        if (b.kind === "hr") return <hr key={i} className="border-slate-200 dark:border-slate-700" />;
        if (b.kind === "code")
          return (
            <pre key={i} className="overflow-x-auto rounded-lg bg-slate-100 p-3 text-xs leading-relaxed dark:bg-slate-800">
              <code>{b.text}</code>
            </pre>
          );
        if (b.kind === "quote")
          return (
            <blockquote key={i} className={`${measure} border-l-4 border-slate-200 pl-3 text-slate-600 dark:border-slate-600 dark:text-slate-300`}>
              <Lines lines={b.lines} />
            </blockquote>
          );
        if (b.kind === "table")
          return (
            <div key={i} className="overflow-x-auto rounded-lg border border-slate-200 dark:border-slate-700">
              <table className="w-max min-w-full border-collapse text-left text-sm">
                <thead className="bg-slate-50 dark:bg-slate-800">
                  <tr>
                    {b.head.map((h, j) => (
                      <th key={j} style={{ textAlign: b.align[j] }} className="max-w-xs border-b border-slate-200 px-3 py-2 font-semibold text-slate-900 dark:border-slate-700 dark:text-white">
                        <Inline text={h} />
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {b.rows.map((r, k) => (
                    <tr key={k} className="border-b border-slate-100 last:border-0 dark:border-slate-700/60">
                      {b.head.map((_, j) => (
                        <td key={j} style={{ textAlign: b.align[j] }} className="max-w-xs px-3 py-2 align-top">
                          <Inline text={r[j] ?? ""} />
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          );
        if ("items" in b) {
          const List = b.kind;
          return (
            <List key={i} className={`${measure} space-y-1 pl-5 ${b.kind === "ul" ? "list-disc" : "list-decimal"}`}>
              {b.items.map((l, j) => (
                <li key={j} style={l.depth ? { marginLeft: `${l.depth * 1.25}rem`, listStyleType: b.kind === "ul" ? "circle" : undefined } : undefined}>
                  <Inline text={l.text} />
                </li>
              ))}
            </List>
          );
        }
        return (
          <p key={i} className={measure}>
            <Lines lines={b.lines} />
          </p>
        );
      })}
    </div>
  );
}
