/** Run with page.evaluate(checkCopilot) on the fictional demo's /asks page. No real clipboard writes or tabs. */
export default async function checkCopilot() {
  const check = (ok, message) => { if (!ok) throw Error(message); };
  const status = await (await fetch("/api/status")).json();
  check(status.me?.email === "alex.morgan@strantheavy.example", "Requires the fictional demo");
  const waitFor = async (condition) => {
    for (let n = 0; n < 200; n++) {
      if (condition()) return;
      await new Promise((resolve) => setTimeout(resolve, 25));
    }
    throw Error("Timed out waiting for " + condition);
  };
  const row = () => [...document.querySelectorAll("li[data-row]")].find(r => r.innerText.includes("Review the intranet proposal pricing"));
  const button = (root, name) => [...root.querySelectorAll("button")].find(b => b.innerText.trim() === name);
  await waitFor(row);
  button(row(), "✨ Copilot Chat").click();
  await waitFor(() => document.querySelector("#copilot-prompt"));
  const prompt = document.querySelector("#copilot-prompt");
  const dialog = prompt.closest("[role=dialog]");
  const result = () => dialog.querySelector("[role=status]").innerText;
  const alert = () => dialog.querySelector("[role=alert]");
  const click = name => button(dialog, name).click();
  const edit = text => {
    // Use the native setter so React sees the input event as a change.
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(prompt, text);
    prompt.dispatchEvent(new Event("input", { bubbles: true }));
  };
  const originalOpen = window.open;
  const originalClipboard = Object.getOwnPropertyDescriptor(navigator, "clipboard");
  let block = true, fail = false, lastCopy, lastUrl;
  const clipboard = { writeText: async text => {
    if (fail) throw Error("Clipboard denied");
    lastCopy = text;
  } };
  Object.defineProperty(navigator, "clipboard", { value: clipboard, configurable: true });
  window.open = () => block ? null : { location: { replace(url) { lastUrl = url; } } };
  try {
    const original = prompt.value;
    const urls = original.match(/https?:\/\/[^\n]+/g) || [];
    check(urls.length === 4, "Expected the conversation and three documents");
    click("Copy");
    await waitFor(() => result().includes("Prompt copied"));
    check(lastCopy === original && !lastUrl && !result().includes("tab"), "Copy alone changed the draft or opened a tab");

    // A titled link and a quoted link both count. New references must follow their own heading.
    const notes = `Read [the email](${urls[0]} "Source")\n\nSources:\n- File: “${urls[1]}”\n\nInclude a short summary.`;
    edit(notes);
    check(dialog.innerText.includes("2 missing links"), "Missed a quoted or titled link");
    click("Copy");
    await waitFor(() => result().includes("Prompt copied"));
    check(lastCopy.startsWith(notes + "\n\nSources:\n- "), "Appended references under the user's last instruction");

    const changed = `Read [the email](${urls[0]}), ${urls[1]}?extra=1, [prices](${urls[2]}!) and <${urls[3]}?>`;
    edit(changed);
    const include = dialog.querySelector("input[type=checkbox]");
    check(!result() && include?.checked && dialog.innerText.includes("3 missing links"), "Missed a prefix URL or kept a stale result");
    include.click();
    click("Copy");
    await waitFor(() => result().includes("Prompt copied"));
    check(lastCopy === changed && !dialog.innerText.includes("Intranet pricing.xlsx"), "Omitted link still shown or copied");
    include.click();
    click("Copy and open Copilot Chat ↗");
    await waitFor(() => result().includes("Prompt copied"));
    check(lastCopy === prompt.value && lastCopy.startsWith(changed), "Lost the edit");
    check(urls.slice(1).every(url => lastCopy.split("\n").some(line => line.endsWith(url))), "A link is absent");
    check(lastCopy.split(urls[0]).length === 2, "Duplicated the inline link");
    check(result().includes("didn’t open") && dialog.querySelector("a").href.endsWith("/chat"), "Missing tab retry link");

    block = false;
    fail = true;
    edit("Recheck the totals.");
    click("Use Cowork instead ↗");
    await waitFor(() => alert() && prompt.selectionStart === 0 && prompt.selectionEnd === prompt.value.length);
    check(document.activeElement === prompt && urls.every(url => prompt.value.includes(url)), "Manual copy needs all links selected");
    check(!result().includes("copied") && lastUrl.endsWith("/cowork") && result().includes("Opened a tab for Cowork"), "Incorrect tab or copy result");

    block = true;
    Object.defineProperty(navigator, "clipboard", { value: undefined, configurable: true });
    click("Use Cowork instead ↗");
    await waitFor(() => alert() && dialog.querySelector("a"));
    check(!result().includes("copied") && dialog.querySelector("a").href.endsWith("/cowork"), "Missing recovery for both failures");
    click("Write it again");
    await waitFor(() => !prompt.isConnected && document.querySelector("#copilot-prompt"));
    check(!alert() && !result() && document.querySelector("#copilot-prompt").value === original, "New draft kept a stale result");
  } finally {
    window.open = originalOpen;
    if (originalClipboard) Object.defineProperty(navigator, "clipboard", originalClipboard);
    else delete navigator.clipboard;
  }
}
