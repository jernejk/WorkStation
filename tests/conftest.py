from datetime import timezone
from zoneinfo import ZoneInfo

import pytest


@pytest.fixture
def today_clock(monkeypatch):
    """Use a fixed local day and interpret SQLite's naive event timestamps as UTC on any host."""
    from api import main

    monkeypatch.setattr(main, "TZ", ZoneInfo("Australia/Sydney"))
    monkeypatch.setattr(main.settings, "timezone", main.TZ.key)
    iso = main._iso
    monkeypatch.setattr(main, "_iso", lambda dt: iso(dt.replace(tzinfo=timezone.utc) if dt and not dt.tzinfo else dt))
