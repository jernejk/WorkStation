"""Matching everything again after clients or topics change, in the background (#142).

Saving a client or topic used to wait while every message, meeting, task and file was matched again, which takes
seconds and grows with your data. Saves now return at once and ask for a re-match here. Only one runs at a time:
asking while one is running means one more pass when it finishes (however many times you ask), so three topics
added in a row cost at most two passes, and the last one sees all three.
"""

import logging
import threading

from .assign import reassign_all
from .db import SessionLocal

log = logging.getLogger(__name__)

_lock = threading.Lock()
_idle = threading.Event()
_idle.set()
_state = {"running": False, "again": False, "error": False}


def request() -> None:
    """Match everything again soon. Returns at once."""
    with _lock:
        if _state["running"]:
            _state["again"] = True
            return
        _state["running"] = True
        _state["error"] = False
        _idle.clear()
    threading.Thread(target=_run, name="rematch", daemon=True).start()


def _run() -> None:
    while True:
        try:
            with SessionLocal() as s:
                reassign_all(s)
                s.commit()
            failed = False
        except Exception:  # noqa: BLE001 - the next save or collection matches again
            log.exception("Matching again after a client or topic change failed")
            failed = True
        with _lock:
            _state["error"] = failed
            if not _state["again"]:
                _state["running"] = False
                _idle.set()
                return
            _state["again"] = False


def status() -> dict:
    with _lock:
        return {"running": _state["running"], "error": _state["error"]}


def busy() -> bool:
    return not _idle.is_set()


def wait(timeout: float = 120) -> bool:
    """Until no re-match is running or due. For tests, and for anything that must see the result."""
    return _idle.wait(timeout)
