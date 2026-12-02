from types import SimpleNamespace

from saw.collect.base import Me
from saw.mcp import parse_tool_text
from saw.rules import Exclusions, _compile, match_project
from saw.text import clean_subject, parse_dt, redact, strip_quoted, tidy_links

ME = Me(id="83739f68-9670-4257-99ea-06d63a9e30ad", email="me@corp.com", name="Pat Example", given="Pat")


def test_clean_subject_strips_reply_and_rsvp_prefixes():
    assert clean_subject("RE: FW: [EXTERNAL] Budget") == "Budget"
    assert clean_subject("Canceled: Weekly stand-up") == "Weekly stand-up"
    assert clean_subject("Accepted: RE: Plan") == "Plan"
    assert clean_subject("Automatic reply: CoWork Stand Up") == "CoWork Stand Up"


def test_strip_quoted_keeps_new_text_only():
    body = "Thanks, will do by Friday.\r\n\r\nFrom: Someone Else\r\nSent: Monday\r\nOld text"
    assert strip_quoted(body) == "Thanks, will do by Friday."


def test_redact_hides_secret_values():
    assert "hunter2" not in redact("the password: hunter2 for the demo")


def test_tidy_links_shortens_safelinks():
    s = "see https://nam11.safelinks.protection.outlook.com/?url=" + "x" * 120 + " <https://a.b/c> ok"
    assert tidy_links(s) == "see [link: nam11.safelinks.protection.outlook.com]  ok"


def test_parse_dt_handles_graph_formats():
    assert parse_dt("2026-10-02T04:30:32Z").tzinfo is not None
    assert parse_dt("2026-10-02T09:00:00.0000000").hour == 9


def test_parse_tool_text_unwraps_raw_response():
    text = 'Done.\n{"rawResponse": "{\\"value\\": [1, 2]}"}'
    assert parse_tool_text(text) == {"value": [1, 2]}


def test_me_matches_exchange_x500_address():
    assert ME.is_me("/o=exchangelabs/ou=exchange/cn=recipients/cn=abc-83739f68-96")
    assert ME.is_me(user_id="83739F68-9670-4257-99EA-06D63A9E30AD")
    assert not ME.is_me("other@corp.com")


def test_exclusions():
    ex = Exclusions(
        drop_subject=_compile([r"\[SEC=OFFICIAL"]),
        drop_sender_domains={"secret.gov"},
        personal_domains={"home.net"},
        automated_sender=_compile(["no-?reply"]),
    )
    assert ex.drop_reason("Hi [SEC=OFFICIAL]", "", [], "a@b.com", ME.email) == "subject rule"
    assert ex.drop_reason("Hi", "", [{"email": "x@secret.gov"}], "a@b.com", ME.email) == "domain rule"
    assert ex.drop_reason("Hi", "", [{"email": "me@corp.com"}], "me@home.net", ME.email) == "personal"
    assert ex.drop_reason("Hi", "", [{"email": "c@client.com"}], "me@home.net", ME.email) is None
    assert ex.is_automated("noreply@vendor.com", "Hello")


def test_match_project_prefers_domains():
    projects = [
        SimpleNamespace(id=1, domains=["client.com"], keywords=["alpha"]),
        SimpleNamespace(id=2, domains=[], keywords=["beta"]),
    ]
    assert match_project(projects, "status update", ["x@client.com"]) == 1
    assert match_project(projects, "the beta rollout", []) == 2
    assert match_project(projects, "alphabet soup", []) is None
