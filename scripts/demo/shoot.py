"""Screenshots of every main page, from the demo world (scripts/demo/serve.py), for the README and guides.

Playwright isn't one of WorkStation's dependencies, so this runs from its own venv outside the repo, and drives the
Edge that's already installed (no browser download). Once:

    python -m venv %TEMP%\\ws-demo-venv
    %TEMP%\\ws-demo-venv\\Scripts\\pip install playwright

Then, from the repo root (the frontend must be built: npm --prefix frontend run build):

    %TEMP%\\ws-demo-venv\\Scripts\\python.exe scripts\\demo\\shoot.py            # everything
    %TEMP%\\ws-demo-venv\\Scripts\\python.exe scripts\\demo\\shoot.py today ask  # just these (file names without .png)

It starts serve.py with the repo's .venv, in a time zone where it's about 8:30 am (so today's meetings are still
ahead), takes the shots in dark mode at 1440x900, writes docs/images/features/*.png and docs/images/setup/*.png, and
stops the server. The setup wizard needs Azure, so its API calls are answered here (page.route) instead.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from playwright.sync_api import Page, Route, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
FEATURES = ROOT / "docs" / "images" / "features"
SETUP = ROOT / "docs" / "images" / "setup"
ME = "alex.morgan@strantheavy.example"
VIEWPORT = {"width": 1440, "height": 900}
MAX_BYTES = 600_000

INIT = """
localStorage.setItem("saw_theme", "dark");
localStorage.setItem("saw_text_size", "md");
localStorage.setItem("saw_people_view", "orbit");
localStorage.setItem("saw_conv_pane", "1");
localStorage.setItem("saw_asks_view", "asks");
localStorage.setItem("saw_asks_group", "due");
localStorage.setItem("saw_usage_open", "1");
"""
STILL = ("*,*::before,*::after{animation-duration:0s!important;animation-delay:0s!important;"
         "transition:none!important;caret-color:transparent!important}")


def morning_tz(now: datetime | None = None, at: float = 8.6) -> str:
    """An Etc/GMT zone where it's about `at` o'clock now (Etc/GMT-10 is UTC+10)."""
    now = now or datetime.now(timezone.utc)
    offset = round(at - (now.hour + now.minute / 60))
    offset = (offset + 12) % 24 - 12  # -12..+11
    if offset == 0:
        return "Etc/GMT"
    return f"Etc/GMT{-offset:+d}"


class Server:
    def __init__(self, port: int, tz: str):
        self.base = f"http://127.0.0.1:{port}"
        self.log: list[str] = []
        self.proc = subprocess.Popen(
            [str(ROOT / ".venv" / "Scripts" / "python.exe"), str(Path(__file__).with_name("serve.py")),
             "--port", str(port), "--tz", tz, "--stop-on-eof"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=ROOT)
        threading.Thread(target=self._drain, daemon=True).start()
        deadline = time.time() + 180
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise SystemExit("serve.py stopped:\n" + "\n".join(self.log[-30:]))
            try:
                self.get("/api/status")
                return
            except OSError:
                time.sleep(1)
        self.stop()
        raise SystemExit("serve.py didn't start in time")

    def _drain(self) -> None:
        for line in self.proc.stdout:
            self.log.append(line.rstrip())

    def get(self, path: str):
        with urllib.request.urlopen(self.base + path, timeout=30) as r:
            return json.loads(r.read())

    def stop(self) -> None:
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            self.proc.kill()
            self.proc.wait()


class Shots:
    def __init__(self, page: Page, server: Server):
        self.page, self.server = page, server

    def go(self, path: str) -> None:
        self.page.goto(self.server.base + path, wait_until="networkidle")
        self.settle()

    def settle(self, ms: int = 700) -> None:
        self.page.add_style_tag(content=STILL)
        self.page.wait_for_load_state("networkidle")
        self.page.wait_for_timeout(ms)
        self.page.mouse.move(VIEWPORT["width"] - 2, VIEWPORT["height"] - 2)

    def snap(self, folder: Path, name: str, target=None, full_page: bool = False) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{name}.png"
        (target or self.page).screenshot(path=str(path), **({"full_page": True} if full_page else {}))
        size = path.stat().st_size
        print(f"  {path.relative_to(ROOT)}  {size // 1024} KB{'  (over budget)' if size > MAX_BYTES else ''}")

    def row(self, text: str):
        return self.page.locator("li[data-row]").filter(has_text=text).first

    def expand(self, text: str):
        row = self.row(text)
        row.get_by_role("button", name=text, exact=True).click()
        return row


# ------------------------------------------------------------------ the main pages
# Each takes Shots and saves one image in docs/images/features. The file name is the function name, with - for _.


def today(x: Shots) -> None:
    x.go("/")
    x.page.get_by_role("button", name=re.compile("Start my day")).click()
    x.page.get_by_text("Prepare for this one first").wait_for()
    x.settle()
    x.snap(FEATURES, "today")


def meeting_prep(x: Shots) -> None:
    x.go("/")
    x.page.get_by_role("button", name=re.compile("Start my day")).click()
    first = x.page.get_by_text("Prepare for this one first", exact=True).locator("..")
    first.get_by_role("button", name="Prep", exact=True).click()
    x.page.get_by_text("Talking points").first.wait_for()
    x.settle()
    x.snap(FEATURES, "meeting-prep")


def asked_of_me(x: Shots) -> None:
    x.go("/asks?review=1")
    x.page.locator("section[aria-label=Review]").wait_for()
    x.settle()
    x.snap(FEATURES, "asked-of-me")


def start_in_copilot(x: Shots) -> None:
    x.go("/asks")
    row = x.expand("Review the intranet proposal pricing by midday")
    row.get_by_role("button", name=re.compile("Start in Copilot")).click()
    x.page.get_by_text("rate card").first.wait_for()
    x.settle()
    x.snap(FEATURES, "start-in-copilot")


def topic(x: Shots) -> None:
    pid = next(p["id"] for p in x.server.get("/api/projects")["projects"] if p["name"] == "Copilot pilot: wave 2")
    x.go(f"/topics/{pid}")
    x.snap(FEATURES, "topic")


def files(x: Shots) -> None:
    x.go("/files")
    x.snap(FEATURES, "files")


def conversations(x: Shots) -> None:
    x.go("/conversations")
    x.page.get_by_text("Wave 2 champions and training dates").first.click()
    x.settle(1200)
    x.snap(FEATURES, "conversations")


def viva_engage(x: Shots) -> None:
    x.go("/conversations")
    x.page.locator("select").filter(has=x.page.locator("option[value=engage]")).first.select_option("engage")
    x.settle()
    x.page.get_by_text("Reusing the Harbourside guest playbook").first.click()
    x.settle(1200)
    x.snap(FEATURES, "viva-engage")


def search(x: Shots) -> None:
    x.go("/search?q=champion")
    x.snap(FEATURES, "search")


def ask(x: Shots) -> None:
    sid = next(s["id"] for s in x.server.get("/api/ask/sessions") if "Harbourside" in (s.get("title") or ""))
    x.go(f"/ask?session={sid}")
    x.snap(FEATURES, "ask")


def copilot(x: Shots) -> None:
    x.go("/copilot")
    x.snap(FEATURES, "copilot")


def profile(x: Shots) -> None:
    x.go("/me")
    x.snap(FEATURES, "profile")


def people(x: Shots) -> None:
    x.go("/people")
    x.settle(1500)
    x.snap(FEATURES, "people")


def work_patterns(x: Shots) -> None:
    x.go("/patterns")
    x.settle(1200)
    x.snap(FEATURES, "work-patterns")


def token_burn(x: Shots) -> None:
    x.go("/token-burn")
    x.page.get_by_role("button", name="Expand all").click()
    x.settle(1500)
    x.snap(FEATURES, "token-burn")


def name_crimes(x: Shots) -> None:
    x.go("/name-crimes")
    x.snap(FEATURES, "name-crimes")


def about_updates(x: Shots) -> None:
    now = datetime.now(timezone.utc)
    current = x.server.get("/api/status")["version"]
    major, minor = (int(n) for n in current.split(".")[:2])
    nxt = f"{major}.{minor + 1}.0"
    info = {
        "current": current, "enabled": True, "folder_url": "https://releases.workstation.example/",
        "checked_at": now.isoformat(), "error": None, "available": True, "update_now": None, "download": None,
        "latest": {"version": nxt, "title": f"WorkStation {nxt}", "published": now.isoformat(),
                   "installer": f"WorkStation-Setup-{nxt}.exe", "installer_url": None, "manifest": None, "full": False,
                   "notes": "- Faster start-up\n- Smaller fixes across Today and Asked of me"},
        "ready": {"version": nxt, "bytes": 18_400_000, "downloaded": 6_200_000, "changes": 214, "removed": 3},
        "result": None, "failure": None, "auto": True,
    }

    def status(route: Route) -> None:  # the page reads the update state from /api/status
        route.fulfill(json={**route.fetch().json(), "update": info})

    x.page.route("**/api/updates", lambda route: route.fulfill(json=info))
    x.page.route("**/api/status", status)
    x.go("/about#updates")
    section = x.page.locator("#updates")
    section.get_by_role("button", name="Update now").wait_for()
    section.scroll_into_view_if_needed()
    x.settle()
    x.snap(FEATURES, "about-updates", target=section)
    x.page.unroute("**/api/updates")
    x.page.unroute("**/api/status")


def email_draft(x: Shots) -> None:
    x.go("/asks")
    row = x.expand("Send the champion list and three training dates")
    row.locator('[title^="Reply by email"]').first.click()
    x.page.get_by_role("button", name="Write it", exact=True).click()
    x.page.locator("textarea[aria-label=Email]").wait_for()
    x.settle()
    x.snap(FEATURES, "email-draft")


def teams_reply(x: Shots) -> None:
    x.go("/asks")
    row = x.expand("Send an estimate for the shift-hours fix")
    row.locator('[title^="Reply in the Teams chat"]').first.click()
    x.page.locator("#teams-reply-body").wait_for()
    x.settle()
    x.snap(FEATURES, "teams-reply")


def schedule_remind(x: Shots) -> None:
    """Remind me on Dana's coffee chat: the date it suggests from her own words."""
    x.go("/")
    row = x.page.locator("[data-row]").filter(has_text="suggested coffee in Sydney").first
    row.get_by_text("suggested coffee in Sydney").first.click()  # opens the row
    row.get_by_role("button", name="⏰ Schedule…").click()
    dialog = x.page.locator("[role=dialog][aria-labelledby=schedule-h]")
    dialog.get_by_text("Suggested").first.wait_for()
    x.settle()
    x.snap(FEATURES, "schedule-remind", dialog)


def schedule_block(x: Shots) -> None:
    """Block time for Mei's ask: free slots, with Mei's free/busy (internal, so it can be read)."""
    x.go("/asks")
    row = x.expand("Draft the wave 2 comms plan with Mei by Friday")
    row.get_by_role("button", name="⏰ Schedule…").click()
    dialog = x.page.locator("[role=dialog][aria-labelledby=schedule-h]")
    dialog.get_by_text("Free/busy only").wait_for()
    x.settle()
    x.snap(FEATURES, "schedule-block")


FEATURE_SHOTS = [today, meeting_prep, asked_of_me, start_in_copilot, topic, files, conversations, viva_engage, search,
                 ask, copilot, profile, people, work_patterns, token_burn, name_crimes, about_updates, email_draft,
                 teams_reply, schedule_remind, schedule_block]


# ------------------------------------------------------------------ the first-run setup wizard
SUB = {"id": "3f2a9c1e-7b4d-4e8a-9c21-5d6e7f8a9b0c", "name": "Strant Heavy - Pay-As-You-Go", "tenant": "strantheavy.example"}
TARGET = {"subscription": SUB["id"], "resource_group": "WorkStation", "location": "australiaeast"}
CONNECTIONS = [
    ("a365outlookmailmcp", "Outlook mail"), ("a365outlookcalendarmcp", "Outlook calendar"), ("a365teamsmcp", "Teams"),
    ("a365memcp", "Your profile"), ("a365copilotchatmcp", "Microsoft 365 Copilot"), ("workiqonedrive", "OneDrive"),
    ("workiqsharepoint", "SharePoint"), ("a365wordmcp", "Word"), ("planner", "Planner"), ("todo", "To Do"),
    ("yammer", "Viva Engage"), ("onenote", "OneNote"), ("office365users", "Office 365 Users (directory)"),
]


class Wizard:
    """Answers the wizard's Azure-backed calls; everything else goes to the demo server."""

    def __init__(self, base: str):
        self.base = base
        self.setup = {"needed": True, "model_enabled": False, "target": None,
                      "azure": {"signin": "none", "account": None, "error": None, "deploy": "none", "deploy_error": None}}

    def handle(self, route: Route) -> None:
        req = route.request
        path = req.url.split("://", 1)[1].split("/", 1)[1].split("#")[0]
        path, _, query = ("/" + path).partition("?")
        get = req.method == "GET"
        if path == "/api/setup" and get:
            return route.fulfill(json=self.setup)
        if path == "/api/setup/azure/subscriptions":
            return route.fulfill(json={"status": "done", "checked": 2, "total": 2, "skipped": [], "error": None,
                                       "subscriptions": [SUB]})
        if path == "/api/setup/connections":
            return route.fulfill(json={"connections": [
                {"name": n, "label": label, "status": "Connected", "connected": True, "portal": "https://portal.azure.example/"}
                for n, label in CONNECTIONS]})
        if path == "/api/setup/model/check":
            return route.fulfill(json={"offer": "PayAsYouGo_2014-09-01", "tier": "Free Tier", "provider": "Registered", "choice": "gpt-5-mini",
                                       "best": "gpt-6.1-sol", "quota_form": "https://aka.example/quota",
                                       "models": [{"name": "gpt-6.1-sol", "available": 0, "limit": 0},
                                                  {"name": "gpt-5-mini", "available": 50, "limit": 50}]})
        if path == "/api/setup/model" and get:
            return route.fulfill(json={
                "job": {"status": "done", "step": None, "error": None,
                        "result": {"model": "gpt-5-mini", "best": "gpt-6.1-sol", "tier": "Free Tier"}},
                "managed": {**TARGET, "account": "ws-foundry-strantheavy", "model": "gpt-5-mini", "tier": "Free Tier"},
                "keeper": None, "best": "gpt-6.1-sol", "quota_form": "https://aka.example/quota"})
        if path == "/api/setup/edge-profiles":
            return route.fulfill(json={"selected": ["Profile 1"], "profiles": [
                {"dir": "Profile 1", "name": "Strant Heavy", "user": ME},
                {"dir": "Default", "name": "Personal", "user": None}]})
        if path == "/api/settings/app" and not get:
            return route.fulfill(json={})
        if path == "/api/settings/org" and "probe" in query:
            return route.continue_(url=self.base + "/api/settings/org")
        return route.continue_()


def setup_wizard(page: Page, server: Server) -> None:
    x = Shots(page, server)
    w = Wizard(server.base)
    page.route("**/api/**", w.handle)

    def at(step: str, ready: str, value: str | None = None) -> None:
        page.get_by_text(step, exact=True).first.wait_for()
        page.get_by_text(ready).first.wait_for()
        if value:  # text that sits in a form field rather than on the page
            page.wait_for_function("v => [...document.querySelectorAll('input, select')].some(e => "
                                   "(e.value || '').includes(v) || (e.selectedOptions?.[0]?.text || '').includes(v))", arg=value)
        x.settle(900)

    x.go("/setup")
    page.get_by_role("button", name="Continue", exact=True).click()  # Start: set up, not restore
    at("Sign in to Azure", "Step 2 of")
    x.snap(SETUP, "1-sign-in", full_page=True)

    w.setup["azure"].update(signin="done", account={"username": ME, "name": "Alex Morgan"})
    x.go("/setup")
    at("Create your proxy", "Resource group (new)", "Strant Heavy - Pay-As-You-Go")
    x.snap(SETUP, "2-proxy", full_page=True)

    w.setup["azure"]["deploy"] = "done"
    w.setup["target"] = TARGET
    x.go("/setup")
    at("Connect your Microsoft 365 data", "Viva Engage")
    x.snap(SETUP, "3-connections", full_page=True)

    w.setup["needed"] = False
    x.go("/setup")
    at("AI model", "WorkStation created")
    x.snap(SETUP, "4-model", full_page=True)

    page.get_by_role("button", name="Continue", exact=True).click()
    at("Your work browser", "Strant Heavy")
    x.snap(SETUP, "5-browser", full_page=True)

    page.get_by_role("button", name="Save and continue").click()
    at("GitHub Copilot credits (optional)", "Connected")
    x.snap(SETUP, "6-github", full_page=True)

    page.get_by_role("button", name="Continue", exact=True).click()
    at("Your organisation", "Your organisation", "Strant Heavy Industries")
    x.snap(SETUP, "7-organisation", full_page=True)

    page.get_by_role("button", name="Save and continue").click()
    at("Make it yours", "Text size")
    x.snap(SETUP, "8-make-it-yours", full_page=True)

    page.get_by_role("button", name="Save and continue").click()
    page.get_by_role("button", name="Not now").click()  # Backup
    at("All set", "How far back should it go?")
    x.snap(SETUP, "9-done", full_page=True)


# ------------------------------------------------------------------


def main() -> None:
    names = {f.__name__.replace("_", "-"): f for f in FEATURE_SHOTS}
    p = argparse.ArgumentParser(description="Screenshots from the demo world.")
    p.add_argument("only", nargs="*", help=f"just these: {', '.join(names)}, setup")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--scale", type=float, default=1.5, help="device scale factor (default 1.5)")
    p.add_argument("--headed", action="store_true", help="show the browser")
    args = p.parse_args()
    unknown = set(args.only) - set(names) - {"setup"}
    if unknown:
        p.error(f"unknown: {', '.join(sorted(unknown))}")

    tz = morning_tz()
    print(f"starting the demo server ({tz})…")
    server = Server(args.port, tz)
    failed = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge", headless=not args.headed)

            def context():
                ctx = browser.new_context(viewport=VIEWPORT, device_scale_factor=args.scale, color_scheme="dark",
                                          reduced_motion="reduce", timezone_id=tz, locale="en-AU")
                ctx.add_init_script(INIT)
                return ctx

            for name, shot in names.items():
                if args.only and name not in args.only:
                    continue
                ctx = context()
                try:
                    shot(Shots(ctx.new_page(), server))
                except Exception as e:  # noqa: BLE001 - one broken page shouldn't stop the rest
                    failed.append(name)
                    print(f"  {name} FAILED: {e}")
                finally:
                    ctx.close()
            if not args.only or "setup" in args.only:
                ctx = context()
                try:
                    setup_wizard(ctx.new_page(), server)
                except Exception as e:  # noqa: BLE001
                    failed.append("setup")
                    print(f"  setup FAILED: {e}")
                finally:
                    ctx.close()
            browser.close()
    finally:
        server.stop()
    if failed:
        sys.exit(f"failed: {', '.join(failed)}")


if __name__ == "__main__":
    main()
