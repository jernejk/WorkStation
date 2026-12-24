/** Direct Outlook sign-in and the Logic App: two equal ways to connect Microsoft 365. */
import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import { useApi } from "./useApi";

export type Way = "direct" | "proxy";

/** `outlook` in GET /api/setup and GET /api/settings/app (saw/graph_auth.py view). */
export type Outlook = {
  connected: boolean; // a Microsoft sign-in is saved
  active: boolean; // and it's the way in use
  published: boolean; // WorkStation has its own app registration: no client ID to enter
  client_id: string;
  tenant: string;
  account: string;
};

export type Connection = { proxy_set: boolean; proxy_host: string | null; outlook: Outlook };

export const DIRECT_NOT_CONNECTED =
  "Teams chats and channels, meeting recaps, files, tasks, OneNote, Viva Engage, people photos and directory details";

export const GUIDE = "https://github.com/loryanstrant/WorkStation/blob/main/docs/outlook-sign-in.md";

const CHANGED = "saw-connection-changed";
/** Cards that show something the way in use decides read it again. */
export const connectionChanged = () => window.dispatchEvent(new Event(CHANGED));
export function useConnectionChanged(reload: () => unknown) {
  useEffect(() => {
    const changed = () => void reload();
    window.addEventListener(CHANGED, changed);
    return () => window.removeEventListener(CHANGED, changed);
  }, [reload]);
}

/** Whether Outlook is read with direct sign-in; false until WorkStation has said. */
export function useDirectOutlook(): boolean {
  const { data, reload } = useApi<{ direct_outlook: boolean }>("/api/status");
  useConnectionChanged(reload);
  return !!data?.direct_outlook;
}

export type SignInBody = { client_id?: string; tenant?: string; enable?: "email_drafts" | "schedule_calendar_blocks" };
export type SignInProblem = { error?: string; approval?: string; busy?: boolean };

/**
 * One Microsoft sign-in at a time. The request stays open while the browser is, so `waiting` covers it; `problem` is
 * what came back instead of a sign-in. `onSettled` runs after every try, so the caller reads the connection again.
 */
export function useOutlookSignIn(onSettled: () => unknown, onConnected?: () => unknown) {
  const [waiting, setWaiting] = useState(false);
  const [problem, setProblem] = useState<SignInProblem | null>(null);
  const body = useRef<SignInBody>({});
  const open = useRef(false);
  const live = useRef(true);
  useEffect(() => {
    live.current = true;
    return () => {
      live.current = false;
      // Leaving the page abandons the sign-in, so it can't switch the connection later behind their back.
      if (open.current) void api.post("/api/setup/outlook/cancel").catch(() => {});
    };
  }, []);

  async function start(next: SignInBody = body.current) {
    body.current = next;
    open.current = true;
    setWaiting(true);
    setProblem(null);
    let connected = false;
    let failed: SignInProblem | null = null;
    try {
      const a = await api.post<SignInProblem & { connected?: boolean }>("/api/setup/outlook/signin", next);
      connected = !!a.connected;
      failed = connected ? null : a;
    } catch (e) {
      failed = { error: (e as Error).message };
    }
    open.current = false;
    if (!live.current) return;
    await onSettled();
    if (!live.current) return;
    setWaiting(false);
    setProblem(failed);
    if (connected) {
      connectionChanged();
      await onConnected?.();
    }
  }

  async function cancel() {
    try {
      await api.post("/api/setup/outlook/cancel");
    } catch (e) {
      setProblem({ error: (e as Error).message });
    }
  }

  return { waiting, problem, start, cancel, clear: () => setProblem(null) };
}

export type SignInFlow = ReturnType<typeof useOutlookSignIn>;
