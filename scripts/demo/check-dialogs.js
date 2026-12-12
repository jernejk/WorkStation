import { meetingPage } from "./check-panels.js";

/** Keyboard and focus checks in a fresh fictional demo. Check both WebKit tab modes. */
export default async function checkDialogs(page, base, shot = async () => {}, before = false) {
  const { contacts, make } = await meetingPage(page, base);
  const check = (ok, why) => { if (!ok) throw Error(why); };
  const focused = loc => loc.evaluate(el => el === document.activeElement);
  const dialogs = page.getByRole("dialog");
  const press = key => page.keyboard.press(key);
  async function cycles() {
    const top = dialogs.last();
    const controls = await top.evaluateHandle(el => [...el.querySelectorAll("button, a[href], input, textarea, select, summary, [tabindex]")]
      .filter(control => control.tabIndex >= 0 && !control.matches(":disabled") && control.getClientRects().length &&
        getComputedStyle(control).visibility !== "hidden"));
    const count = await controls.evaluate(items => items.length);
    check(count > 1, "Expected a choice of dialog controls");
    for (const modifier of ["", "Alt+"]) {
      await top.focus();
      for (let i = 0; i <= count; i++) {
        await press(modifier + "Tab");
        check(await controls.evaluate((items, n) => document.activeElement === items[n], i % count),
          modifier + "Tab escaped or skipped a control");
      }
      for (let i = count - 1; i >= 0; i--) {
        await press(modifier + "Shift+Tab");
        check(await controls.evaluate((items, n) => document.activeElement === items[n], i),
          modifier + "Shift+Tab escaped or skipped a control");
      }
    }
    await controls.dispose();
  }
  await page.route("**/api/events/*/prep", r => r.fulfill({ json: { prep: make("Agree on the next training dates.") } }));
  await page.goto(base + "/topics/1?tab=meetings");
  const open = page.getByRole("button", { name: /Prep me|✓ Brief/ }).first();
  await open.click();
  const cite = page.getByRole("button", { name: contacts[0].title, exact: true });
  await cite.click();
  await dialogs.last().getByRole("heading", { name: contacts[0].title, exact: true }).waitFor();
  await shot("11-drawer", 390);
  if (!before) {
    check(await dialogs.last().evaluate(el => el.scrollWidth <= el.clientWidth &&
      el.querySelector("h2").clientWidth > 200 && el.querySelector('button[aria-label="Close"]').getBoundingClientRect().right <= innerWidth),
      "Drawer title or close control cut off");
  }
  await page.setViewportSize({ width: 1280, height: 800 });
  if (!before) {
    check(await page.getByRole("dialog", { name: contacts[0].title }).count() === 1, "Drawer name");
    await cycles();
    const launch = dialogs.last().getByRole("button", { name: "Start in Copilot" }).first();
    await launch.click();
    await page.locator("#copilot-prompt").waitFor();
    await cycles();
    await press("Escape");
    check(await dialogs.count() === 2 && await focused(launch), "Return from Copilot");
  }
  await press("Escape");
  await shot("11-escape");
  if (before) return;
  check(await dialogs.count() === 1 && await focused(cite), "Return to citation");
  await cycles();
  await press("Escape");
  check(await dialogs.count() === 0 && await focused(open), "Return from brief");
  const tabs = page.getByRole("tablist", { name: "Sections" }).getByRole("tab");
  await tabs.nth(2).focus();
  for (const [key, index] of [["ArrowRight", 3], ["ArrowLeft", 2], ["Home", 0], ["ArrowLeft", -1], ["ArrowRight", 0], ["End", -1]]) {
    await press(key);
    const tab = tabs.nth(index);
    check(await focused(tab) && await tab.getAttribute("aria-selected") === "true" &&
      await tabs.evaluateAll(els => els.filter(el => el.tabIndex === 0).length === 1), "Topic navigation " + key);
  }
  return { passed: 23 };
}
