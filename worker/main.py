"""Worker: runs a collection every N minutes, and promptly on request from the portal."""

import logging
import time
from datetime import datetime, timedelta, timezone

from saw import appconfig, backup, history, llmconfig, org, telemetry
from saw.config import settings
from saw.db import SessionLocal, init_db
from saw.models import Run
from saw.pipeline import run_once, seed_projects_if_empty

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("worker")

POLL_SECONDS = 15


def _utc(value: datetime) -> datetime:
    """SQLite returns naive UTC timestamps; Postgres preserves their zone."""
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def clear_orphaned_runs() -> int:
    """There's only one worker, so anything still 'running' when it starts was killed mid-run."""
    with SessionLocal() as s:
        n = 0
        for r in s.query(Run).filter(Run.status == "running").all():
            r.status = "error"
            r.error = "abandoned (worker restarted)"
            r.finished_at = datetime.now(timezone.utc)
            n += 1
        s.commit()
        return n


def _next_run_id() -> int | None:
    with SessionLocal() as s:
        # Clear runs orphaned by a restart.
        for r in s.query(Run).filter(Run.status == "running").all():
            if r.started_at and datetime.now(timezone.utc) - _utc(r.started_at) > timedelta(hours=1):
                r.status = "error"
                r.error = "abandoned (worker restarted)"
                r.finished_at = datetime.now(timezone.utc)
        requested = s.query(Run).filter(Run.status == "requested").order_by(Run.requested_at).first()
        if requested:
            s.commit()
            return requested.id
        last = s.query(Run).filter(Run.status != "requested").order_by(Run.requested_at.desc()).first()
        due = not last or (datetime.now(timezone.utc) - _utc(last.requested_at)) >= timedelta(minutes=settings.collect_interval_minutes)
        if due:
            r = Run(trigger="schedule", status="requested")
            s.add(r)
            s.commit()
            return r.id
        s.commit()
        return None


def _poll() -> int:
    # The API may have restored a different database since the last poll.
    with SessionLocal() as s:
        llmconfig.refresh(s)
        appconfig.refresh(s, every=0)
        org.refresh(s)
        telemetry.tick(s)
    backup.run(daily=True)
    if not settings.m365_connected:
        return POLL_SECONDS  # not set up yet: nothing to collect from
    run_id = _next_run_id()
    if run_id:
        log.info("run %s starting", run_id)
        run_once(run_id)
        log.info("run %s finished", run_id)
    elif history.pending():
        # Regular collection always comes first; history fills the gaps between runs.
        st = history.run_slice()
        if st:
            log.info("history: %s/%s, mail back to %s, %s chats to go",
                     st["status"], st["phase"], st["mail_floor"][:10], len(st.get("chats_todo") or []))
            if not st.get("consecutive_errors"):
                return 0
            if st["status"] == "running":
                return POLL_SECONDS + 60 * st["consecutive_errors"]
    return POLL_SECONDS


def main() -> None:
    init_db()
    seed_projects_if_empty()
    if n := clear_orphaned_runs():
        log.warning("marked %s orphaned run(s) as abandoned", n)
    log.info("worker started; interval %s min", settings.collect_interval_minutes)
    while True:
        delay = POLL_SECONDS
        if backup.wanted():
            time.sleep(0.5)  # someone's backup or restore goes first
            continue
        try:
            with backup.exclusive():
                delay = _poll()
        except backup.BackupError:
            pass  # a manual backup or restore has the lock
        except Exception:
            log.exception("worker loop error")
        if delay:
            time.sleep(delay)


if __name__ == "__main__":
    main()
