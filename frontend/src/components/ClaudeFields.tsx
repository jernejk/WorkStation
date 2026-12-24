import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { ModelConfig } from "../api/types";

const path = "/api/settings/model";
const aliases = ["Sonnet", "Haiku", "Opus", "Fable"];
type Status = { installed: boolean; loggedIn: boolean; authMethod?: string; subscriptionType?: string; email?: string };

type Props = {
  data: ModelConfig;
  setBusy: (value: boolean) => void;
  done: (message: string) => void;
  onDisconnect: () => void;
};

export default function ClaudeFields({ data, setBusy, done, onDisconnect }: Props) {
  const active = data.provider === "claude_code" && data.enabled;
  const saved = active ? data.active_model : "";
  const [model, setModel] = useState(saved);
  const [custom, setCustom] = useState(!!saved && !aliases.some(name => name.toLowerCase() === saved));
  const [status, setStatus] = useState<Status>();
  const [check, setCheck] = useState(0);
  const [testing, setTesting] = useState(false);
  const [error, setError] = useState("");
  const key = status?.authMethod === "api_key" || status?.authMethod === "api_key_helper";

  useEffect(() => {
    const controller = new AbortController();
    api.get<Status>(path + "/claude-code", controller.signal)
      .then(setStatus)
      .catch(e => { if (!controller.signal.aborted) setError(e.message); });
    return () => controller.abort();
  }, [check]);

  async function save(disconnect: boolean) {
    setBusy(true);
    setTesting(!disconnect);
    setError("");
    try {
      if (disconnect) {
        await api.del(path + "/claude-code");
        setModel("");
        setCustom(false);
        onDisconnect();
      } else {
        await api.put(path, { provider: "claude_code", model: model.trim() });
        done(`Saved. WorkStation will use ${model.trim()} through Claude Code.`);
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setTesting(false);
      setBusy(false);
    }
  }

  return (
    <div className="space-y-3 [overflow-wrap:anywhere]">
      <div className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-amber-950 dark:border-amber-800 dark:bg-amber-950/30 dark:text-amber-100">
        WorkStation sends work content through Claude Code to Anthropic or your configured provider.
        Check your organisation allows this. Automatic analysis can use a lot of your allowance.{" "}
        <strong>{key ? "Claude Code is using an API key. Charges go to that key, outside your plan."
          : "On a Claude plan, requests count towards your own plan limits."}</strong>
      </div>
      <div role="status">
        {!status ? !error && "Checking Claude Code…" : !status.installed ? (
          <>Claude Code wasn’t found. <a className="underline" target="_blank" rel="noreferrer"
            href="https://code.claude.com/docs/en/setup">Install Claude Code</a>, then check again.</>
        ) : !status.loggedIn ? (
          <>Sign in to Claude Code in a terminal with <code>claude auth login</code>, then check again.</>
        ) : (
          <>Claude Code is using <strong>{key ? "an API key" : status.authMethod === "third_party" ? "a cloud provider" :
            status.email || status.authMethod || "your sign-in"}</strong>{status.subscriptionType && !key && ` (${status.subscriptionType})`}.</>
        )}
      </div>
      <div className="flex flex-wrap gap-2">
        <button className="btn-secondary" type="button" disabled={!status && !error}
          onClick={() => { setStatus(undefined); setError(""); setCheck(check + 1); }}>Check again</button>
        {active && <button className="btn-secondary" type="button" onClick={() => save(true)}>Disconnect</button>}
      </div>
      {active && <p className="text-xs muted">Disconnect stops AI requests in WorkStation. You stay signed in to Claude Code.</p>}
      {status?.loggedIn && <>
        <div>
          <label className="eyebrow mb-1 block" htmlFor="claude-model">Model</label>
          <select className="input" id="claude-model" value={custom ? "custom" : model} onChange={e => {
            setCustom(e.target.value === "custom");
            setModel(e.target.value === "custom" ? "" : e.target.value);
            setError("");
          }}>
            <option value="">Choose a model</option>
            {aliases.map(name => <option key={name} value={name.toLowerCase()}>{name}</option>)}
            <option value="custom">Another model</option>
          </select>
        </div>
        {custom && <div>
          <label className="eyebrow mb-1 block" htmlFor="claude-name">Claude Code model name</label>
          <input className="input" id="claude-name" value={model} maxLength={120} spellCheck={false}
            onChange={e => { setModel(e.target.value); setError(""); }} />
        </div>}
        <p className="muted text-xs">Availability depends on your account. The test sends a short question without work data.
          Ask accepts text and documents here. Images and saving memories aren’t available.</p>
        <button type="button" className="btn-primary" disabled={!model.trim()} onClick={() => save(false)}>
          {testing ? "Testing…" : "Test and save"}
        </button>
      </>}
      {error && <p role="alert" className="text-red-600 dark:text-red-400">{error}</p>}
    </div>
  );
}
