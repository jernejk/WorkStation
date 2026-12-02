// Posts the numbers and session lists to WorkStation on this machine. Extensions can reach localhost; web pages can't.
// WorkStation runs on 8010 in Docker and on 8015 as the desktop app; whichever answers gets them.
const STATIONS = ["http://127.0.0.1:8015", "http://127.0.0.1:8010"];
const PATHS = { "cowork-usage": "/api/cowork-usage", "copilot-sessions": "/api/copilot-sessions" };

chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
  const path = PATHS[msg?.type];
  if (!path) return;
  const body = JSON.stringify({ ...msg.body, extension_version: chrome.runtime.getManifest().version });
  Promise.allSettled(
    STATIONS.map((url) => fetch(`${url}${path}`, { method: "POST", headers: { "Content-Type": "application/json" }, body }).then((r) => r.ok)),
  ).then((results) => reply({ ok: results.some((r) => r.status === "fulfilled" && r.value) }));
  return true;
});
// Tell WorkStation it's loaded (setup shows a tick), when it's installed or updated and each time Edge starts.
function hello() {
  const body = JSON.stringify({ extension_version: chrome.runtime.getManifest().version });
  for (const url of STATIONS) {
    fetch(`${url}/api/extension/hello`, { method: "POST", headers: { "Content-Type": "application/json" }, body }).catch(() => {});
  }
}
chrome.runtime.onInstalled.addListener(hello);
chrome.runtime.onStartup.addListener(hello);
