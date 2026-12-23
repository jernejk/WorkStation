import { checkAnswer, NoAnswer, NOT_ANSWERING } from "./client";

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

/** `answering`: WorkStation is still working on the last question. */
export type AskSessionDetail = { session: AskSession; messages: AskMessage[]; answering?: boolean };

export type AskEvent =
  | { event: "session"; data: AskSession }
  | { event: "user"; data: AskMessage }
  | { event: "status"; data: { text: string } }
  | { event: "waiting"; data: { text: string | null } } // the AI model is busy; null once it has answered
  | { event: "message"; data: AskMessage }
  | { event: "error"; data: { message: string } }
  | { event: "done"; data: Record<string, never> };

/** With no sign of life for this long, keep-alives included, the connection is gone. */
const QUIET = 60_000;

/**
 * POST a question and read the server-sent events as they arrive. This can end before the answer comes: the connection
 * can drop, or WorkStation may already be working on the same question (409). It carries on either way, and the
 * conversation's `answering` says so.
 */
export async function streamAsk(
  sessionId: number,
  content: string,
  onEvent: (e: AskEvent) => void,
  signal?: AbortSignal,
  attachmentIds: number[] = [],
): Promise<void> {
  const stop = new AbortController();
  signal?.addEventListener("abort", () => stop.abort());
  let timer: ReturnType<typeof setTimeout> | undefined;
  const alive = () => {
    clearTimeout(timer);
    timer = setTimeout(() => stop.abort(), QUIET);
  };
  alive();
  try {
    const res = await fetch(`/api/ask/sessions/${sessionId}/messages`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
      body: JSON.stringify({ content, attachment_ids: attachmentIds }),
      signal: stop.signal,
    });
    if (res.status === 409) return;
    await checkAnswer(res);
    const reader = res.body!.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) return;
      alive();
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
  } catch (e) {
    throw e instanceof TypeError || stop.signal.aborted ? new NoAnswer(NOT_ANSWERING) : e;
  } finally {
    clearTimeout(timer);
  }
}
