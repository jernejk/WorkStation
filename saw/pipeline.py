"""One collection run: identity -> mail -> Teams -> Viva Engage -> calendar -> scheduled blocks -> recaps -> projects ->
name crimes -> analysis."""

import logging
import time
from datetime import datetime, timezone

from . import llm_usage
from .analyse import analyse_threads
from .assign import active_projects, assign_events, assign_items, reassign_all, rebuild_threads
from .collect.base import Ctx, load_identity
from .collect.browsing import collect_browsing
from .collect.calendar import collect_calendar
from .collect.engage import collect_engage
from .collect.files import collect_client_folders, collect_files, collect_shared_files
from .collect.mail import collect_mail
from .collect.notes import collect_notes
from .collect.people import collect_people
from .collect.recaps import collect_recaps
from .collect.teams import collect_teams
from .collect.tasks import collect_tasks
from .config import settings
from .copilot_usage import refresh as refresh_copilot_usage
from .azure_usage import refresh as refresh_azure_usage
from .crimes import scan_crimes
from .db import SessionLocal
from .filetags import collect_file_tags
from .followup_check import run as run_followup_check
from .followup_rules import run as run_followup_rules
from .mcp import m365_client
from .models import KINDS, Client, File, Item, Project, Run, Thread, TopicItem
from .state import get_state, set_state
from .rules import load_exclusions_for, load_seed_clients, load_seed_projects
from .schedule import collect_blocks
from .knowledge import reflect
from .topics import suggest_topics
from .updates import refresh as refresh_updates
from .model_keeper import refresh as refresh_ai_model

log = logging.getLogger(__name__)

STEPS = [
    ("mail", collect_mail),
    ("teams", collect_teams),
    ("Viva Engage", collect_engage),
    ("calendar", collect_calendar),
    ("scheduled blocks", collect_blocks),  # Schedule (#11): blocks moved or deleted in Outlook
    ("recaps", collect_recaps),
    ("files", collect_files),
    ("client folders", collect_client_folders),
    ("shared files", collect_shared_files),
    ("file topics", collect_file_tags),
    ("tasks", collect_tasks),
    ("browser history", collect_browsing),
    ("OneNote", collect_notes),
    ("people", collect_people),
]


# What config/projects.example.yaml used to seed into every desktop install (#129): name -> domains, keywords.
EXAMPLE_CLIENTS = {"Contoso": (["contoso.com"], ["contoso"]), "Fabrikam": (["fabrikam.com"], [])}
EXAMPLE_TOPICS = {"Contoso Copilot rollout": ("Contoso", []), "Fabrikam governance": ("Fabrikam", ["governance framework"])}
EXAMPLE_KEY = "seed.examples_removed"


def remove_example_seed(s) -> list[str]:
    """Once: remove the example clients and topics, if they're exactly as seeded and nothing has been put on them by
    hand (a renamed or edited one, a conversation or file assigned to one by hand, or notes on it, is kept)."""
    if get_state(s, EXAMPLE_KEY):
        return []
    removed: list[str] = []
    by_name = {c.name: c for c in s.query(Client).filter(Client.name.in_(list(EXAMPLE_CLIENTS)))}
    untouched_clients = {
        n: c for n, c in by_name.items()
        if (list(c.domains or []), list(c.keywords or [])) == (EXAMPLE_CLIENTS[n][0], EXAMPLE_CLIENTS[n][1])
        and not s.query(Thread.key).filter(Thread.client_id == c.id, Thread.client_locked.is_(True)).first()
        and not s.query(TopicItem.id).filter(TopicItem.client_id == c.id).first()
    }
    for p in s.query(Project).filter(Project.name.in_(list(EXAMPLE_TOPICS)), Project.suggested.is_(False)):
        client_name, keywords = EXAMPLE_TOPICS[p.name]
        c = by_name.get(client_name)
        if (c is None or p.client_id != c.id or list(p.keywords or []) != keywords or list(p.domains or []) or p.description
                or s.query(Thread.key).filter(Thread.project_id == p.id, Thread.project_locked.is_(True)).first()
                or s.query(File.id).filter(File.project_id == p.id, File.topic_locked.is_(True)).first()
                or s.query(TopicItem.id).filter(TopicItem.project_id == p.id).first()):
            untouched_clients.pop(client_name, None)  # keep the client of a topic that's been used
            continue
        s.delete(p)
        removed.append(p.name)
    for n, c in untouched_clients.items():
        if s.query(Project.id).filter(Project.client_id == c.id).first() is None:
            s.delete(c)
            removed.append(n)
    set_state(s, EXAMPLE_KEY, {"removed": removed, "at": datetime.now(timezone.utc).isoformat()})
    if removed:
        s.flush()
        reassign_all(s)
        log.info("removed the example clients and topics: %s", ", ".join(removed))
    return removed


def seed_projects_if_empty() -> None:
    """First run only: clients and topics from config/projects.yaml (not its example). Also, once, removes the
    example ones earlier versions seeded."""
    with SessionLocal() as s:
        remove_example_seed(s)
        s.commit()
        if s.query(Project).count() or s.query(Client).count():
            return
        clients = {}
        for c in load_seed_clients():
            row = Client(name=c["name"], domains=c.get("domains", []), keywords=c.get("keywords", []), active=True)
            s.add(row)
            s.flush()
            clients[c["name"].lower()] = row.id
        for p in load_seed_projects():
            s.add(Project(name=p["name"], domains=p.get("domains", []), keywords=p.get("keywords", []), active=True,
                          kind=p.get("kind") if p.get("kind") in KINDS else "engagement",
                          client_id=clients.get(str(p.get("client") or "").lower())))
        s.commit()


def run_once(run_id: int) -> None:
    s = SessionLocal()
    run = s.get(Run, run_id)
    run.status = "running"
    run.started_at = datetime.now(timezone.utc)
    s.commit()
    client = None
    errors: list[str] = []
    stats: dict = {}
    t0 = time.monotonic()
    try:
        client = m365_client()
        me = load_identity(s, client)
        s.commit()
        ctx = Ctx(s=s, client=client, me=me, excl=load_exclusions_for(s))
        for name, fn in STEPS:
            if getattr(client, "direct", False) and name not in (
                "mail", "calendar", "scheduled blocks", "shared files", "browser history"
            ):
                continue
            t = time.monotonic()
            try:
                fn(ctx)
                s.commit()
            except Exception as e:
                s.rollback()
                log.exception("step %s failed", name)
                errors.append(f"{name}: {str(e)[:300]}")
            stats[f"{name}_seconds"] = round(time.monotonic() - t, 1)

        projects = active_projects(s)
        touched_items = s.query(Item).filter(Item.thread_key.in_(ctx.touched)).all() if ctx.touched else []
        assign_items(s, touched_items, projects)
        assign_events(s, projects)
        s.flush()
        rebuild_threads(s, ctx.touched)
        s.commit()

        # Name crimes are a side show: never let them break a run.
        t = time.monotonic()
        try:
            stats["crimes_found"] = scan_crimes(s)["crimes_found"]
            s.commit()
        except Exception:
            s.rollback()
            log.exception("name crimes scan failed")
        stats["crimes_seconds"] = round(time.monotonic() - t, 1)

        t = time.monotonic()
        try:
            stats.update(analyse_threads(s, me))
            s.commit()
        except Exception as e:
            s.rollback()
            log.exception("analysis failed")
            errors.append(f"analysis: {str(e)[:300]}")
        stats["analysis_seconds"] = round(time.monotonic() - t, 1)

        # Daily (and one slice of history per run until caught up); never allowed to break a run.
        # Follow-up rules run on what changed each time, and over everything once a day.
        for name, fn in (("follow-up rules", run_followup_rules), ("follow-up check", run_followup_check),
                         ("topic suggestions", suggest_topics), ("knowledge reflection", reflect),
                         ("copilot usage", refresh_copilot_usage), ("azure usage", refresh_azure_usage),
                         ("update check", refresh_updates), ("ai model check", refresh_ai_model)):
            try:
                stats.update(fn(s))
                s.commit()
            except Exception:
                s.rollback()
                log.exception("%s failed", name)

        stats.update(ctx.stats)
        stats["threads_touched"] = len(ctx.touched)
        stats["graph_calls" if getattr(client, "direct", False) else "proxy_calls"] = client.calls
        run.status = "partial" if errors else "ok"
    except Exception as e:
        s.rollback()
        log.exception("run failed")
        errors.append(str(e)[:500])
        run = s.get(Run, run_id)
        run.status = "error"
    finally:
        if client:
            client.close()
        stats["total_seconds"] = round(time.monotonic() - t0, 1)
        run = s.get(Run, run_id)
        run.stats = stats
        run.error = "\n".join(errors) or None
        run.finished_at = datetime.now(timezone.utc)
        s.commit()
        try:
            llm_usage.save(s)
            s.commit()
        except Exception:
            s.rollback()
            log.exception("saving AI usage failed")
        s.close()
