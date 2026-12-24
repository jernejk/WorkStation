"""Two people's work never ends up in one database."""

import os

import pytest

os.environ.setdefault("SAW_DATABASE_URL", "sqlite:///./one-account-test.db")

from saw.collect.base import load_identity  # noqa: E402
from saw.db import Base, SessionLocal, engine  # noqa: E402
from saw.mcp import McpError  # noqa: E402
from saw.state import get_state, set_state  # noqa: E402

ALEX = {"id": "A1", "email": "alex@contoso.example", "name": "Alex Morgan", "given": "Alex", "title": "", "fetched": None}


class Account:
    def __init__(self, ident):
        self.ident = ident

    def call(self, *_):
        return {"id": self.ident, "mail": "alex@contoso.example", "displayName": "Alex Morgan"}


def test_a_new_connection_has_to_be_the_same_account():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as s:
        set_state(s, "me", ALEX)
        with pytest.raises(McpError, match="different Microsoft 365 account"):
            load_identity(s, Account("B2"))
        assert get_state(s, "me") == ALEX
        assert load_identity(s, Account("a1")).name == "Alex Morgan"
        assert get_state(s, "me")["fetched"]
        set_state(s, "me", None)
        assert load_identity(s, Account("B2")).id == "B2"  # nothing collected yet: any account
