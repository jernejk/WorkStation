async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      detail = (await res.json()).detail ?? detail;
    } catch {
      /* not JSON */
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export const api = {
  get: <T>(path: string) => request<T>(path),
  post: <T>(path: string, body?: unknown) =>
    request<T>(path, { method: "POST", body: body ? JSON.stringify(body) : undefined }),
  put: <T>(path: string, body: unknown) => request<T>(path, { method: "PUT", body: JSON.stringify(body) }),
  patch: <T>(path: string, body: unknown) => request<T>(path, { method: "PATCH", body: JSON.stringify(body) }),
  del: <T>(path: string) => request<T>(path, { method: "DELETE" }),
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
