/** Pass a fresh Playwright page and scripts/demo/serve.py. Use the shipped videos on both sides of the sound change. */
import assert from "node:assert/strict";

export default async function checkFeatureVideo(page, base = "http://127.0.0.1:8765") {
  const status = await (await page.request.get(`${base}/api/status`)).json();
  assert.equal(status.me?.email, "alex.morgan@strantheavy.example", "Use the fictional demo only");
  const video = { version: "0.9.6", url: "/whats-new/0.9.6.webm" };
  const pending = { current: video.version, since: "0.9.5", sections: [], video, pledges: 1, objections: 0 };
  await page.route("**/api/whats-new", (route) => route.fulfill({ json: { pending } }));
  await page.route("**/api/whats-new/video", (route) => route.fulfill({ json: { video } }));

  const player = page.locator("video");
  const sound = page.getByRole("button", { name: /Play from the start with sound/ });
  const watch = page.getByRole("button", { name: /Watch what's new in 0\.9\.6/ });
  async function playing(muted) {
    await page.waitForFunction(() => {
      const v = document.querySelector("video");
      return v && !v.paused && v.currentTime > 0.2;
    });
    assert.equal(await player.evaluate((v) => v.muted), muted);
  }

  await page.goto(base);
  await playing(true);
  await player.evaluate((v) => { v.currentTime = 10; });
  await sound.click();
  await playing(false);
  assert(await player.evaluate((v) => v.currentTime < 10), "Start again so the opening jingle plays");
  await sound.waitFor({ state: "hidden" });

  await page.getByRole("button", { name: "Don't play videos after updates" }).click();
  await page.reload();
  await watch.waitFor();
  assert.equal(await player.count(), 0);
  await watch.click();
  await playing(false);
  await page.getByRole("button", { name: "Play videos after updates again" }).click();

  pending.video = { version: "0.9.5", url: "/whats-new/0.9.5.webm" };
  await page.reload();
  await playing(true);
  assert.equal(await sound.count(), 0, "No sound button for the silent video");

  await page.unroute("**/api/whats-new");
  await page.goto(`${base}/about#updates`);
  await watch.click();
  await playing(false);
}
