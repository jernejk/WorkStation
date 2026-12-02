export type AskStep = { tool: string; args: Record<string, unknown>; label: string; ms: number };

export type AskSession = {
  id: number;
  title: string;
  /** Who named it: its first question ("auto"), the AI model, or you. */
  title_by?: "auto" | "model" | "user";
  thread_key: string | null;
  created_at: string | null;
  updated_at: string | null;
};

export type AskMessage = {
  id: number;
  role: "user" | "assistant";
  content: string;
  steps: AskStep[];
  attachments?: AskFile[];
  created_at: string | null;
};

/** A file attached to a question (kind text: read as text; image: shown to the model). */
export type AskFile = { id: number; name: string; kind: "text" | "image"; size?: number; chars?: number; note?: string | null };

export type AskSessionDetail = { session: AskSession; messages: AskMessage[] };

export type AskEvent =
  | { event: "session"; data: AskSession }
  | { event: "user"; data: AskMessage }
  | { event: "status"; data: { text: string } }
  | { event: "message"; data: AskMessage }
  | { event: "error"; data: { message: string } }
  | { event: "done"; data: Record<string, never> };

/** POST a question and read the server-sent events as they arrive. */
export async function streamAsk(
  sessionId: number,
  content: string,
  onEvent: (e: AskEvent) => void,
  signal?: AbortSignal,
  attachmentIds: number[] = [],
): Promise<void> {
  const res = await fetch(`/api/ask/sessions/${sessionId}/messages`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
    body: JSON.stringify({ content, attachment_ids: attachmentIds }),
    signal,
  });
  if (!res.ok || !res.body) {
    let detail = res.statusText;
    try {
      detail = (await res.json()).detail ?? detail;
    } catch {
      /* not JSON */
    }
    throw new Error(detail || `HTTP ${res.status}`);
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
    let idx: number;
    while ((idx = buffer.indexOf("\n\n")) >= 0) {
      const block = buffer.slice(0, idx);
      buffer = buffer.slice(idx + 2);
      let event = "message";
      const data: string[] = [];
      for (const line of block.split("\n")) {
        if (line.startsWith("event:")) event = line.slice(6).trim();
        else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
      }
      if (!data.length) continue;
      try {
        onEvent({ event, data: JSON.parse(data.join("\n")) } as AskEvent);
      } catch {
        /* ignore malformed frame */
      }
    }
  }
}
