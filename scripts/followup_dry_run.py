"""What the follow-up rules WOULD do to a WorkStation's current lists, without changing anything.

Reads GET /api/asks (read-only) from a running WorkStation, or a saved copy of it, and prints, for each item in Asked of
me / I said I'd / Waiting on others: tidied, overdue, did it happen, merged with, or left alone.

    .venv\\Scripts\\python.exe scripts\\followup_dry_run.py [--url http://127.0.0.1:8015] [--file asks.json] [--days 30]

It can't see the calendar, so a meeting promise whose day has passed shows as "did it happen?" unless a meeting with
that person turns up; the real run checks the calendar first and proposes "done" if it finds one.
"""
import argparse
import json
import sys
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from saw.followup_rules import _tz, classify, duplicates  # noqa: E402

LISTS = (("asks", "Asked of me"), ("mine", "I said I'd"), ("theirs", "Waiting on others"))


def load(args) -> dict:
    if args.file:
        return json.loads(Path(args.file).read_text(encoding="utf-8"))
    with urllib.request.urlopen(f"{args.url.rstrip('/')}/api/asks?days={args.days}", timeout=60) as r:
        return json.load(r)


def when(ts) -> datetime:
    d = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8015")
    ap.add_argument("--file")
    ap.add_argument("--days", type=int, default=30)
    args = ap.parse_args()
    data, now, tz = load(args), datetime.now(timezone.utc), _tz()
    counts: Counter = Counter()
    for lst, name in LISTS:
        items = data.get(lst) or []
        rows = [{"id": i, "list": lst, "text": a.get("text") or "", "first_seen": when(a.get("ts") or now),
                 "client_id": a.get("client"), "project_id": a.get("project"),
                 "people": {(a.get("from") or a.get("who") or "").lower()} - {""}, "item": a}
                for i, a in enumerate(items)]
        merged = {d["id"]: (k, sc) for d, k, sc in duplicates(rows)}
        print(f"\n== {name} ({len(items)}) ==")
        for r in rows:
            a = r["item"]
            v = classify(lst, r["text"], a.get("due"), a.get("from") or a.get("who"), r["first_seen"], now, tz)
            verdict = {"moment": "TIDIED", "meeting": "DID IT HAPPEN?", "overdue": "OVERDUE"}.get((v or {}).get("rule"), "-")
            if r["id"] in merged and verdict != "TIDIED":
                k, sc = merged[r["id"]]
                verdict = f"MERGED into #{k['id']} ({sc:.2f})"
            counts[verdict.split(" (")[0].split(" #")[0]] += 1
            extra = f"  [{v['reason']}" + (f"; with {', '.join(v['names'])}" if v.get("names") else "") + "]" if v else ""
            print(f"#{r['id']:<3} {verdict:<22} {r['text'][:110]}  (due {a.get('due') or '-'}, {r['first_seen']:%d %b}){extra}")
    print("\nTotals:", ", ".join(f"{k}: {n}" for k, n in counts.most_common()))


if __name__ == "__main__":
    main()
