export type ReleaseCard = { title: string; summary: string; detail: string };
export type ReleaseBlock =
  | { kind: "heading"; title: string; level: number }
  | { kind: "cards"; items: ReleaseCard[] }
  | { kind: "markdown"; text: string };

export function releaseSections(markdown: string): { version: string; title: string; body: string }[] {
  return markdown.replace(/\r\n?/g, "\n").split(/(?=^## )/m).filter(s => s.startsWith("## "))
    .map(s => {
      const [head, ...body] = s.split("\n");
      const title = head.replace(/^##\s+/, "");
      return { version: title.split(/\s/)[0], title, body: body.join("\n").trim() };
    })
    .filter(s => /^\d+(?:\.\d+)*$/.test(s.version));
}

export function releaseNotesSince(markdown: string, versions: Set<string>): string {
  return releaseSections(markdown).filter(s => versions.has(s.version))
    .map(s => `## ${s.title}\n\n${s.body}`).join("\n\n");
}

/** Ordinary Markdown remains readable by older apps and the PDF publisher. */
export function releaseNotes(markdown: string): ReleaseBlock[] {
  const out: ReleaseBlock[] = [];
  let title: string | null = null;
  let lines: string[] = [];
  let fence: string | null = null;

  function flush() {
    const text = lines.join("\n").trim();
    if (title !== null) {
      const [summary = "", ...detail] = text.split(/\n\s*\n/);
      const card = { title, summary: summary.replace(/\n/g, " "), detail: detail.join("\n\n") };
      const last = out[out.length - 1];
      if (last?.kind === "cards") last.items.push(card);
      else out.push({ kind: "cards", items: [card] });
    } else if (text) {
      out.push({ kind: "markdown", text });
    }
    title = null;
    lines = [];
  }

  for (const line of markdown.replace(/\r\n?/g, "\n").split("\n")) {
    // Keep headings and bullet-like text inside code blocks verbatim.
    const marker = /^\s*(`{3,}|~{3,})/.exec(line)?.[1];
    if (fence) {
      lines.push(title === null ? line : line.replace(/^ {2}/, ""));
      if (marker && marker[0] === fence[0] && marker.length >= fence.length) fence = null;
      continue;
    }
    if (marker) {
      fence = marker;
      lines.push(title === null ? line : line.replace(/^ {2}/, ""));
      continue;
    }
    const heading = /^(#{2,3})\s+(.+)$/.exec(line);
    const item = /^[-*+]\s+\*\*([^*]+)\*\*[:.]?\s*(.*)$/.exec(line);
    if (heading) {
      flush();
      out.push({ kind: "heading", title: heading[2], level: heading[1].length });
    } else if (item) {
      flush();
      title = item[1].replace(/[.:]$/, "");
      lines.push(item[2]);
    } else if (title !== null && line.trim() && !/^\s/.test(line)) {
      // An unindented paragraph or untitled bullet isn't part of the preceding card.
      flush();
      lines.push(line);
    } else {
      lines.push(title === null ? line : line.replace(/^ {2}/, ""));
    }
  }
  flush();
  return out;
}
