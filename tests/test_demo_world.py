"""The demo world (scripts/demo/world.py) still seeds cleanly as the models change.

It runs world.py in its own process on a throwaway SQLite file, so it never touches the database the other tests use.
"""

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

WORLD = Path(__file__).resolve().parent.parent / "scripts" / "demo" / "world.py"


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
    assert all(counts.values()), counts
