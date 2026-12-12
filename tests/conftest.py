from zoneinfo import ZoneInfo

import pytest


@pytest.fixture
def today_clock(monkeypatch):
    """Pin the app's local day independently of the machine running the tests."""
    from api import main

    monkeypatch.setattr(main, "TZ", ZoneInfo("Australia/Sydney"))
    monkeypatch.setattr(main.settings, "timezone", main.TZ.key)
