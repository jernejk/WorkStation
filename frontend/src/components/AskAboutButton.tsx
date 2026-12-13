import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api/client";
import type { AskSession } from "../api/askTypes";

type Props = { threadKey: string; onDone: () => void; onError: (message: string | null) => void };

export default function AskAboutButton({ threadKey, onDone, onError }: Props) {
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);
  const [sessionId, setSessionId] = useState<number | null>(null);

  // Only navigate if the drawer that asked for this session is still open.
  useEffect(() => {
    if (sessionId === null) return;
    onDone();
    navigate(`/ask?session=${sessionId}`);
  }, [sessionId, onDone, navigate]);

  async function go() {
    setBusy(true);
    onError(null);
    try {
      const s = await api.post<AskSession>("/api/ask/sessions", { thread_key: threadKey });
      setSessionId(s.id);
    } catch (e) {
      onError((e as Error).message);
      setBusy(false);
    }
  }

  return (
    <button type="button" onClick={go} disabled={busy} className="btn-secondary ml-auto shrink-0 px-3 py-1">
      {busy ? "Opening…" : "Ask about this"}
    </button>
  );
}
