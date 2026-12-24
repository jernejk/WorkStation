import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { ModelConfig } from "../api/types";

const path = "/api/settings/model";
const aliases = ["Sonnet", "Haiku", "Opus", "Fable"];
type Status = {
  installed: boolean; loggedIn: boolean; authMethod?: string; subscriptionType?: string; email?: string;
  signInHere: boolean; signingIn: boolean;
};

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
  const [unfinished, setUnfinished] = useState(false);
  const [error, setError] = useState("");
  const key = status?.authMethod === "api_key" || status?.authMethod === "api_key_helper";
  const cloud = status?.authMethod === "third_party";
  const plan = !key && !cloud && (status?.subscriptionType || status?.authMethod === "claude.ai");

  useEffect(() => {
    const controller = new AbortController();
    api.get<Status>(path + "/claude-code", controller.signal)
      .then(setStatus)
      .catch(e => { if (!controller.signal.aborted) setError(e.message); });
    return () => controller.abort();
  }, [check]);

  // While the sign-in window is open, look every couple of seconds. WorkStation closes it after five minutes.
  useEffect(() => {
    if (!status?.signingIn) return;
    const controller = new AbortController();
    const timer = setTimeout(() => {
      api.get<Status>(path + "/claude-code", controller.signal)
        .then(next => { setStatus(next); setUnfinished(!next.signingIn && !next.loggedIn); })
        .catch(e => { if (!controller.signal.aborted) { setError(e.message); setStatus({ ...status, signingIn: false }); } });
    }, 2000);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [status]);

  async function signIn(cancel: boolean) {
    setError("");
    setUnfinished(false);
    try {
      setStatus(cancel ? await api.del<Status>(path + "/claude-code/signin") : await api.post<Status>(path + "/claude-code/signin"));
    } catch (e) {
      setError((e as Error).message);
    }
  }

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

  const link = "text-brand-700 underline dark:text-brand-300";
  return (
    <div className="space-y-3">
      <div className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-amber-950 dark:border-amber-800 dark:bg-amber-950/30 dark:text-amber-100">
        <p>After you save, WorkStation sends work content, including messages and documents, through Claude Code to{" "}
          <strong>{cloud ? "your cloud provider" : "Anthropic"}</strong>. Check your organisation allows this.</p>
        <p className="mt-1">
          {key ? "Claude Code is using an API key, so use is billed to that key, not to a Claude plan."
            : cloud ? "Your cloud provider bills the use."
            : plan || !status?.loggedIn ? "It counts towards your own Claude plan’s limits."
            : "Use is billed to the account Claude Code is signed in to."}{" "}
          Automatic analysis can use a lot.
        </p>
      </div>
      <div role="status">
        {!status ? !error && "Checking Claude Code…" : !status.installed ? (
          <>Claude Code wasn’t found on your PC. <a className={link} target="_blank" rel="noreferrer"
            href="https://code.claude.com/docs/en/setup">Install Claude Code</a>, then choose Check again.</>
        ) : status.signingIn ? (
          <>Follow the Claude Code window and sign in with Anthropic in your browser. This page updates by itself.</>
        ) : !status.loggedIn ? (
          <>
            {unfinished && "Sign-in didn’t finish. "}Claude Code isn’t signed in.{" "}
            {status.signInHere ? "Sign in opens Claude Code’s own sign-in. WorkStation doesn’t see it."
              : <>Run <code className="whitespace-nowrap">claude auth login</code> in a terminal, then choose Check again.</>}
          </>
        ) : key ? (
          <>Claude Code is using <strong>an API key</strong>, not a Claude plan.</>
        ) : cloud ? (
          <>Claude Code is using <strong>a cloud provider</strong>.</>
        ) : (
          <>Signed in to Claude Code{status.email && <> as <strong className="[overflow-wrap:anywhere]">{status.email}</strong></>}
            {status.subscriptionType && ` (Claude ${status.subscriptionType[0].toUpperCase()}${status.subscriptionType.slice(1)} plan)`}.</>
        )}
      </div>
      <div className="flex flex-wrap gap-2">
        {status?.installed && !status.loggedIn && status.signInHere && (status.signingIn
          ? <button className="btn-secondary" type="button" onClick={() => signIn(true)}>Cancel sign-in</button>
          : <button className="btn-primary" type="button" onClick={() => signIn(false)}>Sign in</button>)}
        {!status?.signingIn && <button className="btn-secondary" type="button" disabled={!status && !error}
          onClick={() => { setStatus(undefined); setUnfinished(false); setError(""); setCheck(check + 1); }}>Check again</button>}
        {active && <button className="btn-secondary" type="button" onClick={() => save(true)}>Disconnect</button>}
      </div>
      {active && <p className="text-xs muted">Disconnect stops WorkStation using Claude Code. You stay signed in to Claude Code.</p>}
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
          <label className="eyebrow mb-1 block" htmlFor="claude-name">Model name</label>
          <input className="input" id="claude-name" value={model} maxLength={120} spellCheck={false} autoComplete="off"
            placeholder="claude-sonnet-5-5" onChange={e => { setModel(e.target.value); setError(""); }} />
        </div>}
        <p className="muted text-xs">Which models you can use depends on your account. Ask reads text and documents here,
          but not images, and can’t save memories.</p>
        <button type="button" className="btn-primary" disabled={!model.trim()} onClick={() => save(false)}>
          {testing ? "Testing…" : "Test and save"}
        </button>
        <p className="text-xs muted">The test sends one short question without any work data.</p>
      </>}
      {error && <p role="alert" className="text-red-600 dark:text-red-400">{error}</p>}
    </div>
  );
}
