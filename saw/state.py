from datetime import datetime, timezone

from sqlalchemy.orm import Session

from .models import SyncState


def get_state(s: Session, key: str, default=None):
    row = s.get(SyncState, key)
    return row.value if row else default


def set_state(s: Session, key: str, value) -> None:
    row = s.get(SyncState, key)
    if row:
        row.value = value
        row.updated_at = datetime.now(timezone.utc)
    else:
        s.add(SyncState(key=key, value=value))
