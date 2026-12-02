"""Things on your plate (Work patterns): added, cleared and still open, day by day (saw/plate.py)."""

import os
from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo

import pytest

os.environ.setdefault("SAW_DATABASE_URL", "sqlite:///./saw-plate-test.db")

from fastapi.testclient import TestClient  # noqa: E402

from api.main import app  # noqa: E402
from saw import plate  # noqa: E402
from saw.actions import undo  # noqa: E402
from saw.config import settings  # noqa: E402
from saw.db import Base, SessionLocal, engine  # noqa: E402
from saw.followup import SINCE_KEY, Followup, decide, sync_all  # noqa: E402
from saw.models import Thread  # noqa: E402
from saw.state import get_state, set_state  # noqa: E402

pytestmark = pytest.mark.skipif(not str(engine.url).startswith("sqlite"), reason="unit tests need a SQLite database")

TZ = ZoneInfo("Australia/Sydney")
NOW = datetime(2026, 10, 7, 21, 0, tzinfo=TZ)  # Wednesday; last week is Wed 30 Sep to Tue 6 Oct


def at(d: int, h: int, m: int = 0, month: int = 10) -> datetime:
    return datetime.combine(date(2026, month, d), time(h, m), TZ).astimezone(timezone.utc)


SINCE = at(1, 9)  # tracking started Thursday 1 October, 9am


@pytest.fixture()
def s(monkeypatch):
    monkeypatch.setattr(settings, "timezone", "Australia/Sydney")
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as session:
        recent = at(6, 12)
        session.add_all([
            Thread(key="t1", source="mail", title="Kestrel", status="waiting_on_me", last_ts=recent, analysed_at=recent,
                   participants=[]),
            Thread(key="bot", source="mail", title="Notifications", status="waiting_on_me", automated=True,
                   last_ts=recent, analysed_at=recent, participants=[]),
            Thread(key="closed", source="mail", title="Closed by me", status="done", status_locked=True,
                   status_locked_at=at(3, 10), last_ts=at(2, 9), analysed_at=at(2, 9), participants=[]),
        ])
        set_state(session, SINCE_KEY, SINCE.isoformat())
        session.commit()
        yield session
    Base.metadata.drop_all(engine)


def item(s, text, first_seen, thread="t1", lst="asks") -> Followup:
    f = Followup(list=lst, thread_key=thread, text=text, fingerprint=text.lower(), first_seen=first_seen,
                 last_seen=first_seen, state="open")
    s.add(f)
    s.flush()
    return f


def seed(s):
    item(s, "backfilled, still open", at(28, 10, month=9))
    b2 = item(s, "backfilled, done later", at(30, 12, month=9))
    decide(s, b2, "done", by="me", now=at(2, 11))
    n1 = item(s, "new, tidied", at(1, 14))
    decide(s, n1, "tidied", by="auto", now=at(3, 8), action="tidied")
    n2 = item(s, "done and undone the same day", at(2, 10))
    undo(s, decide(s, n2, "done", by="me", now=at(2, 15)), now=at(2, 15, 5))
    n3 = item(s, "done, undone the next day", at(4, 10))
    undo(s, decide(s, n3, "done", by="me", now=at(4, 12)), now=at(5, 9))
    item(s, "in a conversation I closed", at(2, 9), thread="closed")
    item(s, "from an automated conversation", at(2, 9), thread="bot")
    item(s, "Theo will send it", at(2, 10), lst="theirs")
    m1 = item(s, "said and done the same day", at(5, 10), lst="mine")
    decide(s, m1, "not_needed", by="me", now=at(5, 16))
    s.commit()


def by_day(out):
    return {d["day"]: d for d in out["days"]}


def test_added_cleared_and_open_per_day(s):
    seed(s)
    out = plate.plate(s, weeks=1, lists="me", now=NOW)
    d = by_day(out)
    assert out["period"] == {"from": "2026-09-30", "to": "2026-10-06", "weeks": 1}
    # Before tracking started: no numbers, not zeros.
    assert d["2026-09-30"]["added"] is None and d["2026-09-30"]["open"] is None
    # Backfilled rows are the starting open count, not added.
    assert (d["2026-10-01"]["added"], d["2026-10-01"]["open"]) == (1, 3)
    assert (d["2026-10-02"]["added"], d["2026-10-02"]["cleared_me"], d["2026-10-02"]["open"]) == (2, 1, 4)
    # Tidied by WorkStation, and a conversation I closed taking its item with it (by me).
    assert (d["2026-10-03"]["cleared_workstation"], d["2026-10-03"]["cleared_me"], d["2026-10-03"]["open"]) == (1, 1, 2)
    # An undone Done doesn't count, on either day.
    assert (d["2026-10-04"]["added"], d["2026-10-04"]["cleared_me"], d["2026-10-04"]["open"]) == (1, 0, 3)
    assert (d["2026-10-05"]["added"], d["2026-10-05"]["cleared_me"], d["2026-10-05"]["back"], d["2026-10-05"]["open"]) == (1, 1, 0, 3)
    assert d["2026-10-06"]["open"] == 3
    t = out["totals"]
    assert (t["added"], t["cleared"], t["cleared_me"], t["cleared_workstation"], t["back"]) == (5, 4, 3, 1, 0)
    assert (t["open_start"], t["open_end"], t["change"], t["open_now"]) == (2, 3, 1, 3)
    assert t["by_reason"]["done"] == 1 and t["by_reason"]["not_needed"] == 1
    assert t["by_reason"]["tidied"] == 1 and t["by_reason"]["closed"] == 1
    # Each day adds up.
    days = [x for x in out["days"] if x["open"] is not None]
    for a, b in zip(days, days[1:]):
        assert b["open"] == a["open"] + b["added"] + b["back"] - b["cleared_me"] - b["cleared_workstation"]


def test_period_before_tracking_says_so(s):
    seed(s)
    out = plate.plate(s, weeks=1, now=NOW)
    assert out["partial"] is True and out["tracking_from"] == "2026-10-01"
    assert out["previous"] is None  # nothing to compare with
    set_state(s, SINCE_KEY, at(1, 9, month=9).isoformat())
    out = plate.plate(s, weeks=1, now=NOW)
    assert out["partial"] is False and out["previous"] is not None


def test_switch_lists(s):
    seed(s)
    theirs = plate.plate(s, weeks=1, lists="theirs", now=NOW)
    assert theirs["totals"]["added"] == 1 and theirs["totals"]["open_now"] == 1
    assert by_day(theirs)["2026-10-02"]["added"] == 1
    everything = plate.plate(s, weeks=1, lists="all", now=NOW)
    assert everything["totals"]["added"] == 6 and everything["totals"]["open_now"] == 4
    assert plate.plate(s, weeks=1, lists="nonsense", now=NOW)["lists"] == "me"


def test_changed_back_to_open_counts_as_back(s):
    f = item(s, "done, then changed back by hand", at(2, 10))
    decide(s, f, "done", by="me", now=at(2, 12))
    decide(s, f, "open", by="me", now=at(4, 9), action="changed")
    s.commit()
    d = by_day(plate.plate(s, weeks=1, now=NOW))
    assert (d["2026-10-02"]["added"], d["2026-10-02"]["cleared_me"], d["2026-10-02"]["open"]) == (1, 1, 0)
    assert (d["2026-10-04"]["back"], d["2026-10-04"]["open"]) == (1, 1)


def test_confirmed_proposal_is_cleared_by_me(s):
    f = item(s, "looks done", at(2, 10))
    decide(s, f, "proposed", by="auto", now=at(3, 9), action="proposed")
    decide(s, f, "done", by="me", now=at(4, 9), action="confirmed")
    s.commit()
    d = by_day(plate.plate(s, weeks=1, now=NOW))
    assert d["2026-10-03"]["open"] == 1  # asked about, still on the list
    assert (d["2026-10-04"]["cleared_me"], d["2026-10-04"]["cleared_workstation"], d["2026-10-04"]["open"]) == (1, 0, 0)


def test_gone_quiet_and_no_longer_listed_are_workstation(s):
    s.add(Thread(key="old", source="mail", title="Quiet", status="waiting_on_me", last_ts=at(4, 10, month=9),
                 analysed_at=at(4, 10, month=9), participants=[]))
    item(s, "quiet since early September", at(4, 10, month=9), thread="old")  # off the list from 4 Oct
    g = item(s, "no longer listed", at(2, 10))
    g.gone_at = at(3, 10)
    s.commit()
    out = plate.plate(s, weeks=1, now=NOW)
    d = by_day(out)
    assert d["2026-10-01"]["open"] == 1
    assert d["2026-10-03"]["cleared_workstation"] == 1 and d["2026-10-04"]["cleared_workstation"] == 1
    assert out["totals"]["by_reason"]["not_listed"] == 1 and out["totals"]["by_reason"]["quiet"] == 1
    assert out["totals"]["open_now"] == 0


def test_no_tracking_yet(s):
    from saw.models import SyncState

    s.query(SyncState).filter_by(key=SINCE_KEY).delete()
    s.commit()
    out = plate.plate(s, weeks=1, now=NOW)
    assert out["tracking_from"] is None and out["partial"] is True
    assert all(x["open"] is None for x in out["days"]) and out["totals"]["change"] is None


def test_first_sync_sets_tracking_start_once(s):
    from saw.models import SyncState

    s.query(SyncState).filter_by(key=SINCE_KEY).delete()
    s.commit()
    sync_all(s)
    first = get_state(s, SINCE_KEY)
    assert first
    sync_all(s)
    assert get_state(s, SINCE_KEY) == first


def test_api(s):
    seed(s)
    r = TestClient(app).get("/api/patterns/plate?weeks=1&lists=theirs")
    assert r.status_code == 200
    body = r.json()
    assert body["lists"] == "theirs" and len(body["days"]) == 7 and "open_now" in body["totals"]
