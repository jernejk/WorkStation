"""Check the default demo and the optional testing examples.

Each runs in a separate process on throwaway SQLite, away from the database the other tests use.
"""

import os
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from functools import partial
from pathlib import Path
from unittest.mock import patch

WORLD = Path(__file__).resolve().parent.parent / "scripts" / "demo" / "world.py"
# Sunday in UTC, Monday morning in Brisbane. Friday is the previous working day.
NOW = datetime(2026, 12, 13, 22, 30, tzinfo=timezone.utc)


def test_demo_world_seeds(tmp_path):
    db = tmp_path / "demo-world-test.db"
    env = {k: v for k, v in os.environ.items() if not k.startswith("SAW_")}
    run = subprocess.run([sys.executable, str(WORLD), str(db)], cwd=tmp_path, env=env, capture_output=True,
                         text=True, timeout=300)
    assert run.returncode == 0, run.stderr[-3000:]

    con = sqlite3.connect(db)
    try:
        clients = {r[0] for r in con.execute("select name from client")}
        topics = {r[0] for r in con.execute("select name from project")}
        counts = {t: con.execute(f"select count(*) from {t}").fetchone()[0]
                  for t in ("item", "thread", "event", "followup", "file", "name_crime", "copilot_session", "fact")}
    finally:
        con.close()
    assert {"Harbourside Health", "Kestrel Logistics", "Blue Ridge Energy"} <= clients
    assert {"Copilot pilot: wave 2", "Depot scheduling agent", "Intranet proposal", "Guest access review",
            "Agent 365"} <= topics
    assert "Eastfield handover" not in topics
    assert all(counts.values()), counts


def test_optional_handover_in_demo_api(tmp_path):
    run = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--testing", "--tz", "Australia/Brisbane"],
                         cwd=tmp_path, capture_output=True, text=True, timeout=300)
    assert run.returncode == 0, run.stderr[-3000:]


def _check_testing_demo(server):
    from fastapi.testclient import TestClient

    with patch("api.main._now", return_value=NOW), TestClient(server.config.app) as client:
        # Needs you shows six rows before Show all. The completed request comes first in the drawer.
        needs = client.get("/api/today").json()["needs_me"]
        roster = next(t for t in needs[:6] if "Eastfield weekend roster" in t["title"])
        assert roster["project"] == "Eastfield handover"
        done, review, send = roster["asks"]
        assert done["state"] == "done" and done["due"] == "2026-12-11"
        assert not review.get("state") and len(review["text"]) > 140
        assert not send.get("state")

        page = client.get("/api/asks", params={"project_id": roster["project_id"]}).json()
        assert page["hidden"]["asks"]["done"] == 1
        rows = page["asks"]
        assert [a["due"] for a in rows] == ["2026-12-11", "2026-12-14", "2026-12-15", None]
        assert [a["text"] for a in rows[1:3]] == [review["text"], send["text"]]
        assert "visitor numbers" in rows[0]["text"] and "buddy" in rows[-1]["text"]
        assert rows[1]["copilot"] == "chat"

        key = roster["key"]
        drawer = client.get(f"/api/threads/{key}/items").json()
        first, _, latest = drawer["items"]
        files = drawer["files"]
        assert len({f["id"] for f in files}) == 2
        assert {f["name"] for f in files} == {"Weekend roster.xlsx", "Handover notes.docx"}
        assert {f["web_url"] for f in files} == {first["web_url"]}
        assert all(f["shares"][0]["how"] == "attachment" for f in files)
        assert first["web_url"] != latest["web_url"]
        prompt = client.post("/api/copilot/prompt", json={"thread": key, "text": review["text"]}).json()
        assert {link["url"] for link in prompt["links"]} == {first["web_url"], latest["web_url"]}

        for mode, names in [("reply", ["aisha.khan"]), ("reply_all", ["aisha.khan", "marco.rossi", "pete.walsh"])]:
            draft = client.post("/api/drafts/write", json={"thread": key, "mode": mode, "ask": "I'll check."}).json()
            assert draft["reply_to"] == latest["id"]
            assert draft["to"] == [f"{name}@kestrel.example" for name in names]


if __name__ == "__main__":
    # Exercise serve.py's real flags, temporary database and stand-ins, replacing only the clock and HTTP listener.
    sys.path.insert(0, str(WORLD.parent))
    import serve
    import world

    with patch.object(world, "seed", partial(world.seed, now=NOW)), patch("uvicorn.Server.run", _check_testing_demo):
        serve.main()
