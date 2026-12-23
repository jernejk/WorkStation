/** A request that failed, in words to show. `change`: it was meant to change something. */
export class Failed extends Error {
  constructor(message: string, readonly change = false) {
    super(message);
  }
}

/** WorkStation itself didn't answer: it's closed or restarting, the connection dropped, or it took too long (`slow`). */
export class NoAnswer extends Failed {
  constructor(message: string, change = false, readonly slow = false) {
    super(message, change);
  }
}

export const NOT_ANSWERING =
  "WorkStation isn't answering. It may be restarting. If it isn't back in a minute, open it from the Start menu.";
const TOO_SLOW = "WorkStation is taking too long to answer. It may be busy, so try again in a moment.";
const OLD_PAGE = "This page may be from before an update. Reload it and try again.";
const UNSURE = "so this may not have gone through. Check before you try again.";

/** Azure and Microsoft 365 give up well before this, so WorkStation's own reason still gets here. */
const READ_LIMIT = 90_000;

const noAnswer = (change: boolean) => new NoAnswer(change ? `WorkStation stopped answering, ${UNSURE}` : NOT_ANSWERING, change);

/** Throw unless WorkStation said yes: its own reason, or NoAnswer when something in between gave up on it. */
export async function checkAnswer(res: Response, change = false): Promise<void> {
  if (res.ok) return;
  let detail: unknown;
  try {
    detail = (await res.json()).detail;
  } catch {
    /* not JSON */
  }
  // A list is what's wrong with the values that were sent.
  const why = Array.isArray(detail) ? detail[0]?.msg : detail;
  if (typeof why === "string" && why) throw new Failed(why, change);
  if ([502, 503, 504].includes(res.status)) throw noAnswer(change);
  const wrong = `Something went wrong in WorkStation${change ? `, ${UNSURE}` : ". Try again. If it keeps happening, report it from About."}`;
  throw new Failed(res.status >= 500 ? wrong : res.statusText || `HTTP ${res.status}`, change);
}

async function send<T>(path: string, init: RequestInit): Promise<T> {
  const change = !!init.method;
  try {
    const res = await fetch(path, { ...init, headers: { "Content-Type": "application/json" } });
    await checkAnswer(res, change);
    return (await res.json()) as T;
  } catch (e) {
    if (e instanceof TypeError) throw noAnswer(change); // couldn't connect, or cut off part way
    if (e instanceof SyntaxError) throw new Failed(OLD_PAGE, change); // the page itself came back: WorkStation doesn't know the path
    throw e;
  }
}

/**
 * A read changes nothing, so it's tried once more when WorkStation doesn't answer, and it gives up in the end.
 * Changes are never sent again by themselves: the first one may have gone through.
 */
async function read<T>(path: string, signal?: AbortSignal): Promise<T> {
  const stop = new AbortController();
  const cancel = () => stop.abort();
  signal?.addEventListener("abort", cancel);
  let slow = false;
  const timer = setTimeout(() => {
    slow = true;
    stop.abort();
  }, READ_LIMIT);
  try {
    try {
      return await send<T>(path, { signal: stop.signal });
    } catch (e) {
      if (!(e instanceof NoAnswer)) throw e;
    }
    await new Promise((r) => setTimeout(r, 1000));
    return await send<T>(path, { signal: stop.signal });
  } catch (e) {
    throw slow ? new NoAnswer(TOO_SLOW, false, true) : e;
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener("abort", cancel);
  }
}

export const api = {
  get: <T>(path: string, signal?: AbortSignal) => read<T>(path, signal),
  post: <T>(path: string, body?: unknown) => send<T>(path, { method: "POST", body: body ? JSON.stringify(body) : undefined }),
  put: <T>(path: string, body: unknown) => send<T>(path, { method: "PUT", body: JSON.stringify(body) }),
  patch: <T>(path: string, body: unknown) => send<T>(path, { method: "PATCH", body: JSON.stringify(body) }),
  del: <T>(path: string) => send<T>(path, { method: "DELETE" }),
};

export const threadPath = (key: string) => `/api/threads/${encodeURIComponent(key)}`;

/** The PATCH body for a thread's client/topic picked from a TopicChip. */
export function topicPatch(p: { kind: "topic" | "client" | "none" | "auto" | "theme"; id?: number; on?: boolean }) {
  if (p.kind === "theme") return p.on ? { add_theme_id: p.id } : { remove_theme_id: p.id };
  if (p.kind === "topic") return { project_id: p.id };
  if (p.kind === "client") return { clear_project: true, client_id: p.id };
  if (p.kind === "none") return { clear_project: true, clear_client: true, clear_themes: true };
  return { unlock_project: true, unlock_client: true };
}
