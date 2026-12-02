// Relays the numbers and session lists from page.js to the background worker, plus the cached allowance as a fallback.
// Never touches tokens or page content.
const PREFIX = "cwcache-usage-quota/";

function cached() {
  for (let i = 0; i < localStorage.length; i++) {
    const key = localStorage.key(i);
    if (!key || !key.startsWith(PREFIX)) continue;
    try {
      const v = JSON.parse(localStorage.getItem(key));
      if (typeof v?.budget !== "number" || typeof v?.consumed !== "number") continue;
      return { budget: v.budget, consumed: v.consumed, remaining: v.remaining, resetOn: v.resetOn, tenant_id: key.slice(PREFIX.length).split("/")[0] };
    } catch {
      /* not ours */
    }
  }
  return null;
}

// After the extension is reloaded or updated, this copy in an already-open tab is cut off from it: any call to
// chrome.runtime throws "Extension context invalidated". The new copy takes over on the next page load, so this one
// just stops quietly.
let alive = true;
let timer = null;
function connected() {
  if (alive && chrome.runtime?.id) return true;
  alive = false;
  if (timer) clearInterval(timer);
  return false;
}

function post(type, body) {
  if (!connected()) return;
  try {
    chrome.runtime.sendMessage({ type, body }, () => void chrome.runtime.lastError);
  } catch {
    alive = false; // the extension went away between the check and the call
  }
}

function send(body) {
  post("cowork-usage", body);
}

// Runs at document_start, so it's listening before Cowork's first back-end call. The hello covers the
// case where page.js already has numbers (e.g. the extension was reloaded on an open page).
let usageAt = 0;
window.addEventListener("message", (e) => {
  if (e.source !== window || e.origin !== location.origin || e.data?.source !== "saw-cowork") return;
  usageAt = Date.now();
  const c = cached();
  send({ ...e.data.body, tenant_id: c?.tenant_id });
});
window.addEventListener("message", (e) => {
  if (e.source !== window || e.origin !== location.origin || e.data?.source !== "saw-copilot") return;
  post("copilot-sessions", e.data.body);
});
window.postMessage({ source: "saw-cowork-hello" }, location.origin);

// If the usage call hasn't come through (e.g. the page is idle), the cached group total still updates.
let lastSig = "";
function fallback() {
  if (!connected()) return;
  if (Date.now() - usageAt < 15 * 60 * 1000) return; // the full numbers (me and group) are coming through
  const c = cached();
  if (!c) return;
  const sig = JSON.stringify(c);
  if (sig === lastSig) return;
  lastSig = sig;
  send({ policy: { consumed: c.consumed, limit: c.budget }, resetOn: c.resetOn, tenant_id: c.tenant_id, cached_only: true });
}
setTimeout(fallback, 30000);
timer = setInterval(fallback, 10 * 60 * 1000);
