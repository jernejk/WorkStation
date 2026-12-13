"""Run WorkStation on the demo world: the real API and frontend, fictional data, nothing leaving this machine.

    .venv\\Scripts\\python.exe scripts\\demo\\serve.py              # http://127.0.0.1:8765
    .venv\\Scripts\\python.exe scripts\\demo\\serve.py --testing    # also add the Eastfield handover examples
    .venv\\Scripts\\python.exe scripts\\demo\\serve.py --tz Etc/GMT-10 --port 8766

It seeds a fresh SQLite database (scripts/demo/world.py) in a new temp folder, runs from that folder (so no .env is
read) and deletes it on exit. Stand-ins replace everything that would reach out: Microsoft 365 (the Logic App
connector), Azure sign-in and costs, the AI model (canned answers from world.py), GitHub, update checks and
organisation icons. On top of that, any connection to anything but this machine is refused, so a missed code path
fails rather than leaks. Collections never run (the worker isn't started; Run now only queues one).

--tz sets the time zone the app (and the seed) uses; shoot.py picks one where it's about 8:30 in the morning so
today's meetings are still ahead. The frontend must be built (npm --prefix frontend run build).
"""
from __future__ import annotations

import argparse
import os
import shutil
import socket
import sys
import tempfile
import threading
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


def _stand_ins() -> None:
    """Swap every outward-facing function for a local stand-in. Must run before api.main is imported."""
    import world

    import saw.analyse
    import saw.ask
    import saw.azure_usage
    import saw.copilot_usage
    import saw.crimes
    import saw.mcp
    import saw.setup_azure as az

    saw.mcp.McpClient = world.FakeMcp
    saw.analyse.complete_json = world.fake_complete_json
    saw.ask.call_model = world.fake_call_model

    def no_azure(*args, **kwargs):
        raise az.SetupError("Demo mode: Azure isn't contacted.")

    az.signed_in = lambda: True
    az.public_state = lambda: {"signin": "done", "account": world.ME_EMAIL, "error": None, "deploy": "done", "deploy_error": None}
    az.start_signin = az.start_deploy = az.arm = az.token = no_azure
    saw.azure_usage.refresh = lambda *args, **kwargs: {}
    saw.copilot_usage.refresh = lambda *args, **kwargs: {}
    saw.crimes._fetch_site = lambda: saw.crimes.bundled_entries()


def _refuse_real_data() -> None:
    from saw.db import engine

    url = str(engine.url)
    real = os.path.join(os.environ.get("LOCALAPPDATA", "~"), "WorkStation").lower()
    if not url.startswith("sqlite") or "15440" in url or real in url.lower().replace("/", os.sep):
        sys.exit(f"Refusing to run against {engine.url.drivername}: the demo only uses a temp SQLite file.")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--testing", action="store_true", help="add the Eastfield handover requests and email attachments")
    p.add_argument("--tz", help="IANA time zone for the app and the seed, e.g. Etc/GMT-10 (default: this device's)")
    p.add_argument("--keep", action="store_true", help="keep the temp folder (and its demo.db) on exit")
    p.add_argument("--stop-on-eof", action="store_true", help="stop cleanly when stdin closes (how shoot.py stops it)")
    args = p.parse_args()
    if args.port == 15440:
        sys.exit("Port 15440 is WorkStation's own database.")

    folder = Path(tempfile.mkdtemp(prefix="ws-demo-"))
    _environment(folder, args.tz)
    os.chdir(folder)
    sys.path[:0] = [str(ROOT), str(HERE)]
    _local_only()
    try:
        _stand_ins()
        _refuse_real_data()

        import world
        from saw import appconfig
        from saw.db import SessionLocal

        counts = world.seed(testing=args.testing)
        with SessionLocal() as s:
            appconfig.save(s, proxy_url=PROXY_URL, github_token="demo-token-not-real", email_drafts=True, teams_post=True,
                           schedule_calendar_blocks=True)  # Block time books (in world.FakeMcp, nothing leaves the PC)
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
        server.run()
    finally:
        os.chdir(HERE)
        if not args.keep:
            from saw.db import engine

            engine.dispose()
            shutil.rmtree(folder, ignore_errors=True)


if __name__ == "__main__":
    main()
