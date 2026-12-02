import html
import re
from datetime import datetime, timezone

_TAG = re.compile(r"<[^>]+>")
_BR = re.compile(r"<\s*(br|/p|/div|/li|/tr)\s*/?>", re.I)
_WS = re.compile(r"[ \t\u00a0]+")
_NL = re.compile(r"\n{3,}")

# Lines that start quoted history in replies/forwards.
_QUOTE_MARKERS = re.compile(
    r"^(From:\s.+|-{2,}\s*Original (Message|Appointment)\s*-{2,}|On .+ wrote:|_{10,})\s*$",
    re.I | re.M,
)
_SIGNATURE_MARKERS = re.compile(r"^(Want to book a meeting with me\?.*)$", re.I | re.M)

_SECRET = re.compile(
    r"(?i)\b(password|passwd|pwd|passcode|secret|api[-_ ]?key|token|client[-_ ]?secret)\b(\s*[:=]?\s*)(\S+)"
)
_ANGLE_URL = re.compile(r"<https?://[^>\s]+>")
_LONG_URL = re.compile(r"https?://([^/\s?#<>\"']+)[^\s<>\"']*")


def tidy_links(s: str | None) -> str:
    """Drop Outlook's <safelink> echoes and shorten very long URLs to their host."""
    if not s:
        return ""
    s = _ANGLE_URL.sub("", s)
    return _LONG_URL.sub(lambda m: f"[link: {m.group(1)}]" if len(m.group(0)) > 90 else m.group(0), s)


def html_to_text(s: str | None) -> str:
    if not s:
        return ""
    s = _BR.sub("\n", s)
    s = _TAG.sub("", s)
    s = html.unescape(s)
    s = _WS.sub(" ", s)
    return _NL.sub("\n\n", s).strip()


def strip_quoted(s: str) -> str:
    """Drop quoted history from an email body; keep only the new part.
    A pure forward (marker at the very start) keeps the forwarded text."""
    if not s:
        return ""
    s = _NL.sub("\n\n", re.sub(r"[ \t]+\n", "\n", s.replace("\r\n", "\n"))).strip()
    m = _QUOTE_MARKERS.search(s)
    if m and m.start() > 0:
        s = s[: m.start()]
    m = _SIGNATURE_MARKERS.search(s)
    if m and m.start() > 0:
        s = s[: m.start()]
    return s.strip()


def redact(s: str | None) -> str:
    if not s:
        return ""
    return _SECRET.sub(lambda m: f"{m.group(1)}{m.group(2)}[redacted]", tidy_links(s))


def clean_subject(s: str | None) -> str:
    s = s or ""
    return re.sub(
        r"^((re|fw|fwd|aw)\s*:\s*|\[ext(ernal)?\]\s*|(accepted|declined|tentative|canceled|cancelled|new time proposed|automatic reply|out of office)\s*:\s*)+",
        "",
        s.strip(),
        flags=re.I,
    ).strip()


def parse_dt(s: str | None) -> datetime | None:
    """Graph timestamps: '2026-10-02T04:30:32Z' or '2026-10-02T09:00:00.0000000' (UTC when timeZone=UTC)."""
    if not s:
        return None
    s = s.strip().replace("Z", "+00:00")
    if "." in s:
        head, frac = s.split(".", 1)
        tz = ""
        for sep in ("+", "-"):
            if sep in frac:
                frac, tz = frac.split(sep, 1)
                tz = sep + tz
                break
        s = f"{head}.{frac[:6]}{tz}"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def aware(dt: datetime | None) -> datetime | None:
    """SQLite drops tzinfo; everything is stored as UTC."""
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def iso_z(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# Teams deep link to a chat message. Without the chat context Teams doesn't open the chat (#162).
TEAMS_MESSAGE_PREFIX = "https://teams.microsoft.com/l/message/"
TEAMS_CHAT_CONTEXT = "context=%7B%22contextType%22%3A%22chat%22%7D"  # {"contextType":"chat"}, URL-encoded


def teams_message_url(chat_id: str, message_id: str) -> str:
    return f"{TEAMS_MESSAGE_PREFIX}{chat_id}/{message_id}?{TEAMS_CHAT_CONTEXT}"


def fix_teams_link(url: str | None) -> str | None:
    """Add the chat context to a Teams message link stored before #162."""
    if not url or not url.startswith(TEAMS_MESSAGE_PREFIX) or "context=" in url:
        return url
    return f"{url}{'&' if '?' in url else '?'}{TEAMS_CHAT_CONTEXT}"
