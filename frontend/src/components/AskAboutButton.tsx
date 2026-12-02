import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api/client";
import type { AskSession } from "../api/askTypes";

export default function AskAboutButton({ threadKey, onDone }: { threadKey: string; onDone: () => void }) {
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);

  async function go() {
    setBusy(true);
    try {
      const s = await api.post<AskSession>("/api/ask/sessions", { thread_key: threadKey });
      onDone();
      navigate(`/ask?session=${s.id}`);
    } finally {
      setBusy(false);
    }
  }

  return (
    <button type="button" onClick={go} disabled={busy} className="btn-secondary ml-auto shrink-0 px-3 py-1">
      {busy ? "Opening…" : "Ask about this"}
    </button>
  );
}
