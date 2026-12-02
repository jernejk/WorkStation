// Runs inside the Copilot page. When Cowork itself calls its back end, ask the same back end, with the
// same request headers, for your usage (GET /v1/cost and /v1/cost/insights: the numbers behind
// "... > Usage details") and your task list (GET /v1/tasks and /v1/projects: titles, state and progress
// summaries). When Copilot Chat loads its history list, read the titles and times from that response.
// The headers never leave this page; only those numbers and lists go to content.js, never prompts or answers.
(() => {
  const BACKEND = /^https:\/\/[^/]+\.island\.powerapps\.com\/v1\//;
  const EVERY_MS = 10 * 60 * 1000;
  const origFetch = window.fetch;
  let lastAt = 0;
  let lastBody = null;
  let lastSessions = null;

  function post(body) {
    window.postMessage({ source: "saw-cowork", body }, location.origin);
  }
  function postSessions(body) {
    lastSessions = body;
    window.postMessage({ source: "saw-copilot", body }, location.origin);
  }

  // content.js says hello once it's listening; repeat the latest in case they were sent before it was.
  window.addEventListener("message", (e) => {
    if (e.source !== window || e.data?.source !== "saw-cowork-hello") return;
    if (lastBody) post(lastBody);
    if (lastSessions) postSessions(lastSessions);
  });

  function tz() {
    try {
      return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
    } catch {
      return "UTC";
    }
  }

  async function report(base, headers) {
    const get = (path) => origFetch(base + path, { headers, credentials: "omit" }).then((r) => (r.ok ? r.json() : null));
    reportTasks(get).catch(() => {});
    const [cost, insights] = await Promise.all([get("/v1/cost"), get(`/v1/cost/insights?timeZone=${encodeURIComponent(tz())}`)]);
    if (!cost?.policy && !cost?.user) return;
    const daily = {};
    for (const d of insights?.days || []) {
      daily[d.day] = Math.round((d.tasks || []).reduce((s, t) => s + (Number(t.credits) || 0), 0) * 100) / 100;
    }
    lastBody = {
      user: cost.user ? { consumed: cost.user.consumed, limit: cost.user.limit } : null,
      policy: cost.policy ? { name: cost.policy.policyName, consumed: cost.policy.consumed, limit: cost.policy.limit } : null,
      as_of: cost.asOfDate,
      resetOn: cost.resetOn,
      daily,
    };
    post(lastBody);
  }

  // Cowork's task list and projects: titles, state and progress summaries.
  async function reportTasks(get) {
    const list = (v) => (Array.isArray(v) ? v : v?.tasks || v?.projects || v?.value || v?.items || []);
    const [tasks, projects] = await Promise.all([get("/v1/tasks"), get("/v1/projects")]);
    const t = list(tasks);
    if (!t.length) return;
    postSessions({
      kind: "cowork",
      tasks: t.map((x) => ({
        taskId: x.taskId, title: x.title, state: x.state, sessionState: x.sessionState, createdAt: x.createdAt,
        lastActivity: x.lastActivity, progressSummary: x.progressSummary, lastReplySummary: x.lastReplySummary,
        parentConversationId: x.parentConversationId, parentName: x.parentName,
      })),
      projects: list(projects).map((p) => ({ projectId: p.projectId, title: p.title })),
    });
  }

  // Copilot Chat's history list arrives in the page's own response to /resources/app-shell-action.
  const CHAT_LIST = /\/resources\/app-shell-action/;
  let chatSig = "";
  // Wherever it sits in a response or the page's start-up data (sometimes as JSON inside a string), find
  // conversationPageHistoryList.
  const MARK = "conversationPageHistoryList";
  function findList(o, depth = 0) {
    if (typeof o === "string") {
      if (!o.includes(MARK) || !/^[[{]/.test(o.trim())) return null;
      try {
        return findList(JSON.parse(o), depth + 1);
      } catch {
        return null;
      }
    }
    if (!o || typeof o !== "object" || depth > 12) return null;
    if (Array.isArray(o[MARK]?.chats)) return o[MARK].chats;
    for (const v of Array.isArray(o) ? o : Object.values(o)) {
      const hit = findList(v, depth + 1);
      if (hit) return hit;
    }
    return null;
  }  function readChats(j) {
    const chats = findList(j);
    if (!Array.isArray(chats) || !chats.length) return;
    const slim = chats.map((c) => ({
      conversationId: c.conversationId, chatName: c.chatName, createTimeUtc: c.createTimeUtc, updateTimeUtc: c.updateTimeUtc,
      path: c.path, isMessageless: c.isMessageless, isScheduledPromptThread: c.isScheduledPromptThread,
    }));
    const sig = slim.map((c) => c.conversationId + ":" + c.updateTimeUtc).join();
    if (sig === chatSig) return;
    chatSig = sig;
    postSessions({ kind: "chat", chats: slim });
  }
  function isChatList(url) {
    try {
      const u = new URL(url, location.href);
      return u.origin === location.origin && CHAT_LIST.test(u.pathname);
    } catch {
      return false;
    }
  }

  // On a full page load the list comes with the page: React Router's start-up data, set by a script as
  // window.__staticRouterHydrationData = JSON.parse("..."), and cleared once the page has started.
  function fromPage() {
    try {
      for (const s of document.scripts) {
        const t = s.textContent || "";
        if (!t.includes(MARK)) continue;
        const m = t.match(/JSON\.parse\(("(?:[^"\\]|\\.)*")\)/s);
        if (m) readChats(JSON.parse(JSON.parse(m[1])));
        return;
      }
    } catch {
      /* not there */
    }
  }
  document.addEventListener("DOMContentLoaded", fromPage);
  setTimeout(fromPage, 5000);

  window.fetch = function (input, init) {
    let url = "";
    try {
      url = typeof input === "string" ? input : input?.url || "";
      if (BACKEND.test(url) && !url.includes("/v1/cost") && !url.includes("/v1/tasks") && Date.now() - lastAt > EVERY_MS) {
        const headers = new Headers(init?.headers || (input instanceof Request ? input.headers : undefined));
        if (headers.has("authorization")) {
          lastAt = Date.now();
          report(url.match(/^https:\/\/[^/]+/)[0], headers).catch(() => {
            lastAt = 0;
          });
        }
      }
    } catch {
      /* never get in Copilot's way */
    }
    const res = origFetch.apply(this, arguments);
    if (isChatList(url)) res.then((r) => r.clone().json()).then(readChats).catch(() => {});
    return res;
  };

  // In case the history list comes by XMLHttpRequest instead.
  const origOpen = XMLHttpRequest.prototype.open;
  XMLHttpRequest.prototype.open = function (method, url) {
    try {
      if (isChatList(String(url))) {
        this.addEventListener("load", () => {
          try {
            readChats(JSON.parse(this.responseText));
          } catch {
            /* not JSON */
          }
        });
      }
    } catch {
      /* never get in Copilot's way */
    }
    return origOpen.apply(this, arguments);
  };
})();