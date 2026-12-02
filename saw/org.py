"""My organisation (#100): its name, the email domains that count as internal, and partner organisations.

Nothing about any one organisation is built in. The name is what I set in Settings, else the directory's company name
for me, else a guess from my sign-in domain (contoso.com.au is "Contoso"). My own sign-in domain is always internal;
I can add others, such as a sister company that shares the work. Partners are organisations I work alongside that
aren't my clients, such as a vendor or a subcontractor.

Saved in sync_state "org.config". Until it's saved, .env's values are used (SAW_ORG_NAME, SAW_INTERNAL_DOMAINS,
SAW_PARTNERS). Like ``appconfig``, ``load`` puts the effective values on ``settings`` (org_name, internal_domains with
my own domain added, partners) for code without a database session; the worker refreshes them before every run.
"""

import re
import time
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from .config import settings
from .state import get_state, set_state

KEY = "org.config"
ENV = {"org_name": settings.org_name, "internal_domains": list(settings.internal_domains), "partners": list(settings.partners)}
MAX_DOMAINS = 30
MAX_PARTNERS = 50
DOMAIN_RE = re.compile(r"^(?=.{3,253}$)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$")
# Second-level labels under a country code (contoso.com.au, contoso.co.uk), skipped when guessing a name.
SECOND_LEVEL = {"ac", "co", "com", "edu", "gov", "govt", "ltd", "ne", "net", "nhs", "or", "org", "plc", "sch"}


def domain_of(email: str | None) -> str | None:
    email = (email or "").strip().lower()
    return email.rsplit("@", 1)[1] if "@" in email else None


def matches(domain: str | None, domains) -> bool:
    """contoso.com and its subdomains (au.contoso.com) are both contoso.com."""
    d = (domain or "").lower()
    return bool(d) and any(d == x or d.endswith("." + x) for x in domains)


def guess_name(domain: str | None) -> str:
    """'contoso.com.au' -> 'Contoso'; 'au.contoso.com' -> 'Contoso'. Empty if there's nothing to go on."""
    labels = [x for x in (domain or "").lower().split(".") if x]
    if len(labels) < 2:
        return ""
    labels.pop()
    if len(labels) > 1 and labels[-1] in SECOND_LEVEL:
        labels.pop()
    word = labels[-1]
    return word[:1].upper() + word[1:]


def clean_domain(value: str) -> str:
    """'@Contoso.com', 'https://www.contoso.com/about' -> 'contoso.com'. ValueError if it isn't a domain."""
    d = (value or "").strip().lower()
    d = re.sub(r"^[a-z]+://", "", d).split("/")[0].split("?")[0].lstrip("@").rstrip(".")
    d = d.rsplit("@", 1)[-1]
    if d.startswith("www."):
        d = d[4:]
    if not DOMAIN_RE.match(d):
        raise ValueError(f"“{value.strip()}” isn't an email domain (like contoso.com).")
    return d


def _clean_domains(values, what: str) -> list[str]:
    out = list(dict.fromkeys(clean_domain(v) for v in values or [] if str(v).strip()))
    if len(out) > MAX_DOMAINS:
        raise ValueError(f"{what} can have up to {MAX_DOMAINS} domains.")
    return out


def _clean_partners(values) -> list[dict]:
    out, seen = [], {}
    for p in values or []:
        name = re.sub(r"\s+", " ", str((p or {}).get("name") or "")).strip()[:80]
        domains = _clean_domains((p or {}).get("domains"), name or "A partner")
        if not name and not domains:
            continue
        if not name:
            raise ValueError("Give each partner a name.")
        if not domains:
            raise ValueError(f"Give {name} at least one email domain.")
        for d in domains:
            if d in seen:
                raise ValueError(f"{d} is listed for both {seen[d]} and {name}.")
            seen[d] = name
        out.append({"name": name, "domains": domains})
    if len(out) > MAX_PARTNERS:
        raise ValueError(f"WorkStation can keep up to {MAX_PARTNERS} partners.")
    return out


def _me(s: Session, company: bool = True) -> tuple[str | None, str | None]:
    """My email domain and (if asked) the company the directory says I work for."""
    me = get_state(s, "me") or {}
    email = (me.get("email") or "").lower()
    found = ((get_state(s, "people.profiles") or {}).get(email) or {}).get("companyName") if email and company else None
    return domain_of(email), (found or "").strip() or None


def effective(s: Session, suggest: bool = True) -> dict:
    """``suggest=False`` skips looking up the directory's company name when a name has been saved (it's only a
    suggestion then)."""
    saved = get_state(s, KEY) or {}
    name = (saved.get("name") if "name" in saved else ENV["org_name"]) or ""
    my_domain, company = _me(s, company=suggest or not name)
    suggested = company or guess_name(my_domain)
    extra = saved["internal_domains"] if "internal_domains" in saved else [d.strip().lower().lstrip("@") for d in ENV["internal_domains"] if d and d.strip()]
    partners = saved["partners"] if "partners" in saved else ENV["partners"]
    return {
        "name": name or suggested or "",
        "name_saved": name or None,
        "name_suggested": suggested or None,
        "name_source": "saved" if name else "directory" if company else "domain" if suggested else None,
        "my_domain": my_domain,
        "internal_domains": [d for d in dict.fromkeys(extra) if d != my_domain],
        "partners": [{"name": p.get("name"), "domains": list(p.get("domains") or [])} for p in partners if isinstance(p, dict)],
        "checked_at": saved.get("checked_at"),
        "saved": bool(saved),
    }


def internal(values: dict) -> list[str]:
    """Every internal domain: mine first, then the others."""
    return ([values["my_domain"]] if values["my_domain"] else []) + values["internal_domains"]


def load(s: Session) -> dict:
    values = effective(s)
    settings.org_name = values["name"]
    settings.internal_domains = internal(values)
    settings.partners = values["partners"]
    return values


_last_check = 0.0


def refresh(s: Session, every: float = 60) -> None:
    global _last_check
    if time.monotonic() - _last_check < every:
        return
    _last_check = time.monotonic()
    load(s)


def view(s: Session) -> dict:
    values = load(s)
    return {**values, "checked": bool(values["checked_at"]), "all_internal": internal(values)}


def save(s: Session, name: str | None = None, internal_domains: list[str] | None = None,
         partners: list[dict] | None = None) -> dict:
    """Only the parts given; saving counts as having checked them."""
    saved = dict(get_state(s, KEY) or {})
    current = effective(s)
    if name is not None:
        saved["name"] = re.sub(r"\s+", " ", name).strip()[:80]
    if internal_domains is not None:
        saved["internal_domains"] = [d for d in _clean_domains(internal_domains, "Internal domains") if d != current["my_domain"]]
    if partners is not None:
        saved["partners"] = _clean_partners(partners)
    mine = set(internal({**current, "internal_domains": saved.get("internal_domains", current["internal_domains"])}))
    for p in saved.get("partners", current["partners"]):
        if clash := [d for d in p["domains"] if d in mine]:
            raise ValueError(f"{clash[0]} is one of your internal domains, so it can't also be {p['name']}'s.")
    saved["checked_at"] = datetime.now(timezone.utc).isoformat()
    set_state(s, KEY, saved)
    s.flush()
    return view(s)


def mark_checked(s: Session) -> dict:
    """'Looks right': keep what's there, and stop asking."""
    current = effective(s)
    saved = dict(get_state(s, KEY) or {})
    saved.setdefault("internal_domains", current["internal_domains"])
    saved.setdefault("partners", current["partners"])
    saved["checked_at"] = datetime.now(timezone.utc).isoformat()
    set_state(s, KEY, saved)
    s.flush()
    return view(s)


def classify(email: str | None, values: dict | None = None) -> tuple[str, str | None]:
    """("internal", my organisation's name) | ("partner", the partner's name) | ("external", None) | ("unknown", None).

    Without ``values``, uses what ``load`` last put on settings."""
    domain = domain_of(email)
    if not domain:
        return "unknown", None
    doms = internal(values) if values else settings.internal_domains
    if matches(domain, doms):
        return "internal", (values or {}).get("name") or settings.org_name or None
    partners = values["partners"] if values else settings.partners
    for p in partners:
        if matches(domain, p.get("domains") or []):
            return "partner", p.get("name")
    return "external", None


# ---------------------------------------------------------------- for the AI's prompts


def role(title: str | None) -> str:
    """' (Senior Manager at Contoso)' after a name in a prompt; ' (at Contoso)' or ' (Senior Manager)' with less to go
    on; empty with nothing."""
    title, name = (title or "").strip(), settings.org_name
    text = f"{title} at {name}" if title and name else title or (f"at {name}" if name else "")
    return f" ({text})" if text else ""


def outside() -> str:
    """'Contoso' or, before WorkStation knows it, 'their own organisation': what a client is outside of."""
    return settings.org_name or "their own organisation"


def prompt_note(given: str) -> str:
    """Who counts as a colleague and who's a partner, for a system prompt; empty if WorkStation knows neither."""
    lines = []
    if settings.internal_domains:
        lines.append(f"People at {', '.join(settings.internal_domains)} are {given}'s colleagues at {outside()} (internal).")
    if settings.partners:
        names = "; ".join(f"{p['name']} ({', '.join(p.get('domains') or [])})" for p in settings.partners)
        lines.append(f"Partners, organisations {given} works alongside that are neither clients nor colleagues: {names}.")
    return "\n".join(lines)
