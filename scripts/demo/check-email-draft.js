/** Drive DraftEmail in the fictional demo only. No Outlook access. */
export default async function checkDraft(page, base, shot = async () => {}, before = false) {
  const status = await (await page.request.get(base + "/api/status")).json();
  if (status.me?.email !== "alex.morgan@strantheavy.example") throw Error("Use the fictional demo");
  const check = (ok, why) => { if (!ok) throw Error(why); };
  await page.goto(base + "/asks");
  const ask = page.getByRole("button", { name: "Send the champion list and three training dates", exact: true });
  await ask.click();
  await page.locator("li[data-row]").filter({ has: ask }).locator('[title^="Reply by email"]').click();
  const form = page.getByRole("region", { name: "Draft an email" });
  const click = name => form.getByRole("button", { name, exact: true }).click();
  const kind = name => form.getByRole("radio", { name, exact: true }).click();
  const body = form.getByLabel("Email", { exact: true });
  await click("Write it");
  await body.waitFor();
  await kind("Reply all");
  await form.evaluate(el => el.scrollIntoView({ block: "start" }));
  await shot("08-mode");
  if (!before) {
    check(await form.getByText(/out of date/).isVisible(), "Mode change needs a rewrite");
    check(await form.getByRole("button", { name: "Copy" }).isDisabled(), "Copy was enabled");
    check(await form.getByRole("button", { name: "Save to Outlook Drafts" }).isDisabled(), "Save was enabled");
  }
  await click("Write it again");
  await form.getByText(/Reply all to/).waitFor();
  const saves = [];
  page.on("request", r => { if (r.url().endsWith("/api/drafts/save")) saves.push(r.postDataJSON()); });
  await click("Save to Outlook Drafts");
  await form.getByRole("button", { name: "Saved" }).waitFor();
  await body.fill("I’ll send the training dates on Friday.");
  await shot("08-edit");
  if (before) return;
  check(saves[0].mode === "reply_all", "Wrong saved mode");
  check(!await form.getByRole("button", { name: "Saved" }).isVisible(), "Stale Saved");
  await click("Save changes");
  await form.getByRole("button", { name: "Saved" }).waitFor();
  check(saves[1].body === await body.inputValue(), "Stale body");
  await kind("New email");
  await click("Write it again");
  await form.getByLabel("Subject").waitFor();
  await click("Save to Outlook Drafts");
  await form.getByRole("button", { name: "Saved" }).waitFor();
  await form.getByLabel("Subject").fill("New dates");
  check(await form.getByRole("button", { name: "Save changes" }).isEnabled(), "Stale subject");
  await click("Save changes");
  await form.getByRole("button", { name: "Saved" }).waitFor();
  await form.getByLabel("To", { exact: true }).fill("team@fictional.example");
  check(await form.getByRole("button", { name: "Save changes" }).isEnabled(), "Stale recipients");
  return { passed: 8 };
}
