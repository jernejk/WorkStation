"""Matching again after a client or topic change runs in the background, one at a time (#142)."""

import threading
import time

from saw import rematch


def test_saves_dont_wait_and_requests_coalesce(monkeypatch):
    started, release, runs = threading.Event(), threading.Event(), []

    def slow_reassign(s):
        runs.append(time.monotonic())
        started.set()
        release.wait(5)

    monkeypatch.setattr(rematch, "reassign_all", slow_reassign)
    monkeypatch.setattr(rematch, "SessionLocal", _NoDb)

    t0 = time.monotonic()
    rematch.request()
    assert time.monotonic() - t0 < 0.5  # returns at once
    assert started.wait(2) and rematch.busy()
    for _ in range(5):  # asked again five times while it runs: one more pass, not five
        rematch.request()
    release.set()
    assert rematch.wait(5) and not rematch.busy()
    assert len(runs) == 2


def test_a_failed_pass_doesnt_wedge_it(monkeypatch):
    calls = []

    def boom(s):
        calls.append(1)
        raise RuntimeError("database went away")

    monkeypatch.setattr(rematch, "reassign_all", boom)
    monkeypatch.setattr(rematch, "SessionLocal", _NoDb)
    rematch.request()
    assert rematch.wait(5)
    rematch.request()
    assert rematch.wait(5) and len(calls) == 2
    assert rematch.status() == {"running": False, "error": True}
    monkeypatch.setattr(rematch, "reassign_all", lambda s: None)
    rematch.request()
    assert rematch.wait(5)
    assert rematch.status() == {"running": False, "error": False}


class _NoDb:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def commit(self):
        pass
