"""Exclusion rules and project matching, loaded from local YAML config.

The YAML files live in ``config/`` and are gitignored: they name real clients.
"""

import logging
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

from .config import settings

log = logging.getLogger(__name__)


@dataclass
class Exclusions:
    drop_subject: list[re.Pattern] = field(default_factory=list)
    drop_body: list[re.Pattern] = field(default_factory=list)
    drop_sender_domains: set[str] = field(default_factory=set)
    drop_addresses: set[str] = field(default_factory=set)
    personal_domains: set[str] = field(default_factory=set)
    # People in my personal life who happen to reach me at work (e.g. family on their own work accounts).
    personal_addresses: set[str] = field(default_factory=set)
    automated_sender: list[re.Pattern] = field(default_factory=list)
    automated_subject: list[re.Pattern] = field(default_factory=list)
    personal_calendar: list[re.Pattern] = field(default_factory=list)
    server_subject_prefixes: list[str] = field(default_factory=list)

    def drop_reason(self, subject: str, body: str, participants: list[dict], sender: str, me: str) -> str | None:
        for p in self.drop_subject:
            if p.search(subject or ""):
                return "subject rule"
        for p in self.drop_body:
            if p.search(body or ""):
                return "body rule"
        emails = {(x.get("email") or "").lower() for x in participants if x.get("email")}
        emails.add((sender or "").lower())
        emails.discard("")
        if emails & self.drop_addresses:
            return "address rule"
        if any(e.split("@")[-1] in self.drop_sender_domains for e in emails):
            return "domain rule"
        others = {e for e in emails if e != me.lower() and "@" in e}
        if others and all(e in self.personal_addresses or e.split("@")[-1] in self.personal_domains for e in others):
            return "personal"
        return None

    def is_automated(self, sender: str, subject: str) -> bool:
        return any(p.search(sender or "") for p in self.automated_sender) or any(
            p.search(subject or "") for p in self.automated_subject
        )

    def is_personal_event(self, subject: str) -> bool:
        return any(p.search(subject or "") for p in self.personal_calendar)


def _compile(items) -> list[re.Pattern]:
    return [re.compile(x, re.I) for x in (items or [])]


def _load_yaml(path: str, example_ok: bool = True) -> dict:
    """The YAML file, or its .example beside it when it's missing (``example_ok``: the example exclusions are sensible
    defaults; the example clients and topics are only examples, #129)."""
    p = Path(path)
    if not p.exists():
        example = p.with_name(p.stem + ".example" + p.suffix)
        if example_ok and example.exists():
            log.warning("%s missing; using %s", p, example)
            p = example
        else:
            return {}
    return yaml.safe_load(p.read_text(encoding="utf-8")) or {}


def load_exclusions() -> Exclusions:
    cfg = _load_yaml(settings.exclusions_file)
    drop = cfg.get("drop", {})
    auto = cfg.get("automated", {})
    return Exclusions(
        drop_subject=_compile(drop.get("subject_patterns")),
        drop_body=_compile(drop.get("body_patterns")),
        drop_sender_domains={d.lower() for d in drop.get("sender_domains", [])},
        drop_addresses={a.lower() for a in drop.get("addresses", [])},
        personal_domains={d.lower() for d in drop.get("personal_domains", [])},
        personal_addresses={a.lower() for a in drop.get("personal_addresses", [])},
        automated_sender=_compile(auto.get("sender_patterns")),
        automated_subject=_compile(auto.get("subject_patterns")),
        personal_calendar=_compile(cfg.get("personal_calendar", {}).get("subject_patterns")),
        server_subject_prefixes=list(drop.get("subject_prefixes_server", [])),
    )


PERSONAL_KEY = "exclusions.personal_addresses"


def personal_addresses(s) -> list[str]:
    """Addresses marked personal in the portal (stored locally, on top of the YAML config)."""
    from .state import get_state

    return sorted({a.lower() for a in (get_state(s, PERSONAL_KEY) or []) if a})


def load_exclusions_for(s) -> Exclusions:
    """The YAML rules plus whatever has been marked personal in the portal."""
    excl = load_exclusions()
    excl.personal_addresses |= set(personal_addresses(s))
    return excl


def load_seed_projects() -> list[dict]:
    return _load_yaml(settings.projects_file, example_ok=False).get("projects", []) or []


def load_seed_clients() -> list[dict]:
    return _load_yaml(settings.projects_file, example_ok=False).get("clients", []) or []


def _domains(emails: list[str]) -> set[str]:
    return {e.lower().split("@")[-1] for e in emails if e and "@" in e}


def _domain_hits(domains_cfg, domains: set[str]) -> int:
    n = 0
    for d in domains_cfg or []:
        d = d.lower()
        if any(x == d or x.endswith("." + d) for x in domains):
            n += 1
    return n


@lru_cache(maxsize=4096)
def _kw_re(k: str) -> re.Pattern:
    return re.compile(r"(?<!\w)" + re.escape(k.lower()) + r"(?!\w)")


def _keyword_hits(keywords, text_l: str) -> int:
    return sum(1 for k in keywords or [] if k and _kw_re(k).search(text_l))


def match_project(projects, text: str, emails: list[str]) -> int | None:
    """Score each project on participant domains (strong) and keywords (weaker)."""
    return match(projects, [], text, emails).topic_id


@dataclass
class Match:
    client_id: int | None = None
    topic_id: int | None = None
    theme_ids: list[int] = field(default_factory=list)


def match(topics, clients, text: str, emails: list[str]) -> Match:
    """Work out who a message is for (client), what it's about (main topic) and which themes it touches.

    Clients: participant domains (strong) or keywords such as the client's name.
    Main topic: among non-theme topics; a topic of the matched client is preferred, and a client's
    only topic wins by default. Themes are tags matched on keywords (or the theme's name).
    """
    text_l = (text or "").lower()
    domains = _domains(emails)

    client_id, best, by_domain = None, 0, False
    for c in clients:
        dom = _domain_hits(c.domains, domains)
        score = 3 * dom + 2 * _keyword_hits(c.keywords, text_l)
        if score > best:
            client_id, best, by_domain = c.id, score, dom > 0
    if best < 2:
        client_id, by_domain = None, False

    mains = [t for t in topics if getattr(t, "kind", "engagement") != "theme"]
    per_client: dict[int, int] = {}
    for t in mains:
        if getattr(t, "client_id", None):
            per_client[t.client_id] = per_client.get(t.client_id, 0) + 1
    topic_id, best = None, 0
    for t in mains:
        own_domain = _domain_hits(t.domains, domains)
        tc = getattr(t, "client_id", None)
        # Mail from a client's own domain can't be about another client's topic on a keyword alone.
        if by_domain and tc and tc != client_id and not own_domain:
            continue
        score = 3 * own_domain + 2 * _keyword_hits(t.keywords, text_l)
        if client_id and tc == client_id:
            score += 2 if per_client.get(tc) == 1 else 1
        if score > best:
            topic_id, best = t.id, score
    if best < 2:
        topic_id = None
    if topic_id and not by_domain:
        # No domain evidence for the client, so the topic's client is the better guess.
        client_id = next((getattr(t, "client_id", None) for t in mains if t.id == topic_id), None) or client_id

    themes = []
    for t in topics:
        if getattr(t, "kind", None) == "theme":
            terms = list(t.keywords or []) or [t.name]
            if _keyword_hits(terms, text_l):
                themes.append(t.id)
    return Match(client_id, topic_id, sorted(themes))
