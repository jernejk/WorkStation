/** A saved Looks Done suggestion from an earlier prompt still allows individual review. */
export default async function checkOlderPrompt(page, base, shot = async () => {}) {
  const status = await (await page.request.get(base + "/api/status")).json();
  if (status.me?.email !== "alex.morgan@strantheavy.example") throw Error("Use the fictional demo");
  await page.route(url => url.pathname === "/api/asks", async route => {
    const data = await (await route.fetch()).json();
    const suggestion = data.asks.find(a => a.proposal?.verdict === "done");
    suggestion.check_notice = { kind: "older_prompt" };
    await route.fulfill({ json: data });
  });
  await page.goto(base + "/asks");
  const preview = page.getByRole("region", { name: "Review suggestions" });
  await preview.getByText("Earlier suggestion.").waitFor();
  await preview.getByRole("button", { name: "Review", exact: true }).click();
  const review = page.getByRole("region", { name: "Review", exact: true });
  await review.getByText("Earlier suggestion.").waitFor();
  if (await review.getByRole("button", { name: /Done all/ }).count()) throw Error("Older suggestion counted in Done all");
  await review.getByRole("button", { name: /Not yet/ }).waitFor();
  await shot("37-older");
  await shot("37-older", 390);
  if (await review.evaluate(el => el.scrollWidth > el.clientWidth)) throw Error("Review does not fit");
  return { passed: ["older suggestion in preview and review", "excluded from bulk", "individual review", "narrow layout"] };
}
