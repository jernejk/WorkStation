/** Exercise prompt copy without touching the system clipboard or opening external pages. */
export default async function checkCopilotLinks(page, base, shot = async () => {}, before = false) {
  const status = await (await page.request.get(base + "/api/status")).json();
  if (status.me?.email !== "alex.morgan@strantheavy.example") throw Error("Use the fictional demo");
  const check = (ok, why) => { if (!ok) throw Error(why); };
  await page.addInitScript(() => {
    window.demoCopy = { denied: true, value: "", opened: 0 };
    Object.defineProperty(navigator, "clipboard", { value: {
      writeText: async text => {
        if (window.demoCopy.denied) throw Error("No clipboard");
        window.demoCopy.value = text;
      },
    } });
    window.open = () => { window.demoCopy.opened++; return null; };
  });
  await page.goto(base + "/asks");
  const response = page.waitForResponse(r => r.url().endsWith("/api/copilot/prompt"));
  const pricing = page.locator("li[data-row]").filter({ hasText: "Review the intranet pricing" });
  await pricing.getByRole("button", { name: /Copilot Chat/ }).click();
  const { links } = await (await response).json();
  const prompt = page.locator("#copilot-prompt");
  await prompt.waitFor();
  const dialog = page.getByRole("dialog");
  await shot("09-links");
  const action = dialog.getByRole("button", { name: /Copy and open/ });
  await shot("09-links", 390);
  await page.setViewportSize({ width: 1280, height: 800 });
  if (before) return;
  check(links.length > 1, "Demo lacks references");
  const value = await prompt.inputValue();
  check(links.every(l => value.includes(l.url)), "Draft omitted a listed URL");
  const references = dialog.getByText(/Links in this prompt/).locator("..");
  const original = links[0];
  for (const suffix of ["-edited", "?changed=1", "#other", ")/revision", "]/revision"]) {
    await prompt.fill(value.split(original.url).join(original.url + suffix));
    const labels = await references.innerText();
    check(!labels.includes(original.name) && links.slice(1).every(l => labels.includes(l.name)),
      "An edited URL still lists the original reference or hides an unchanged one");
  }
  await prompt.fill(value.split(original.url).join(`"${original.url}!"`));
  check(!(await references.innerText()).includes(original.name), "A quoted edit kept the original reference");
  await prompt.fill(value.split(original.url).join(`(${original.url})/revision`));
  check(!(await references.innerText()).includes(original.name), "A revised link kept the original reference");
  for (const wrapped of [`(${original.url}).`, `"${original.url}"`, `[${original.url}],`, `‘${original.url}’.`, `<${original.url}>`,
    `<${original.url}>next`, `[Read](${original.url})next`, `[Read](${original.url} "Meeting notes")`]) {
    await prompt.fill(value.split(original.url).join(wrapped));
    check((await references.innerText()).includes(original.name), "Punctuation hid an intact reference");
  }
  await prompt.fill(value);
  await action.click();
  await dialog.getByRole("alert").waitFor();
  check(await prompt.evaluate(el => el === document.activeElement && el.selectionStart === 0 && el.selectionEnd === el.value.length),
    "Select the prompt for manual copy");
  check(await page.evaluate(() => window.demoCopy.opened === 0), "Opened despite copy failure");
  await shot("09-manual");
  await shot("09-manual", 390);
  check(await dialog.evaluate(el => el.scrollWidth <= el.clientWidth), "Narrow dialog overflow");
  await page.evaluate(() => { window.demoCopy.denied = false; });
  await action.click();
  await dialog.getByText(/Copied. If no window opened/).waitFor();
  const result = await page.evaluate(() => window.demoCopy);
  check(result.value === value && result.opened === 1, "Copy and open did not use the exact prompt");
  check(await dialog.getByRole("link", { name: /open Copilot Chat/i }).isVisible(), "Blocked window has no direct link");
  await prompt.fill("Summarise the conversation.");
  check(!await dialog.getByText(/Links in this prompt/).count(), "Removed URLs still listed");
  await dialog.getByRole("button", { name: "Copy", exact: true }).click();
  check(await page.evaluate(() => window.demoCopy.value === "Summarise the conversation." && window.demoCopy.opened === 1),
    "Copy alone should respect edits and leave windows alone");
  return { passed: 24 };
}
