"""A version's feature video (#204), recorded from the demo world: the walkthrough What's new plays after an update.

Each scene is a few clicks on the real app (scripts/demo/serve.py, fictional data, nothing leaving this machine) with a
caption drawn in the page, so the video reads with the sound off (there is none). Playwright records it; ffmpeg makes
the small WebM the app plays and an MP4 for GitHub. Like shoot.py, it runs from its own venv with Playwright, and the
frontend must be built (npm --prefix frontend run build):

    %TEMP%\\ws-demo-venv\\Scripts\\python.exe scripts\\demo\\record.py 0.9.0

It writes frontend/public/whats-new/<version>.webm (the app's, about 2 MB) and desktop/dist/whats-new-<version>.mp4
(for the release notes; not committed). The scenes are the ones for that version (SCENES); a new version adds its own.
Name the video in saw/data/whats_new.md under the version's heading: "Video: <version>.webm".
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from playwright.sync_api import Locator, Page, Route, sync_playwright

sys.path.insert(0, str(Path(__file__).parent))
from shoot import INIT, STILL, Server, morning_tz  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "frontend" / "public" / "whats-new"
SIZE = {"width": 1280, "height": 800}

# A caption card (bottom left, as in the teaser) and a pointer that glides to what's clicked: the recording has neither.
OVERLAY = """
(() => {
  if (document.getElementById('ws-rec-style')) return;
  const style = document.createElement('style');
  style.id = 'ws-rec-style';
  style.textContent = `
    #ws-rec-caption { position: fixed; left: 32px; bottom: 32px; z-index: 2147483647; max-width: 620px;
      padding: 16px 22px; border-radius: 14px; background: rgba(15, 23, 42, .92); color: #fff;
      box-shadow: 0 12px 40px rgba(0,0,0,.45); border: 1px solid rgba(148,163,184,.25);
      font: 600 26px/1.2 'Segoe UI', system-ui, sans-serif; opacity: 0; transform: translateY(8px);
      transition: opacity .35s ease, transform .35s ease; pointer-events: none; }
    #ws-rec-caption.on { opacity: 1; transform: none; }
    #ws-rec-caption small { display: block; margin-top: 6px; font: 400 17px/1.35 'Segoe UI', system-ui, sans-serif; color: #cbd5e1; }
    #ws-rec-pointer { position: fixed; left: 0; top: 0; z-index: 2147483646; width: 22px; height: 22px; margin: -11px 0 0 -11px;
      border-radius: 50%; background: rgba(250, 204, 21, .9); box-shadow: 0 0 0 6px rgba(250, 204, 21, .25);
      transition: transform .7s cubic-bezier(.4,0,.2,1); pointer-events: none; }
    #ws-rec-pointer.tap { box-shadow: 0 0 0 14px rgba(250, 204, 21, .15); }`;
  document.documentElement.appendChild(style);
  const cap = document.createElement('div'); cap.id = 'ws-rec-caption'; document.documentElement.appendChild(cap);
  const ptr = document.createElement('div'); ptr.id = 'ws-rec-pointer';
  ptr.style.transform = `translate(${window.__wsPointer?.[0] ?? 1180}px, ${window.__wsPointer?.[1] ?? 700}px)`;
  document.documentElement.appendChild(ptr);
})();
"""


class Film:
    def __init__(self, page: Page, server: Server, opened: float):
        self.page, self.server, self.opened = page, server, opened
        self.pointer = (1180, 700)
        self.start: float | None = None  # seconds into the raw recording when the first page was ready

    def go(self, path: str) -> None:
        """Open a page. After the first, it's the app's own navigation, not a reload, so the video never shows a
        blank page or "Loading…" between scenes; the clip starts once the first page is ready."""
        if self.page.url.startswith(self.server.base):
            self.page.evaluate("p => { history.pushState({}, '', p); dispatchEvent(new PopStateEvent('popstate')); }", path)
        else:
            self.page.goto(self.server.base + path, wait_until="networkidle")
            self.page.add_style_tag(content=STILL.replace("transition:none!important;", ""))
        try:
            self.page.wait_for_function("() => !document.body.innerText.includes('Loading…')", timeout=15000)
        except Exception:
            print(f"  {path}: still says Loading… after 15 s")
        self.page.wait_for_load_state("networkidle")
        self.page.wait_for_timeout(400)
        self._overlay()
        if self.start is None:
            self.start = time.monotonic() - self.opened

    def _overlay(self) -> None:
        self.page.evaluate(f"window.__wsPointer = [{self.pointer[0]}, {self.pointer[1]}]")
        self.page.evaluate(OVERLAY)

    def caption(self, title: str, sub: str = "") -> None:
        self._overlay()
        self.page.evaluate(
            """([t, s]) => { const c = document.getElementById('ws-rec-caption');
                c.classList.remove('on'); setTimeout(() => { c.innerHTML = t + (s ? `<small>${s}</small>` : '');
                c.classList.add('on'); }, 250); }""", [title, sub])
        self.page.wait_for_timeout(600)

    def hide(self) -> None:
        """Take the caption down, before a page changes under it."""
        self.page.evaluate("() => document.getElementById('ws-rec-caption')?.classList.remove('on')")
        self.page.wait_for_timeout(350)

    def hold(self, seconds: float) -> None:
        self.page.wait_for_timeout(int(seconds * 1000))

    def click(self, target: Locator) -> None:
        target.scroll_into_view_if_needed()
        box = target.bounding_box()
        x, y = box["x"] + min(box["width"] / 2, 40), box["y"] + box["height"] / 2
        self._overlay()
        self.page.evaluate("([x, y]) => { document.getElementById('ws-rec-pointer').style.transform = `translate(${x}px, ${y}px)`; }", [x, y])
        self.pointer = (x, y)
        self.page.wait_for_timeout(800)
        self.page.evaluate("() => { const p = document.getElementById('ws-rec-pointer'); p.classList.add('tap'); setTimeout(() => p.classList.remove('tap'), 250); }")
        target.click()

    def row(self, text: str) -> Locator:
        return self.page.locator("li[data-row]").filter(has_text=text).first


# ------------------------------------------------------------------ 0.9.0


def scenes_0_9_0(f: Film) -> None:
    f.go("/")
    f.caption("What's new in WorkStation 0.9", "A minute of the highlights")
    f.hold(3)

    f.go("/asks")
    f.caption("Replies written for you", "Say what you want in a line, and your AI model drafts the email")
    row = f.row("Send the champion list and three training dates")
    f.click(row.get_by_role("button", name="Send the champion list and three training dates", exact=True))
    f.hold(1)
    f.click(row.locator('[title^="Reply by email"]').first)
    f.hold(1)
    f.click(f.page.get_by_role("button", name="Write it", exact=True))
    f.page.locator("textarea[aria-label=Email]").wait_for()
    f.hold(2.5)
    f.caption("Copy it, or save it to Outlook Drafts", "Saving is off until you turn it on. WorkStation never sends anything.")
    f.hold(3.5)

    f.page.keyboard.press("Escape")  # close the draft, staying on Asked of me
    f.hold(0.6)
    f.caption("Reply in Teams", "Your next message in the chat, to edit and post on your click")
    row = f.row("Send an estimate for the shift-hours fix")
    f.click(row.get_by_role("button", name="Send an estimate for the shift-hours fix", exact=True))
    f.hold(1)
    f.click(row.locator('[title^="Reply in the Teams chat"]').first)
    f.page.locator("#teams-reply-body").wait_for()
    f.hold(4.5)

    f.page.keyboard.press("Escape")
    f.hold(0.6)
    f.page.evaluate("window.scrollTo({top: 0, behavior: 'smooth'})")
    f.caption("Lists that clear themselves", "Check what I've done spots what looks finished, and shows why")
    f.click(f.page.get_by_role("button", name="Review", exact=True).first)
    f.page.locator("section[aria-label=Review]").wait_for()
    f.hold(3)
    f.click(f.page.locator("section[aria-label=Review]").get_by_role("button", name="✓ Done"))
    f.hold(3)

    _updates(f, "0.8.0", "0.9.0")
    f.caption("Updates install themselves", "At a quiet moment, from GitHub. What's new shows you what changed.")
    f.hold(5)
    f.page.unroute("**/api/updates")
    f.page.unroute("**/api/status")

    f.go("/settings#privacy")
    card = f.page.locator("#privacy")
    card.scroll_into_view_if_needed()
    f.caption("An anonymous daily usage summary", "Counts only. About shows exactly what's sent; turn it off here.")
    f.hold(5)

    f.go("/")
    f.caption("That's 0.9", "Everything else is in the full list of changes")
    f.hold(3)


def _updates(f: Film, current: str, nxt: str) -> None:
    """About → Version and updates, on ``current`` with ``nxt`` downloaded and ready (as shoot.py's about_updates)."""
    now = datetime.now(timezone.utc)
    info = {
        "current": current, "enabled": True, "folder_url": "https://releases.workstation.example/",
        "checked_at": now.isoformat(), "error": None, "available": True, "update_now": None, "download": None,
        "latest": {"version": nxt, "title": f"WorkStation {nxt}", "published": now.isoformat(),
                   "installer": f"WorkStation-Setup-{nxt}.exe", "installer_url": None, "manifest": None, "full": False,
                   "notes": "- Faster start-up\n- Smaller fixes across Today and Asked of me"},
        "ready": {"version": nxt, "bytes": 18_400_000, "downloaded": 6_200_000, "changes": 214, "removed": 3},
        "result": None, "failure": None, "auto": True,
    }

    def status(route: Route) -> None:
        route.fulfill(json={**route.fetch().json(), "version": current, "update": info})

    f.page.route("**/api/updates", lambda route: route.fulfill(json=info))
    f.page.route("**/api/status", status)
    f.go("/about#updates")
    section = f.page.locator("#updates")
    section.get_by_role("button", name="Update now").wait_for()
    section.scroll_into_view_if_needed()


SCENES = {"0.9.0": scenes_0_9_0}


# ------------------------------------------------------------------ 0.9.4


def scenes_0_9_4(f: Film) -> None:
    f.go("/")
    f.caption("What's new in WorkStation 0.9.4", "Schedule things for later, and know when collecting stops")
    f.hold(3)

    row = f.page.locator("[data-row]").filter(has_text="suggested coffee in Sydney").first
    row.scroll_into_view_if_needed()
    f.click(row.get_by_text("suggested coffee in Sydney").first)
    f.hold(0.8)
    f.click(row.get_by_role("button", name="⏰ Schedule…"))
    dialog = f.page.locator("[role=dialog][aria-labelledby=schedule-h]")
    dialog.get_by_text("Suggested").first.wait_for()
    f.caption("Remind me later", "It suggests when, from what was said. Due reminders show on Today and in Windows.")
    f.hold(4.5)
    f.page.keyboard.press("Escape")
    f.hold(0.6)

    f.hide()
    f.go("/asks")
    row = f.row("Draft the wave 2 comms plan with Mei by Friday")
    f.click(row.get_by_role("button", name="Draft the wave 2 comms plan with Mei by Friday", exact=True))
    f.hold(0.8)
    f.click(row.get_by_role("button", name="⏰ Schedule…"))
    dialog = f.page.locator("[role=dialog][aria-labelledby=schedule-h]")
    dialog.get_by_text("Free/busy only").wait_for()
    f.caption("Block time to do it", "Free slots in your working hours, and whether a colleague is free in each")
    f.hold(3.5)
    f.caption("Book it on your own calendar", "A private focus block with nobody invited. Off until you turn it on.")
    f.hold(3.5)
    f.page.keyboard.press("Escape")
    f.hold(0.6)

    now = datetime.now(timezone.utc)

    def signed_out(route: Route) -> None:
        body = route.fetch().json()
        body["collection"] = {"kind": "signin", "failed_runs": 104, "since": now.replace(hour=0).isoformat(),
                              "last_success": now.replace(hour=0).isoformat(), "error": "me.tools/call: connector Failed 401",
                              "portal": "https://portal.azure.com/#browse/Microsoft.Web%2Fconnections"}
        route.fulfill(json=body)

    f.page.route("**/api/status", signed_out)
    f.hide()
    f.go("/")
    f.page.get_by_text("Microsoft 365 needs signing in again", exact=True).wait_for()
    f.caption("Told when collecting stops", "If Microsoft 365 needs signing in again, every page says so, and how to fix it")
    f.hold(4.5)
    f.page.unroute("**/api/status")  # signed in again: Check again finds it working, and the banner goes
    f.click(f.page.get_by_role("button", name="Check again"))
    f.page.get_by_text("Microsoft 365 needs signing in again", exact=True).wait_for(state="detached")
    f.hold(1.5)

    f.hide()
    f.go("/settings?tab=work#topics")
    f.page.get_by_role("tab", name="Clients and topics").click()
    button = f.page.get_by_role("button", name="Choose active topics…")
    button.wait_for()
    f.click(button)
    f.hold(0.6)
    for name in ("Guest access review", "Intranet proposal"):
        f.click(f.page.locator("label", has_text=name).locator("input[type=checkbox]").first)
        f.hold(0.4)
    f.caption("Tidier topics", "Inactive ones are hidden, and several change with one Save")
    f.hold(4)

    f.hide()
    f.caption("That's 0.9.4", "Thanks to Jernej Kavka for Schedule. Everything else is in the full list of changes.")
    f.hold(3.5)


SCENES = {"0.9.0": scenes_0_9_0, "0.9.4": scenes_0_9_4}


# ------------------------------------------------------------------


def encode(raw: Path, start: float, webm: Path, mp4: Path) -> None:
    ff = shutil.which("ffmpeg") or sys.exit("ffmpeg isn't installed: winget install Gyan.FFmpeg")
    trim = ["-ss", f"{start:.2f}", "-i", str(raw)]
    webm.parent.mkdir(parents=True, exist_ok=True)
    mp4.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([ff, "-loglevel", "error", "-y", *trim, "-an", "-r", "25", "-c:v", "libvpx-vp9", "-b:v", "0",
                    "-crf", "38", "-row-mt", "1", "-deadline", "good", "-cpu-used", "2", str(webm)], check=True)
    subprocess.run([ff, "-loglevel", "error", "-y", *trim, "-an", "-r", "25", "-c:v", "libx264", "-crf", "23",
                    "-preset", "slow", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(mp4)], check=True)


def main() -> None:
    p = argparse.ArgumentParser(description="Record a version's feature video from the demo world.")
    p.add_argument("version", choices=sorted(SCENES))
    p.add_argument("--port", type=int, default=8766)
    p.add_argument("--headed", action="store_true")
    args = p.parse_args()

    tz = morning_tz()
    print(f"starting the demo server ({tz})…")
    server = Server(args.port, tz)
    tmp = Path(tempfile.mkdtemp(prefix="ws-record-"))
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge", headless=not args.headed)
            ctx = browser.new_context(viewport=SIZE, device_scale_factor=1, color_scheme="dark", timezone_id=tz,
                                      locale="en-AU", record_video_dir=str(tmp), record_video_size=SIZE)
            ctx.add_init_script(INIT)
            page = ctx.new_page()
            opened = time.monotonic()
            film = Film(page, server, opened)
            SCENES[args.version](film)
            start = film.start or 0.0
            raw = Path(page.video.path())
            ctx.close()
            browser.close()
        webm = OUT / f"{args.version}.webm"
        mp4 = ROOT / "desktop" / "dist" / f"whats-new-{args.version}.mp4"
        encode(raw, start, webm, mp4)
        print(f"  {webm.relative_to(ROOT)}  {webm.stat().st_size // 1024} KB")
        print(f"  {mp4.relative_to(ROOT)}  {mp4.stat().st_size // 1024} KB")
    finally:
        server.stop()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
