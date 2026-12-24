"""Run WorkStation on the demo world: the real API and frontend, fictional data, nothing leaving this machine.

    .venv\\Scripts\\python.exe scripts\\demo\\serve.py              # http://127.0.0.1:8765
    .venv\\Scripts\\python.exe scripts\\demo\\serve.py --testing    # also add the Eastfield handover examples
    .venv\\Scripts\\python.exe scripts\\demo\\serve.py --slow-ai    # Ask takes a few seconds, and can fail
    .venv\\Scripts\\python.exe scripts\\demo\\serve.py --claude-code not-installed    # or signed-out
    .venv\\Scripts\\python.exe scripts\\demo\\serve.py --tz Etc/GMT-10 --port 8766

It seeds a fresh SQLite database (scripts/demo/world.py) in a new temp folder, runs from that folder (so no .env is
read) and deletes it on exit. Stand-ins replace everything that would reach out: Microsoft 365 (the Logic App
connector), Azure sign-in and costs, the AI model (canned answers from world.py), GitHub, update checks and
organisation icons. On top of that, any connection to anything but this machine is refused, so a missed code path
fails rather than leaks. Normally Run now only queues a collection. --direct-outlook starts empty, asks for administrator approval
on the first Microsoft sign-in, accepts the next and processes Run now against fictional Outlook data.

--tz sets the time zone the app (and the seed) uses; shoot.py picks one where it's about 8:30 in the morning so
today's meetings are still ahead. The frontend must be built (npm --prefix frontend run build).

Backup and restore use stand-in OneDrive and Google Drive folders in the temp folder. To film a move to a new PC, run
the demo with --keep, back up, then start a second, empty one with --restore-from <the first one's temp folder>.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
LOOPBACK = {"127.0.0.1", "::1", "localhost"}
# Must look like a Logic App trigger URL to be accepted; it is never contacted (saw.mcp.McpClient is replaced).
PROXY_URL = "https://demo-00.australiaeast.logic.azure.com:443/workflows/00000000demo/triggers/manual/paths/invoke"


def _local_only() -> None:
    """Refuse DNS lookups and connections to anything but loopback."""
    real_getaddrinfo, real_connect, real_connect_ex = socket.getaddrinfo, socket.socket.connect, socket.socket.connect_ex

    def host_of(address) -> str:
        return str(address[0] if isinstance(address, tuple) else address).lower()

    def check(host: str) -> None:
        if host not in LOOPBACK and not host.startswith("127."):
            raise OSError(f"demo mode: no network access ({host})")

    def getaddrinfo(host, *args, **kwargs):
        if host is not None:
            check(host.decode() if isinstance(host, bytes) else str(host).lower())
        return real_getaddrinfo(host, *args, **kwargs)

    def connect(self, address):
        if self.family in (socket.AF_INET, socket.AF_INET6):
            check(host_of(address))
        return real_connect(self, address)

    def connect_ex(self, address):
        if self.family in (socket.AF_INET, socket.AF_INET6):
            check(host_of(address))
        return real_connect_ex(self, address)

    socket.getaddrinfo = getaddrinfo
    socket.socket.connect = connect
    socket.socket.connect_ex = connect_ex


def _environment(folder: Path, tz: str | None) -> None:
    for k in [k for k in os.environ if k.upper().startswith("SAW_")]:
        del os.environ[k]
    browser = folder / "edge"
    browser.mkdir()
    os.environ.update({
        "SAW_DATABASE_URL": "sqlite:///" + (folder / "demo.db").as_posix(),
        "SAW_HOME": str(folder),
        "SAW_UPDATES_REPO": "",
        "SAW_ORG_ICONS": "false",
        "SAW_BROWSER_DIR": str(browser),
        "SAW_LLM_BASE_URL": "https://demo-foundry.openai.azure.example/openai/v1",
        "SAW_LLM_API_KEY": "demo-not-a-key",
        "SAW_LLM_MODEL": "gpt-5-mini",
        "SAW_EMAIL_DRAFTS": "true",
        "SAW_TEAMS_POST": "true",
    })
    if tz:
        os.environ["SAW_TIMEZONE"] = tz


def _slow_ai() -> str:
    """Start a stand-in for Azure on this machine, so Ask goes through WorkStation's own AI client. Each answer takes
    1.5 seconds. The first question with "busy" in it is turned away once, and so is the first with "refuse"."""
    import world

    turn_away = {"busy": 429, "refuse": 400}

    class Azure(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            items = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["input"]
            time.sleep(1.5)
            question = str(next(i["content"] for i in reversed(items) if i.get("role") == "user")).lower()
            status = next((turn_away.pop(word) for word in list(turn_away) if word in question), 200)
            reply = world.fake_call_model(items) if status == 200 else {"error": {"message": "The demo turned this away."}}
            self.send_response(status)
            if status == 429:
                self.send_header("Retry-After", "2")
            self.end_headers()
            self.wfile.write(json.dumps(reply).encode())

        def log_message(self, *args) -> None:
            pass

    azure = ThreadingHTTPServer(("127.0.0.1", 0), Azure)
    threading.Thread(target=azure.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{azure.server_port}/openai/v1"


def _claude_code(state: str) -> None:
    """A stand-in for the person's Claude Code; nothing is started. From not-installed, the second look (Check again)
    finds it, signed out. Sign in finishes after 2 seconds."""
    import world

    import saw.claude_code

    demo = {"state": state, "looks": 0, "done": 0.0}

    def status() -> dict:
        demo["looks"] += 1
        if demo["state"] == "not-installed" and demo["looks"] > 1:
            demo["state"] = "signed-out"
        if demo["done"] and time.monotonic() >= demo["done"]:
            demo.update(state="signed-in", done=0.0)
        signed_in = demo["state"] == "signed-in"
        out = {"installed": demo["state"] != "not-installed", "loggedIn": signed_in,
               "signInHere": True, "signingIn": bool(demo["done"])}
        if signed_in:
            out.update(authMethod="claude.ai", subscriptionType="pro", email=world.ME_EMAIL)
        return out

    saw.claude_code.status = status
    saw.claude_code.sign_in = lambda: demo.update(done=time.monotonic() + 2)
    saw.claude_code.cancel_sign_in = lambda: demo.update(done=0.0)
    saw.claude_code.complete = lambda *a, **kw: {"output_text": '{"ok":true}'}


def _stand_ins(slow_ai: bool = False) -> None:
    """Swap every outward-facing function for a local stand-in. Must run before api.main is imported."""
    import world

    import saw.analyse
    import saw.ask
    import saw.azure_usage
    import saw.copilot_usage
    import saw.chatgpt_auth
    import saw.chatgpt_model
    import saw.claude_api
    import saw.crimes
    import saw.github_model
    import saw.llmconfig
    import saw.graph  # load the real base class before replacing the proxy client
    import saw.mcp
    import saw.setup_azure as az

    saw.mcp.McpClient = world.FakeMcp
    # Never start an external runtime in the demo, even with an accidentally pasted real token.
    saw.github_model.models = lambda sub: [{"id": "gpt-5-mini", "name": "GPT-5 mini"},
                                          {"id": "gpt-6.1-sol", "name": "GPT-6.1 Sol"}]
    saw.github_model.complete = lambda *a, **kw: {"output_text": '{"ok":true}'}
    saw.claude_api.models = lambda sub: [{"id": "claude-opus-5-5", "name": "Claude Opus 5.5"},
                                         {"id": "claude-sonnet-5-5", "name": "Claude Sonnet 5.5"},
                                         {"id": "claude-haiku-5-5", "name": "Claude Haiku 5.5"}]
    saw.claude_api.complete = lambda *a, **kw: {"output_text": '{"ok":true}'}
    demo_account = {"connected": False, "pending": False, "registered": False, "error": ""}
    saw.chatgpt_auth.status = lambda: dict(demo_account)
    saw.chatgpt_auth.start = lambda new=False: demo_account.update(connected=True, email=world.ME_EMAIL) or dict(demo_account)
    def demo_disconnect():
        from saw.db import SessionLocal

        with SessionLocal() as s:
            sub = saw.llmconfig.subscription(s)
            if sub and sub.provider == "chatgpt":
                saw.llmconfig.choose(s, saw.llmconfig.Subscription("chatgpt", "", ""))
                s.commit()
        demo_account.update(connected=False, email=None)
        return dict(demo_account)

    saw.chatgpt_auth.disconnect = demo_disconnect
    saw.chatgpt_auth.candidate = lambda s, model: saw.llmconfig.Subscription("chatgpt", model, "demo")
    saw.chatgpt_model.models = lambda sub: [{"id": "gpt-6.1-sol", "name": "GPT-6.1 Sol"}]
    saw.chatgpt_model.complete = lambda *a, **kw: {"output_text": '{"ok":true}'}
    saw.llmconfig.test = lambda *a, **kw: {"ok": True, "message": "Demo model answered.", "seconds": 0.1}
    saw.analyse.complete_json = world.fake_complete_json
    if not slow_ai:
        saw.ask.call_model = world.fake_call_model

    def no_azure(*args, **kwargs):
        raise az.SetupError("Demo mode: Azure isn't contacted.")

    az.signed_in = lambda: True
    az.public_state = lambda: {"signin": "done", "account": world.ME_EMAIL, "error": None, "deploy": "done", "deploy_error": None}
    az.start_signin = az.start_deploy = az.arm = az.token = no_azure
    saw.azure_usage.refresh = lambda *args, **kwargs: {}
    saw.copilot_usage.refresh = lambda *args, **kwargs: {}
    saw.crimes._fetch_site = lambda: saw.crimes.bundled_entries()


def _signed_out_azure() -> None:
    """After a restore every sign-in is gone. The wizard's Microsoft 365 pages can be clicked through again, without Azure."""
    import world

    from saw import setup_azure as az

    state = {"signin": "none", "account": None, "error": None, "deploy": "none", "deploy_error": None}
    subscription = {"id": "3f2a9c1e-7b4d-4e8a-9c21-5d6e7f8a9b0c", "name": "Strant Heavy - Pay-As-You-Go",
                    "tenant": "strantheavy.example"}

    def signin() -> dict:
        state.update(signin="done", account={"username": world.ME_EMAIL})
        return dict(state)

    def deploy(*args) -> dict:
        state.update(deploy="done")
        return dict(state)

    az.public_state = lambda: dict(state)
    az.signed_in = lambda: state["signin"] == "done"
    az.start_signin = signin
    az.start_deploy = deploy
    az.subscriptions_status = lambda: {"status": "done", "checked": 1, "total": 1, "skipped": [], "error": None,
                                       "subscriptions": [subscription]}
    az.proxy_regions = lambda sub, near=None: {"regions": [{"name": "australiaeast", "label": "Australia East",
                                                            "group": "Asia Pacific"}], "suggested": "australiaeast"}
    az.connections = lambda sub, rg: [{"name": name, "label": label, "status": "Connected", "connected": True,
                                       "portal": "https://portal.azure.example/"} for name, label in az.LABELS.items()]
    az.callback_url = lambda sub, rg: PROXY_URL


def _backup_folders(folder: Path, fresh: bool) -> None:
    """Two demo sync clients and a spare disk, optionally shared by a second, empty demo installation."""
    from saw import backup, setup_azure

    setup_azure.clear_local_signin = _signed_out_azure
    if fresh:
        _signed_out_azure()
    choices = []
    for label in ("OneDrive - Strant Heavy Industries", "Google Drive", "Backup disk"):
        path = folder / label
        if not fresh:
            path.mkdir()
        if not path.is_dir() or path.is_symlink() or path.is_junction():
            sys.exit("Choose the ws-demo- folder printed by a demo started with --keep.")
        choices.append({"label": label, "path": str(path)})
    real_folder = backup._folder

    allowed = [item["path"] for item in choices]
    spare = choices.pop()  # not suggested: type it under "Another folder"

    def only_demo(path):
        if path not in allowed:
            raise backup.BackupError("The demo only uses its own folders: " + ", ".join(allowed))
        return real_folder(path)  # so a folder that's gone says so, as it really would

    backup.suggestions = lambda: choices[:]
    backup._folder = only_demo
    backup._machine = lambda: "Meridian" if fresh else "Kestrel"
    backup._sync_warning = lambda _: None
    print(f"backup folders: type this under Another folder: {spare['path']}", flush=True)


def _refuse_real_data() -> None:
    from saw.db import engine

    url = str(engine.url)
    real = os.path.join(os.environ.get("LOCALAPPDATA", "~"), "WorkStation").lower()
    if not url.startswith("sqlite") or "15440" in url or real in url.lower().replace("/", os.sep):
        sys.exit(f"Refusing to run against {engine.url.drivername}: the demo only uses a temp SQLite file.")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--direct-outlook", action="store_true", help="start in setup with a fictional Outlook account")
    p.add_argument("--testing", action="store_true", help="add the Eastfield handover requests and email attachments")
    p.add_argument("--slow-ai", action="store_true", help="make Ask take a few seconds, as it does with a real AI model")
    p.add_argument("--claude-code", default="signed-in", choices=["signed-in", "signed-out", "not-installed"],
                   help="what the stand-in for Claude Code starts as")
    p.add_argument("--tz", help="IANA time zone for the app and the seed, e.g. Etc/GMT-10 (default: this device's)")
    p.add_argument("--keep", action="store_true", help="keep the temp folder (and its demo.db) on exit")
    p.add_argument("--stop-on-eof", action="store_true", help="stop cleanly when stdin closes (how shoot.py stops it)")
    p.add_argument("--restore-from", type=Path, help="start empty with the sync folders of a previous --keep demo")
    args = p.parse_args()
    if args.restore_from:
        args.restore_from = args.restore_from.resolve()
        if not args.restore_from.name.startswith("ws-demo-") or not (args.restore_from / "demo.db").is_file():
            sys.exit("Give the ws-demo- folder printed by a demo started with --keep.")
    if args.port == 15440:
        sys.exit("Port 15440 is WorkStation's own database.")

    folder = Path(tempfile.mkdtemp(prefix="ws-demo-"))
    _environment(folder, args.tz)
    os.chdir(folder)
    sys.path[:0] = [str(ROOT), str(HERE)]
    _local_only()
    stop = threading.Event()
    collector = None
    try:
        if args.slow_ai:
            os.environ["SAW_LLM_BASE_URL"] = _slow_ai()
        _stand_ins(args.slow_ai)
        _claude_code(args.claude_code)
        _refuse_real_data()

        import world
        from saw import appconfig
        from saw.db import SessionLocal

        import outlook

        outlook.stand_ins(args.direct_outlook, PROXY_URL)
        _backup_folders(args.restore_from or folder, bool(args.restore_from))
        counts = {}
        if not args.restore_from:
            counts = {} if args.direct_outlook else world.seed(testing=args.testing)
            with SessionLocal() as s:
                if args.direct_outlook:
                    appconfig.save(s, email_drafts=False, teams_post=False)
                else:
                    appconfig.save(s, proxy_url=PROXY_URL, github_token="demo-token-not-real", email_drafts=True,
                                   teams_post=True, schedule_calendar_blocks=True)
                s.commit()
        print(f"demo world: {sum(counts.values())} rows in {folder}", flush=True)

        import uvicorn

        import api.main

        server = uvicorn.Server(uvicorn.Config(api.main.app, host="127.0.0.1", port=args.port, log_level="warning"))
        if args.stop_on_eof:
            def watch() -> None:
                sys.stdin.read()
                server.should_exit = True

            threading.Thread(target=watch, daemon=True).start()
        print(f"serving http://127.0.0.1:{args.port}", flush=True)
        if args.direct_outlook:
            collector = threading.Thread(target=outlook.collect_requests, args=(stop,), daemon=True)
            collector.start()
        server.run()
    finally:
        stop.set()
        if collector:
            collector.join(timeout=5)
        os.chdir(HERE)
        if not args.keep:
            from saw.db import engine

            engine.dispose()
            shutil.rmtree(folder, ignore_errors=True)


if __name__ == "__main__":
    main()
