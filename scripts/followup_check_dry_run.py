"""What the follow-up check WOULD propose for the current lists, without changing anything.

Reads WorkStation's database (SAW_DATABASE_URL, as the app does) in its own session, gathers the evidence for each
open item, asks the AI model (unless --no-model), and prints each item's verdict, reason and evidence. Nothing is
written: the session is rolled back at the end.

    .venv\\Scripts\\python.exe scripts\\followup_check_dry_run.py [--no-model] [--all] [--limit 40] [--id 12 --id 15]
        [--level cautious|balanced|keen] [--compare] [--stock-prompt] [--json out.json]

--all ignores what was checked before (as if every item had new evidence). --no-model shows the evidence only.
--stock-prompt uses the previous wording with the same evidence and level settings.
--level checks as that setting would (Settings → Spotting finished items), not the one saved. --compare asks the model
once with the strict wording (Cautious and Balanced) and once with Keen's, and prints how many items each level would
put to you and how many Done all would take: for choosing the default (#188). It implies --all.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from saw import appconfig, llmconfig  # noqa: E402
from saw.db import SessionLocal  # noqa: E402
from saw.followup import SHOWN, Followup  # noqa: E402
from saw.followup_check import LEVELS, RANK, check  # noqa: E402


def counts(results: list[dict], lv: str) -> dict:
    """What this level would put to the person, from a run with its wording."""
    accept, sure = LEVELS[lv]["propose"], LEVELS[lv]["confirm_all"]
    shown = [r for r in results if r.get("propose") and r.get("confidence") in accept]
    return {"proposed": len(shown), "looks_done": sum(r["verdict"] in ("done", "not_needed") for r in shown),
            "on_hold": sum(r["verdict"] == "on_hold" for r in shown),
            "same_as": sum(r["verdict"] == "duplicate_of" for r in shown),
            "done_all": sum(r["verdict"] == "done" and r.get("confidence") in sure for r in shown)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-model", action="store_true", help="gather the evidence only")
    ap.add_argument("--all", action="store_true", help="check every item, not just ones with new evidence")
    ap.add_argument("--limit", type=int, default=40)
    ap.add_argument("--id", type=int, action="append", help="only this item (repeat for more)")
    ap.add_argument("--level", choices=list(LEVELS), help="check as this setting would")
    ap.add_argument("--stock-prompt", action="store_true",
                    help="use the previous follow-up prompt for comparison")
    ap.add_argument("--compare", action="store_true", help="count proposals at each level")
    ap.add_argument("--json", help="also write the results here")
    args = ap.parse_args()
    options = {}
    if args.stock_prompt:
        path = Path(__file__).parent / "prompts" / "looks-done-stock.txt"
        options["template"] = path.read_text(encoding="utf-8").rstrip()
    complete = (lambda system, user: {"items": []}) if args.no_model else None
    with SessionLocal() as s:
        appconfig.load(s)  # the level and the AI model saved in the app, as WorkStation uses them
        llmconfig.load(s)
        try:
            q = s.query(Followup).filter(Followup.gone_at.is_(None), Followup.state.in_(SHOWN))
            if args.id:
                q = q.filter(Followup.id.in_(args.id))
            if args.compare:
                # The strict wording once, keeping every confidence, counts Cautious and Balanced; Keen's wording once.
                LEVELS["strict_all"] = {**LEVELS["balanced"], "propose": ("high", "medium", "low")}
                RANK["strict_all"] = RANK["balanced"]
                runs = {lv: check(s, q.all(), dry_run=True, force=True, limit=args.limit, complete=complete,
                                  lv=lv, **options)
                        for lv in ("strict_all", "keen")}
                table = {lv: counts(runs["keen" if lv == "keen" else "strict_all"]["results"], lv)
                         for lv in ("cautious", "balanced", "keen")}
                print(f"{'level':<10}{'proposed':>10}{'looks done':>12}{'on hold':>9}{'same as':>9}{'done all':>10}")
                for lv, c in table.items():
                    print(f"{lv:<10}{c['proposed']:>10}{c['looks_done']:>12}{c['on_hold']:>9}{c['same_as']:>9}"
                          f"{c['done_all']:>10}")
                print(f"\nchecked: strict wording {runs['strict_all']['stats']['checked']}, "
                      f"keen wording {runs['keen']['stats']['checked']}")
                if args.json:
                    Path(args.json).write_text(json.dumps({"table": table, "runs": runs}, indent=2, default=str),
                                               encoding="utf-8")
                return
            out = check(s, q.all(), dry_run=True, force=args.all, limit=args.limit, complete=complete,
                        lv=args.level, **options)
        finally:
            s.rollback()
    for r in out["results"]:
        print(f"\n#{r['id']} [{r['list']}] {r['text']}")
        print(f"  → {r['verdict']} ({r.get('confidence')})" + (f": {r['reason']}" if r.get("reason") else ""))
        if r.get("duplicate_of"):
            print(f"  same as #{r['duplicate_of']}: {r.get('duplicate_text')}")
        cited = {e["id"] for e in r.get("evidence") or []}
        for e in r["gathered"]:
            mark = "*" if e["id"] in cited else " "
            print(f"  {mark} {e['id']} {e['kind']:<11} {str(e.get('when'))[:16]} {e.get('who')}: {str(e.get('quote'))[:140]}")
    print(f"\n{out['stats']}")
    if args.json:
        Path(args.json).write_text(json.dumps(out, indent=2, default=str), encoding="utf-8")


if __name__ == "__main__":
    main()
