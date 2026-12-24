from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from ..config import settings
from ..mcp import McpClient, McpError
from ..rules import Exclusions
from ..state import get_state, set_state

OTHER_ACCOUNT = ("This is a different Microsoft 365 account from the one whose work is already in WorkStation, so nothing "
                 "was collected. Connect the original account in Settings → Connection and accounts.")


@dataclass
class Me:
    id: str
    email: str
    name: str
    given: str
    title: str = ""

    def is_me(self, address: str | None = None, name: str | None = None, user_id: str | None = None) -> bool:
        a = (address or "").lower()
        if user_id and user_id.lower() == self.id.lower():
            return True
        if a and a == self.email.lower():
            return True
        # Sent items can carry the Exchange X500 address, which embeds the object id.
        if a.startswith("/o=exchangelabs") and self.id.split("-")[0].lower() in a:
            return True
        return bool(name) and not a and name == self.name


@dataclass
class Ctx:
    s: Session
    client: McpClient
    me: Me
    excl: Exclusions
    now: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    touched: set[str] = field(default_factory=set)
    stats: dict = field(default_factory=dict)

    def bump(self, key: str, n: int = 1) -> None:
        self.stats[key] = self.stats.get(key, 0) + n

    @property
    def backfill_start(self) -> datetime:
        return self.now - timedelta(days=settings.backfill_days)


def load_identity(s: Session, client: McpClient) -> Me:
    cached = get_state(s, "me")
    if cached and cached.get("fetched") and (
        datetime.now(timezone.utc) - datetime.fromisoformat(cached["fetched"]) < timedelta(days=1)
    ):
        return Me(**{k: cached[k] for k in ("id", "email", "name", "given", "title")})
    p = client.call("me", "GetMyDetails", {})
    me = Me(
        id=p.get("id", ""),
        email=(p.get("mail") or p.get("userPrincipalName") or "").lower(),
        name=p.get("displayName", ""),
        given=p.get("givenName", ""),
        title=p.get("jobTitle", "") or "",
    )
    # Without "fetched" the connection is new (a restore, or a change in how to connect): never mix two people's work.
    if cached and cached.get("id") and not cached.get("fetched") and me.id.lower() != cached["id"].lower():
        raise McpError(OTHER_ACCOUNT)
    set_state(s, "me", {**me.__dict__, "fetched": datetime.now(timezone.utc).isoformat()})
    return me
