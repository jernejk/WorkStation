import { useState } from "react";
import { api } from "../api/client";
import type { CopilotUsage } from "../api/types";

/** GitHub's new fine-grained token page, filled in: a name, what it's for, a year, and Plan: read-only and nothing else. */
export const NEW_TOKEN_URL =
  "https://github.com/settings/personal-access-tokens/new?name=WorkStation+%40+Work&description=" +
  encodeURIComponent("WorkStation reads your GitHub Copilot premium requests: used, left and the reset date. Nothing else.") +
  "&expires_in=366&plan=read";

/**
 * Connect GitHub Copilot credits: how to make the token, and a box to paste it in. WorkStation tries the token on GitHub
 * before saving it (encrypted), so a wrong one is never kept. Used by setup, Settings and the Token burn card.
 */
export function GitHubTokenForm({ onSaved, saveLabel = "Test and save", replacing = false }: { onSaved: (u: CopilotUsage) => void; saveLabel?: string; replacing?: boolean }) {
  const [token, setToken] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      const u = await api.post<CopilotUsage>("/api/copilot-usage/token", { token });
      setToken("");
      onSaved(u);
    } catch (x) {
      setErr((x as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const link = "text-brand-700 underline dark:text-brand-300";
  return (
    <div className="space-y-2 text-sm">
      <ol className="list-decimal space-y-1 pl-5">
        <li>
          <a className={link} href={NEW_TOKEN_URL} target="_blank" rel="noreferrer">
            {replacing ? "Make a new GitHub token" : "Make a GitHub token"}
          </a>
          , signed in to GitHub as the account with your Copilot seat. It opens with the account permission <strong>Plan: read-only</strong>{" "}
          already chosen; leave everything else as it is.
        </li>
        <li>
          Choose <strong>Generate token</strong>, copy it and paste it here.
        </li>
      </ol>
      <form className="flex gap-2" onSubmit={save}>
        <input className="input" type="password" autoComplete="off" placeholder="github_pat_…" value={token} onChange={(e) => setToken(e.target.value)} />
        <button className="btn-primary whitespace-nowrap" disabled={busy || !token.trim()}>
          {busy ? "Checking with GitHub…" : saveLabel}
        </button>
      </form>
      {err && <div className="rounded-lg bg-red-50 px-3 py-2 text-red-700 dark:bg-red-900/30 dark:text-red-300">{err}</div>}
    </div>
  );
}
