import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { ModelConfig, ModelProvider, ModelTest } from "../api/types";
import ClaudeFields from "./ClaudeFields";
import CreateModel from "./CreateModel";
import ManagedModelPanel from "./ManagedModel";

const path = "/api/settings/model";
export const names = {
  azure: "Azure AI Foundry", copilot: "GitHub Copilot", chatgpt: "ChatGPT", claude_code: "Claude Code", claude_api: "Claude API",
};
// The two ways to use Claude sit together, each saying who pays.
const claude = { claude_code: "Claude Code (your Claude plan)", claude_api: "Claude API key (pay as you go)" };
type Choice = { id: string; name: string };
/** `canCreate`: setup can offer to create an Azure model (it needs the resource group the Logic App went into). */
type Props = { data: ModelConfig; onSaved: () => void; onSkip?: () => void; onAccountChange?: () => void; canCreate?: boolean };

export default function ModelSelector({ data, onSaved, onSkip, onAccountChange, canCreate = true }: Props) {
  const [provider, setProvider] = useState(data.provider);
  const [saved, setSaved] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => setProvider(data.provider), [data.provider]);

  function done(message: string) {
    setSaved(message);
    onSaved();
  }

  return (
    <div className="max-w-3xl space-y-3 text-sm">
      <p className="muted">
        {data.enabled ? <>Currently using <strong>{data.active_model}</strong> on {names[data.provider]}. </> : "Without a model, WorkStation uses simpler rules. "}
        Your choice applies to Ask, drafts, meeting prep and automatic analysis.
      </p>
      <fieldset disabled={busy} className="min-w-0 space-y-3">
        <div>
          <label className="eyebrow mb-1 block" htmlFor="model-provider">AI provider</label>
          <select className="input" id="model-provider" value={provider} onChange={(e) => {
            setSaved("");
            setProvider(e.target.value as ModelProvider);
          }}>
            {Object.entries(names).filter(([id]) => !(id in claude)).map(([id, name]) => <option key={id} value={id}>{name}</option>)}
            <optgroup label="Claude">
              {Object.entries(claude).map(([id, name]) => <option key={id} value={id}>{name}</option>)}
            </optgroup>
          </select>
        </div>
        {provider === "azure" ? (
          <AzureFields data={data} onSaved={onSaved} onSkip={onSkip} canCreate={canCreate} busy={busy} setBusy={setBusy} done={done} />
        ) : provider === "claude_code" ? (
          <ClaudeFields data={data} setBusy={setBusy} done={done}
            onDisconnect={() => { setSaved("WorkStation has stopped using Claude Code. You're still signed in to it."); (onAccountChange ?? onSaved)(); }} />
        ) : (
          <SubscriptionFields key={provider} provider={provider} data={data} busy={busy} setBusy={setBusy} done={done}
            onDisconnect={() => {
              setSaved(provider === "claude_api" ? "Key removed. WorkStation has stopped using the Claude API." : "");
              (onAccountChange ?? onSaved)();
            }} />
        )}
        {saved && <p role="status" className="text-teal-700 dark:text-teal-300">{saved}</p>}
        {onSkip && <button className="btn-secondary" onClick={onSkip}>{data.enabled ? "Keep the current model" : "Skip for now"}</button>}
      </fieldset>
    </div>
  );
}

type Actions = { busy: boolean; setBusy: (value: boolean) => void; done: (message: string) => void };

type Account = { connected: boolean; registered: boolean; pending: boolean; email?: string; error: string };

function SubscriptionFields({ provider, data, busy, setBusy, done, onDisconnect }: Actions & { onDisconnect: () => void; provider: "copilot" | "chatgpt" | "claude_api"; data: ModelConfig }) {
  const current = data.provider === provider;
  const chat = provider === "chatgpt";
  const claudeKey = provider === "claude_api";
  const secretName = claudeKey ? "key" : "token";
  // Once a key is removed, the provider stays chosen with nothing saved.
  const saved = current && data.enabled;
  const [account, setAccount] = useState<Account>();
  const [disconnected, setDisconnected] = useState(false);
  const [token, setToken] = useState("");
  const [models, setModels] = useState<Choice[]>([]);
  const [model, setModel] = useState(current ? data.active_model : "");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const ready = !chat || (account?.connected && !account.pending);

  function clear() {
    setModels([]);
    setModel("");
    setError("");
  }

  useEffect(() => {
    if (!chat || (account && !account.pending)) return;
    let mounted = true;
    const timer = setTimeout(() => {
      api.get<Account>(path + "/chatgpt")
        .then((a) => { if (mounted) setAccount(a); })
        .catch((e) => { if (mounted) setError(e.message); });
    }, account ? 1500 : 0);
    return () => { mounted = false; clearTimeout(timer); };
  }, [chat, account]);

  async function sign(action: "signin" | "new" | "cancel" | "signout") {
    clear();
    setBusy(true);
    try {
      const a = await api.post<Account>(path + "/chatgpt", { action });
      setAccount(a);
      if (action === "signout") {
        setDisconnected(true);
        onDisconnect();
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function removeKey() {
    setBusy(true);
    setError("");
    try {
      await api.del(path + "/claude-api");
      setToken("");
      clear();
      onDisconnect();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function act(list: boolean) {
    setBusy(true);
    setLoading(list);
    setError("");
    const body = chat ? { provider, model }
      : claudeKey ? { provider, api_key: token.trim(), model }
      : { provider, copilot_token: token.trim(), model };
    try {
      if (list) {
        const choices = await api.post<Choice[]>(path + "/models", body);
        setModels(choices);
        setModel(choices.some((m) => m.id === model) ? model : "");
        if (!choices.length) setError("This account has no available models. Check your plan and organisation settings.");
      } else {
        await api.put(path, body);
        setToken("");
        setDisconnected(false);
        done(`Saved. WorkStation will use ${model} on ${names[provider]}.`);
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
      setBusy(false);
    }
  }

  return (
    <div className="space-y-3">
      <div className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-amber-950 dark:border-amber-800 dark:bg-amber-950/30 dark:text-amber-100">
        {claudeKey ? <>
          <p>After you save, WorkStation sends work content, including messages, documents and images, to <strong>Anthropic</strong>.
            Check your organisation allows this.</p>
          <p className="mt-1">Use is billed to your API key, not to a Claude plan. Automatic analysis can use a lot.</p>
        </> : <>
          After you save, WorkStation sends work content, including messages and attachments, to <strong>{names[provider]}</strong>.
          Automatic analysis can use many credits. Check your organisation allows this.
        </>}
      </div>
      {chat ? (
        <div className="space-y-2">
          {account?.pending ? (
            <div role="status">
              Finish signing in with your browser and allow WorkStation to use your ChatGPT plan.{" "}
              <button className="underline" type="button" onClick={() => sign("cancel")}>Cancel</button>
            </div>
          ) : account?.connected ? (
            <>
              <p>Signed in{account.email ? ` as ${account.email}` : " with ChatGPT"}.{" "}
                <a href="https://chatgpt.com/settings/usage" target="_blank" rel="noreferrer" className="underline">Manage usage</a>
              </p>
              <div className="flex flex-wrap gap-2">
                <button className="btn-secondary" type="button" onClick={() => sign("signin")}>Sign in again</button>
                <button className="btn-secondary" type="button" onClick={() => sign("signout")}>Sign out</button>
              </div>
              {current && data.enabled && <p className="text-xs muted">Signing out stops AI requests until you test and save another model.</p>}
            </>
          ) : (
            <>
              <p>Allow WorkStation to use your ChatGPT plan in the browser. You need an eligible account.</p>
              <p className="text-xs muted">{data.key_encrypted ? "Sign-in details are encrypted for your Windows account." : "Sign-in details are stored in the local database without encryption."}</p>
              <div className="flex flex-wrap gap-2">
                <button className="btn-primary" type="button" onClick={() => sign("signin")}>Continue with ChatGPT</button>
                {account?.registered && <button className="btn-secondary" type="button" onClick={() => sign("new")}>Use another account</button>}
              </div>
              {disconnected && <p role="status">Signed out of ChatGPT.</p>}
            </>
          )}
          {account?.error && <p role="alert" className="text-red-600 dark:text-red-400">{account.error}</p>}
        </div>
      ) : <>
      {!claudeKey && <p>
        <a className="text-brand-700 underline dark:text-brand-300" href="https://github.com/settings/personal-access-tokens/new?name=WorkStation+AI" target="_blank" rel="noreferrer">Create a fine-grained token</a>{" "}
        on the personal account with your Copilot seat. Under Account permissions, add <strong>Copilot Requests</strong>.
        The token for displaying credits is separate.
      </p>}
      {claudeKey && <p>
        <a className="text-brand-700 underline dark:text-brand-300" href="https://platform.claude.com/settings/keys" target="_blank" rel="noreferrer">Create an API key</a>{" "}
        in the Claude Console. Anthropic bills it separately from any Claude plan.
      </p>}
      <div>
        <label className="eyebrow mb-1 block" htmlFor={provider + "-secret"}>{claudeKey ? "Anthropic API key" : "GitHub Copilot token"}</label>
        <input className="input" id={provider + "-secret"} type="password" autoComplete="new-password" value={token}
          placeholder={saved ? `Leave blank to use the saved ${secretName}` : `Paste the ${secretName} here`}
          onChange={(e) => { setToken(e.target.value); clear(); }} />
        <p className="mt-1 text-xs muted">
          {data.key_encrypted ? "Encrypted for your Windows account." : "Stored in the local database without encryption."}
          {claudeKey ? " It’s never shown again." : " GitHub’s runtime downloads on first use."}
        </p>
      </div>
      {claudeKey && saved && <div className="space-y-1">
        <button type="button" className="btn-secondary" onClick={removeKey}>Remove the key</button>
        <p className="text-xs muted">Removing it stops AI requests until you test and save another model.</p>
      </div>}
      </>}
      {ready &&
      <button type="button" className="btn-secondary" disabled={busy || (!chat && !token.trim() && !saved)} onClick={() => act(true)}>
        {loading ? "Loading models…" : models.length ? "Refresh models" : "Load models"}
      </button>}
      {ready && (models.length > 0 || model) && <>
        <div>
          <label className="eyebrow mb-1 block" htmlFor="subscription-model">Model</label>
          <select id="subscription-model" className="input" value={model} onChange={(e) => { setModel(e.target.value); setError(""); }}>
            <option value="">Choose a model</option>
            {!models.length && model && <option value={model}>{model}</option>}
            {models.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
          </select>
        </div>
        <button type="button" className="btn-primary" disabled={!model || busy} onClick={() => act(false)}>
          {busy && !loading ? "Testing…" : "Test and save"}
        </button>
        <p className="text-xs muted">The test sends one short question without any work data. {claudeKey ? "It’s billed to your key." : "It uses your plan."}</p>
      </>}
      {error && <p role="alert" className="text-red-600 dark:text-red-400">{error}</p>}
    </div>
  );
}

function Field({ id, label, children, className = "" }: { id: string; label: string; children: React.ReactNode; className?: string }) {
  return (
    <div className={className}>
      <label className="eyebrow mb-1 block" htmlFor={id}>
        {label}
      </label>
      {children}
    </div>
  );
}

function AzureFields({ data, onSaved, onSkip, canCreate, busy, setBusy, done }: Props & Actions) {
  const blank = { base_url: "", model: "", reasoning_effort: "", api_key: "" };
  const [form, setForm] = useState(blank);
  const [action, setAction] = useState<"test" | "save" | "reset" | null>(null);
  const [result, setResult] = useState<ModelTest | null>(null);
  const [failedSave, setFailedSave] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    if (data) setForm({ base_url: data.base_url, model: data.model, reasoning_effort: data.reasoning_effort, api_key: "" });
  }, [data]);

  const set = (k: keyof typeof blank) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => {
    setForm({ ...form, [k]: e.target.value });
    setResult(null);
    setFailedSave(false);
  };
  const changed =
    !!data &&
    (data.provider !== "azure" || form.base_url !== data.base_url || form.model !== data.model || form.reasoning_effort !== data.reasoning_effort || !!form.api_key);
  const anySaved = !!data && Object.values(data.sources).some((s) => s === "saved");

  async function act(kind: "test" | "save" | "reset", force = false) {
    setBusy(true);
    setAction(kind);
    setErr(null);
    try {
      if (kind === "reset") {
        await api.del("/api/settings/model");
        setResult(null);
      } else {
        // Saving tries the values first, so a typo doesn't quietly stop the analysis.
        const test = force ? null : await api.post<ModelTest>("/api/settings/model/test", form);
        if (test) setResult(test);
        if (kind === "save" && (force || test?.ok)) {
          await api.put("/api/settings/model", form);
          setFailedSave(false);
        } else if (kind === "save") {
          setFailedSave(true);
          return;
        } else {
          return;
        }
      }
      done(kind === "reset" ? "Using the defaults from .env." : "Azure model saved.");
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
      setAction(null);
    }
  }

  const source = (k: keyof ModelConfig["sources"]) =>
    data && <span className="ml-1 normal-case tracking-normal muted">({data.sources[k] === "saved" ? "changed here" : "from .env"})</span>;
  return (
    <>
      {onSkip && canCreate && !data.enabled && data.provider === "azure" && <CreateModel onDone={onSaved} />}
      {onSkip && !data.enabled && data.provider === "azure" && <p className="font-semibold">{canCreate ? "Or use" : "Use"} an existing Azure deployment</p>}
      {!onSkip && data.provider === "azure" && <ManagedModelPanel onChanged={onSaved} />}
      <form
        className="mt-3 grid max-w-3xl gap-3 md:grid-cols-2"
        onSubmit={(e) => {
          e.preventDefault();
          act("save");
        }}
      >
        <Field id="model-url" label="Endpoint" className="md:col-span-2">
          <input
            id="model-url"
            className="input"
            placeholder="https://<resource>.services.ai.azure.com/openai/v1"
            value={form.base_url}
            onChange={set("base_url")}
            autoComplete="off"
            spellCheck={false}
          />
          <div className="mt-1 text-xs muted">The v1 (Responses API) endpoint. {source("base_url")}</div>
        </Field>
        <Field id="model-name" label="Model (deployment name)">
          <input id="model-name" className="input" placeholder="gpt-6.1-sol" value={form.model} onChange={set("model")} autoComplete="off" spellCheck={false} />
          <div className="mt-1 text-xs muted">{source("model")}</div>
        </Field>
        <Field id="model-effort" label="Reasoning effort">
          <select id="model-effort" className="input" value={form.reasoning_effort} onChange={set("reasoning_effort")}>
            {(data?.efforts ?? [""]).map((x) => (
              <option key={x} value={x}>
                {x ? x[0].toUpperCase() + x.slice(1) : "Model's default"}
              </option>
            ))}
          </select>
          <div className="mt-1 text-xs muted">Higher is slower and costs more. Low suits most analysis. {source("reasoning_effort")}</div>
        </Field>
        <Field id="model-key" label="API key" className="md:col-span-2">
          <input
            id="model-key"
            type="password"
            className="input"
            placeholder={data?.api_key_set ? `Set${data.api_key_hint ? ` (ends ${data.api_key_hint.slice(1)})` : ""}. Leave blank to keep it.` : "Paste the key"}
            value={form.api_key}
            onChange={set("api_key")}
            autoComplete="new-password"
          />
          <div className="mt-1 text-xs muted">
            {data &&
              (data.key_encrypted
                ? "Saved encrypted, so only your Windows account on this machine can read it. "
                : "Saved in WorkStation's database, as it is in .env. ")}
            It's never shown again. {source("api_key")}
          </div>
        </Field>
        <div className="flex flex-wrap items-center gap-2 md:col-span-2">
          <button className="btn-primary" disabled={!changed || busy || (!!onSkip && (!form.base_url || !form.model || (!form.api_key && !data.api_key_set)))}>
            {action === "save" ? "Checking…" : onSkip ? "Test and save" : "Save"}
          </button>
          {!onSkip && <button type="button" className="btn-secondary" disabled={busy} onClick={() => act("test")} title="Send the model one short question with these values, without saving them">
            {action === "test" ? "Testing…" : "Test"}
          </button>}
          {(anySaved || data.provider !== "azure") && !onSkip && (
            <button type="button" className="btn-secondary" disabled={busy} onClick={() => act("reset")} title="Forget what was changed here and go back to the values in .env">
              {action === "reset" ? "Resetting…" : "Use .env's values"}
            </button>
          )}
        </div>
      </form>
      {result && (
        <div className={`mt-3 text-sm ${result.ok ? "text-teal-700 dark:text-teal-300" : "text-red-600"}`} role="status">
          {result.ok ? "✅ " : "❌ "}
          {result.message}
          {failedSave && !onSkip && data.provider === "azure" && (
            <>
              {" "}
              Not saved.{" "}
              <button type="button" className="text-brand-700 underline dark:text-brand-300" onClick={() => act("save", true)} title="Save these values even though the test failed">
                Save anyway
              </button>
            </>
          )}
        </div>
      )}
      {err && <div className="mt-2 text-sm text-red-600">{err}</div>}
    </>
  );
}
