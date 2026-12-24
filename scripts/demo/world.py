"""Demo world: fills a throwaway SQLite database with a fictional, busy working day.

Alex Morgan, Principal Consultant at Strant Heavy Industries, works with three clients
(Harbourside Health, Kestrel Logistics, Blue Ridge Energy). Everything here is invented:
names, companies, domains (*.example), links and numbers. Dates are relative to "now", so
screenshots and videos always look current.

Usage (seeds a database file, then exits; safe to run again, it starts from scratch):

    .venv\\Scripts\\python.exe scripts\\demo\\world.py C:\\path\\to\\demo.db

To browse it, use scripts\\demo\\serve.py, which seeds a temp database and runs the app on it
with every outside call (Microsoft 365, Azure, the AI model, GitHub, updates) stubbed out.

The same canned "model" (fake_complete_json / fake_call_model) is used both to seed the cached
AI results (meeting prep, start-my-day brief) and by serve.py to answer live requests, so the
text stays consistent. To extend the world for a new feature video, add data in seed() (or a
helper it calls) and, if the feature calls the model, a branch in fake_complete_json.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: world.py <path-to-sqlite-file>")
    os.environ["SAW_DATABASE_URL"] = "sqlite:///" + str(Path(sys.argv[1]).resolve()).replace("\\", "/")

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import hashlib  # noqa: E402
import json  # noqa: E402
import random  # noqa: E402
import re  # noqa: E402
from datetime import date, datetime, timedelta, timezone  # noqa: E402

UTC = timezone.utc
ME_EMAIL = "alex.morgan@strantheavy.example"
ME_NAME = "Alex Morgan"
ORG = "Strant Heavy Industries"
SP = "https://strantheavy.sharepoint.example"
OD = "https://strantheavy-my.sharepoint.example/personal/alex_morgan/Documents"
HSP = "https://harbourside.sharepoint.example"

# email -> (display name, job title, department, company, manager email)
PEOPLE: dict[str, tuple[str, str, str, str, str | None]] = {
    ME_EMAIL: (ME_NAME, "Principal Consultant", "Modern Work", ORG, "ruth.adams@strantheavy.example"),
    "ruth.adams@strantheavy.example": ("Ruth Adams", "Practice Lead, Modern Work", "Modern Work", ORG, "owen.price@strantheavy.example"),
    "priya.nair@strantheavy.example": ("Priya Nair", "Security Analyst", "Cyber Security", ORG, "hannah.cole@strantheavy.example"),
    "sam.ellis@strantheavy.example": ("Sam Ellis", "Senior Consultant", "Modern Work", ORG, "ruth.adams@strantheavy.example"),
    "jordan.lee@strantheavy.example": ("Jordan Lee", "Solution Architect", "AI & Automation", ORG, "ruth.adams@strantheavy.example"),
    "mei.tanaka@strantheavy.example": ("Mei Tanaka", "Change & Adoption Lead", "Modern Work", ORG, "ruth.adams@strantheavy.example"),
    "ben.okafor@strantheavy.example": ("Ben Okafor", "Account Executive", "Sales", ORG, "owen.price@strantheavy.example"),
    "hannah.cole@strantheavy.example": ("Hannah Cole", "Head of Cyber Security", "Cyber Security", ORG, "owen.price@strantheavy.example"),
    "owen.price@strantheavy.example": ("Owen Price", "Managing Director", "Leadership", ORG, None),
    "dana.whitfield@harbourside.example": ("Dana Whitfield", "Head of Digital Workplace", "Digital", "Harbourside Health", None),
    "liam.oconnor@harbourside.example": ("Liam O'Connor", "Procurement Lead", "Procurement", "Harbourside Health", None),
    "nina.patel@harbourside.example": ("Nina Patel", "Training Coordinator", "People & Culture", "Harbourside Health", "dana.whitfield@harbourside.example"),
    "marco.rossi@kestrel.example": ("Marco Rossi", "Operations Manager", "Operations", "Kestrel Logistics", None),
    "aisha.khan@kestrel.example": ("Aisha Khan", "QA Lead", "Technology", "Kestrel Logistics", "marco.rossi@kestrel.example"),
    "pete.walsh@kestrel.example": ("Pete Walsh", "Depot Supervisor, Westgate", "Operations", "Kestrel Logistics", "marco.rossi@kestrel.example"),
    "tom.becker@blueridge.example": ("Tom Becker", "IT Director", "Information Technology", "Blue Ridge Energy", None),
    "grace.liu@blueridge.example": ("Grace Liu", "Internal Comms Manager", "Communications", "Blue Ridge Energy", "tom.becker@blueridge.example"),
    "chris.dunn@fernhill.example": ("Chris Dunn", "Data Lead", "Analytics", "Fernhill Analytics", None),
}

CLIENTS = [
    ("Harbourside Health", ["harbourside.example"], ["Harbourside"]),
    ("Kestrel Logistics", ["kestrel.example"], ["Kestrel", "Westgate depot", "Eastfield depot"]),
    ("Blue Ridge Energy", ["blueridge.example"], ["Blue Ridge"]),
]

# name, kind, client, keywords, description, pin
TOPICS = [
    ("Copilot pilot: wave 2", "engagement", "Harbourside Health", ["wave 2", "champion", "pilot"],
     "Second wave of the Microsoft 365 Copilot rollout at Harbourside: 500 more licences, champions and training.", True),
    ("Depot scheduling agent", "engagement", "Kestrel Logistics", ["depot agent", "shift-hours", "rostering"],
     "Agent that builds depot shift rosters for Kestrel's Westgate and Eastfield depots.", True),
    ("Intranet proposal", "opportunity", "Blue Ridge Energy", ["intranet", "content audit"],
     "Proposal to rebuild Blue Ridge's intranet on SharePoint with Copilot-ready content.", False),
    ("Guest access review", "internal", None, ["guest access", "stale guests"],
     "Internal review of Teams guest accounts and external sharing at Strant Heavy.", False),
    ("Modern Work practice", "internal", None, ["utilisation", "practice"],
     "Running the Modern Work practice: forecast, utilisation, pre-sales.", False),
    ("Agent 365", "theme", None, ["Agent 365", "Agent365"],
     "Everything about Agent 365, across clients.", False),
]

PILOT, DEPOT, INTRANET, GUESTS, PRACTICE, AGENT365 = (t[0] for t in TOPICS)


def name_of(email: str) -> str:
    return PEOPLE.get(email, (email.split("@")[0].replace(".", " ").title(),))[0]


def person(email: str) -> dict:
    return {"name": name_of(email), "email": email}


def _h(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()[:16]

class Clock:
    """Local-day helpers. Everything is stored as UTC (SQLite drops the offset)."""

    def __init__(self, now: datetime, tz):
        self.now = now.astimezone(UTC)
        self.tz = tz
        self.today = self.now.astimezone(tz).date()

    def at(self, day: int | date, h: int, m: int = 0) -> datetime:
        d = self.today + timedelta(days=day) if isinstance(day, int) else day
        return datetime(d.year, d.month, d.day, h, m, tzinfo=self.tz).astimezone(UTC)

    def ago(self, minutes: float = 0, hours: float = 0, days: float = 0) -> datetime:
        return self.now - timedelta(minutes=minutes, hours=hours, days=days)

    def workday(self, back: int) -> date:
        """The date `back` working days before today (0 = today)."""
        d = self.today
        while back > 0:
            d -= timedelta(days=1)
            if d.weekday() < 5:
                back -= 1
        return d

    def workday_ahead(self, n: int) -> date:
        d = self.today
        while n > 0:
            d += timedelta(days=1)
            if d.weekday() < 5:
                n -= 1
        return d

    def recent(self, h: int, m: int = 0, days_back: int = 0) -> datetime:
        """A clock time on a recent working day that is not in the future."""
        t = self.at(self.workday(days_back), h, m)
        while t > self.now - timedelta(minutes=10):
            days_back += 1
            t = self.at(self.workday(days_back), h, m)
        return t


# ---------------------------------------------------------------------------
# The canned model. Dispatches on the system prompt; returns what each feature expects.
# ---------------------------------------------------------------------------

REF = re.compile(r"^\s*\[([a-z]\d+)\]\s*(.*)$", re.M)


def _refs(text: str) -> list[tuple[str, str]]:
    return [(m.group(1), m.group(2)) for m in REF.finditer(text)]


def _ref(refs: list[tuple[str, str]], prefix: str, *words: str) -> str | None:
    for ref, line in refs:
        low = line.lower()
        if ref.startswith(prefix) and all(w.lower() in low for w in words):
            return ref
    return None


def _field(text: str, label: str) -> str:
    m = re.search(rf"^{re.escape(label)}\s*(.*)$", text, re.M)
    return m.group(1).strip() if m else ""


def _prep(user: str) -> dict:
    refs = _refs(user)
    meeting = _field(user, "Meeting:")
    if "wave 2" not in meeting.lower():
        names = re.findall(r"^- ([A-Z][^<\n]+?) <", user, re.M)[:3]
        return {
            "headline": f"Keep {meeting.split('(')[0].strip() or 'this meeting'} short and agree next steps.",
            "context": "Most of the open items are moving; use the time to confirm owners and dates.",
            "people": [{"name": n.strip(), "role": "", "note": "", "new": False} for n in names],
            "open_loops": [], "talking_points": ["Confirm owners and dates for each open item.",
                                                 "Agree what you will report back next week."],
            "watch_outs": [], "documents": [], "before": ["Skim the latest thread."],
        }
    c = lambda *w: _ref(refs, "c", *w)  # noqa: E731
    f = lambda *w: _ref(refs, "f", *w)  # noqa: E731
    loops = [
        {"text": "Send Dana the champion list and three training dates", "owner": ME_NAME, "ref": c("champion")},
        {"text": "Confirm the extra 500 licences", "owner": "Liam O'Connor", "ref": c("licence")},
        {"text": "Share the wave 1 adoption dashboard with Dana", "owner": ME_NAME, "ref": c("retro")},
        {"text": "Draft the wave 2 comms plan with Mei", "owner": ME_NAME, "ref": c("comms")},
    ]
    docs = [
        {"ref": f("rollout plan"), "why": "The plan Dana will walk through; check dates match the training slots."},
        {"ref": f("champion"), "why": "Your draft list: 6 from Clinical Support, 4 from Finance."},
        {"ref": f("adoption"), "why": "Wave 1 numbers to back the licence request."},
    ]
    return {
        "headline": "Lock wave 2: champions, training dates and the extra 500 licences.",
        "context": ("Wave 1 landed well: 78% of users active each week and about 4.1 hours saved per person. "
                    "Today is about turning that into a wave 2 plan Dana can take to tomorrow's steering group. "
                    "Two items are still with you and one is with Harbourside procurement."),
        "people": [
            {"name": "Dana Whitfield", "role": "Head of Digital Workplace, Harbourside",
             "note": "Organiser. Waiting on your champion list and training dates.", "new": False},
            {"name": "Liam O'Connor", "role": "Procurement Lead, Harbourside",
             "note": "Hasn't confirmed the extra 500 licences yet.", "new": False},
            {"name": "Nina Patel", "role": "Training Coordinator, Harbourside",
             "note": "First meeting with her. Holding three training rooms until midday.", "new": True},
            {"name": "Sam Ellis", "role": "Senior Consultant, Strant Heavy",
             "note": "Running the champions programme with you.", "new": False},
        ],
        "open_loops": [x for x in loops if x["ref"]] + [
            {"text": "Agree what goes to tomorrow's steering group", "owner": "Dana Whitfield", "ref": None}],
        "talking_points": [
            "Propose 10 champions: 6 from Clinical Support and 4 from Finance.",
            "Three 90-minute training sessions next week, with Cowork demoed in session 2.",
            "Use the wave 1 numbers (78% weekly active, 4.1 hours saved) to unblock the licences.",
            "Confirm Clinical Support and Finance go first.",
            "Agree the one-page update for tomorrow's steering group.",
        ],
        "watch_outs": [
            "Nina releases the training rooms at midday if the dates aren't confirmed.",
            "Without Liam's sign-off the 500 licences won't land before training starts.",
            "Dana may ask about Agent 365; keep it out of wave 2 scope for now.",
        ],
        "documents": [d for d in docs if d["ref"]],
        "before": [
            "Send Dana the champion list (the draft is in the Wave 2 folder).",
            "Nudge Liam about the licence approval.",
            "Pick three dates that fit Nina's room hold.",
        ],
    }


START_NOTES = [
    ("stand-up", "Quick one. Flag the Harbourside licence risk."),
    ("wave 2", "The one to prepare for. Dana wants the champion list and training dates."),
    ("kestrel", "Marco will ask for the shift-hours estimate: about 3 days including retest."),
    ("guest access", "Priya's findings: 212 stale guests across 38 teams."),
    ("blue ridge", "Tom needs the pricing review before this, by midday."),
    ("focus", "Use it for the Blue Ridge proposal edits."),
]
NEEDS_NOTES = [
    ("champion", "Send before 10:00 so it's settled in the meeting."),
    ("pricing", "Due by midday."),
    ("shift", "Jordan's figure: about 3 days including retest."),
    ("guest", "Read before the 13:00 findings meeting."),
    ("rates", "Ben needs this for the Kestrel renewal."),
    ("audit", "Grace's numbers feed the proposal."),
]


def _start(user: str) -> dict:
    refs = _refs(user)
    meetings, needs = {}, {}
    for ref, line in refs:
        low = line.lower()
        notes = START_NOTES if ref.startswith("m") else NEEDS_NOTES if ref.startswith("n") else []
        for word, note in notes:
            if word in low:
                (meetings if ref.startswith("m") else needs)[ref] = note
                break
    first = _ref(refs, "m", "wave 2")
    return {
        "headline": "Five meetings, three with clients. Prepare for Harbourside at 10:00 and get Tom his pricing review by midday.",
        "first": {"ref": first, "why": "Dana is waiting on the champion list and training dates, and the training rooms go at midday."} if first else None,
        "meetings": meetings,
        "needs_me": needs,
    }


def _wrap(user: str) -> dict:
    refs = _refs(user)
    return {
        "achieved": "Wave 2 is locked in: champions and training dates agreed, and Tom has his pricing review.",
        "headline": "A good day: the Harbourside plan moved and nothing urgent slipped.",
        "action": ["Send Marco the written estimate for the shift-hours fix."],
        "later": ["Book the Blue Ridge follow-up for next week."],
        "ignore": ["The All Company Brisbane office thread can wait."],
        "tomorrow": [{"ref": r, "why": "Still open and due soon."} for r, _ in refs if r.startswith("c")][:2],
    }


DANA_EMAIL = """Hi Dana,

Here's where we've landed for wave 2:

- Champions: 10 people, 6 from Clinical Support and 4 from Finance. The list is in the Wave 2 folder.
- Training: three 90-minute sessions next Tuesday, Wednesday and Thursday at 10:00. Nina, if you can hold the rooms for those, that would be great.
- Cowork: we'll demo it in session 2 so champions see it before anyone asks them about it.

I'll bring the details to the planning session at 10:00.

Thanks,
Alex"""

MARCO_REPLY = ("Hi Marco, Jordan has sized it: the shift-hours fix is about 3 days including retest. "
               "We can start Monday and have it with Aisha for UAT by Thursday, so Eastfield stays on track. "
               "I'll walk you through it at our 11:30 check-in.")


def _email(user: str) -> dict:
    title = _field(user, "Conversation:")
    say = _field(user, "What I want to say:")
    if "champion" in title.lower() or "wave 2" in title.lower():
        return {"subject": "Re: Wave 2 champions and training dates", "body": DANA_EMAIL}
    subject = re.sub(r"\s*\((mail|chat|teams|engage)[^)]*\)\s*$", "", title) or "Quick update"
    body = (f"Hi,\n\n{say or 'Thanks for this, here is a quick update.'}\n\n"
            "Let me know if anything here doesn't work for you.\n\nThanks,\nAlex")
    return {"subject": subject if subject.lower().startswith("re:") else f"Re: {subject}", "body": body}


def _teams(user: str) -> dict:
    low = user.lower()
    if "shift" in low or "marco" in low:
        return {"body": MARCO_REPLY}
    say = _field(user, "What I want to say:")
    return {"body": say or "Thanks, on it. I'll come back to you this afternoon."}


def _copilot_prompt(user: str) -> dict:
    task = _field(user, "Task:")
    asked = _field(user, "Asked by:")
    low = task.lower()
    if "champion" in low or "training" in low:
        return {"tool": "cowork",
                "why": "Cowork can pull the wave 1 usage and draft the list and dates in one go.",
                "prompt": ("I'm preparing wave 2 of the Microsoft 365 Copilot rollout at Harbourside Health. "
                           f"{asked or 'Dana Whitfield'} has asked for a champion list and training dates.\n\n"
                           "1. From the wave 1 adoption report in the Wave 2 folder, pick 10 champions: "
                           "6 from Clinical Support and 4 from Finance, favouring the most active users.\n"
                           "2. Propose three 90-minute training sessions next week (Tuesday to Thursday, "
                           "mornings), with Cowork demoed in session 2.\n"
                           "3. Draft a short email to Dana with the list as a table and the three dates, "
                           "asking Nina Patel to confirm the rooms before midday.")}
    if "pricing" in low:
        return {"tool": "chat", "why": "Chat can check the proposal against the pricing sheet and flag differences.",
                "prompt": ("Review the Blue Ridge intranet pricing for Tom by midday. Compare the proposal with the "
                           "pricing sheet and list the total for each phase. Check the rates against our standard "
                           "rate card if you can find it. Tell me what you couldn’t verify.")}
    return {"tool": "chat", "why": "Chat can draft this from the conversation.",
            "prompt": f"Help me with this task: {task}. Use the linked conversation for context and draft a reply I can send."}


def fake_complete_json(system: str, user: str, *args, **kwargs) -> dict:
    """Stand-in for saw.analyse.complete_json: canned answers keyed on the system prompt."""
    s = system or ""
    if "preparing" in s and "for a meeting" in s:
        return _prep(user)
    if "start the day" in s:
        return _start(user)
    if "wrap up the day" in s:
        return _wrap(user)
    if "You write Teams chat replies" in s:
        return _teams(user)
    if "You write emails" in s:
        return _email(user)
    if "You write prompts for Microsoft 365 Copilot" in s:
        return _copilot_prompt(user)
    if "Name this conversation" in s:
        low = user.lower()
        if "harbourside" in low:
            return {"title": "Where Harbourside is up to"}
        return {"title": "Quick question"}
    if "You check whether items" in s:
        return {"items": []}
    return {}


ASK_ANSWERS = {
    "harbourside": """**Harbourside is mid-way into wave 2 planning, and two things block it.**

- **Champions and training dates (with you).** Dana is waiting on your list of 10 champions (6 Clinical Support, 4 Finance) and three training dates. Nina is holding rooms until midday. See [Wave 2 champions and training dates](thread:{dana}).
- **500 extra licences (with Liam).** Procurement hasn't confirmed yet; the wave 1 numbers (78% weekly active, 4.1 hours saved per person each week) are in [Licences for wave 2](thread:{liam}).
- **Decided already:** Clinical Support and Finance go first; Cowork gets demoed in training session 2 ([Harbourside pilot team](thread:{pilot})).
- **Coming up:** wave 2 planning today at 10:00, then the steering group tomorrow.

Next step: send Dana the list and dates before 10:00, then nudge Liam after the meeting.""",
}


def fake_call_model(items, *args, **kwargs) -> dict:
    """Stand-in for saw.ask.call_model: one tool call, then a canned answer."""
    question = ""
    called = False
    for it in items or []:
        if isinstance(it, dict):
            if it.get("type") == "function_call_output":
                called = True
            if it.get("role") == "user":
                c = it.get("content")
                question = c if isinstance(c, str) else json.dumps(c)
    low = question.lower()
    if not called:
        args_ = {"name_or_id": PILOT} if "harbourside" in low else {"query": question[:60]}
        tool = "get_project" if "harbourside" in low else "search_conversations"
        return {"output": [{"type": "function_call", "name": tool, "arguments": json.dumps(args_), "call_id": "call_demo_1"}]}
    if "harbourside" in low:
        text = ASK_ANSWERS["harbourside"].format(dana=K_DANA, liam=K_LIAM, pilot=K_PILOT)
    else:
        text = ("Here's what I found in your recent work. The busiest threads this week are Harbourside wave 2, "
                "the Kestrel depot agent UAT and the Blue Ridge intranet proposal.")
    return {"output": [{"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": text}]}],
            "output_text": text}

# ---------------------------------------------------------------------------
# Thread keys the story hangs on (also used by serve.py / shoot.py / the canned Ask answer).
# ---------------------------------------------------------------------------
K_DANA = "mail:AAQkDemoHarbourside-champions"
K_LIAM = "mail:AAQkDemoHarbourside-licences"
K_DASH = "mail:AAQkDemoHarbourside-dashboard"
K_NINA = "mail:AAQkDemoHarbourside-rooms"
K_PILOT = "chat:19:harbourside-pilot_demo@thread.v2"
K_COMMS = "chat:19:wave2-comms_demo@thread.v2"
K_MARCO = "chat:19:alex-marco_demo@unq.gbl.spaces"
K_JORDAN = "chat:19:alex-jordan_demo@unq.gbl.spaces"
K_BEN = "chat:19:alex-ben_demo@unq.gbl.spaces"
K_AISHA = "mail:AAQkDemoKestrel-uat"
K_TOM = "mail:AAQkDemoBlueRidge-pricing"
K_GRACE = "mail:AAQkDemoBlueRidge-audit"
K_PRIYA = "mail:AAQkDemoGuest-findings"
K_RUTH = "mail:AAQkDemoPractice-forecast"
K_RETRO = "event:demo-harbourside-wave1-retro"
K_PLAN1 = "event:demo-harbourside-wave2-kickoff"
K_KCHECK = "event:demo-kestrel-checkin-last"
K_COFFEE = "chat:19:alex-dana_demo@unq.gbl.spaces"
E_WAVE2 = "demo-evt-wave2-planning"


class Builder:
    def __init__(self, s, clock: Clock, clients: dict, topics: dict):
        self.s, self.c, self.clients, self.topics = s, clock, clients, topics
        self.keys: set[str] = set()
        self.analysis: dict[str, dict] = {}
        self.n = 0

    def ids(self, topic: str | None, client: str | None, themes: list[str] | None):
        pid = self.topics[topic].id if topic else None
        cid = self.clients[client].id if client else (self.topics[topic].client_id if topic else None)
        tids = sorted(self.topics[t].id for t in themes or [])
        return pid, cid, tids

    def thread(self, key: str, title: str, msgs: list[tuple[datetime, str, str]], *, topic=None, client=None,
               themes=None, status="fyi", summary="", asks=(), mine=(), theirs=(), decisions=(),
               importance="normal", place=None, why=("topic",), to=None, attach=False) -> None:
        """msgs: (when, sender email, body). Writes Items; analysis is applied after rebuild_threads."""
        from saw.models import Item
        source = key.split(":", 1)[0]
        pid, cid, tids = self.ids(topic, client, themes)
        everyone: list[str] = []
        for _, e, _ in msgs:
            if e not in everyone:
                everyone.append(e)
        for e in to or []:
            if e not in everyone:
                everyone.append(e)
        if ME_EMAIL not in everyone and source != "engage":
            everyone.append(ME_EMAIL)
        parts = [person(e) for e in everyone]
        chat_id = key.split(":", 1)[1] if source == "chat" else None
        for i, (when, sender, body) in enumerate(sorted(msgs, key=lambda m: m[0])):
            self.n += 1
            mid = f"{_h(key)}{i:02d}"
            if source == "mail":
                item_id, url = f"mail:AAMkDemo{mid}", f"https://outlook.office365.com/owa/?ItemID=AAMkDemo{mid}&exvsurl=1&viewmodel=ReadMessageItem"
                meta = {"importance": "high" if importance == "high" and i == 0 else "normal",
                        "hasAttachments": attach and i == 0, "isRead": True}
                item_title = title if i == 0 else f"RE: {title}"
            elif source == "chat":
                msg_id = str(1700000000000 + self.n * 7919)
                item_id, url = f"chat:{chat_id}:{msg_id}", f"https://teams.microsoft.com/l/message/{chat_id}/{msg_id}?context=%7B%22contextType%22%3A%22chat%22%7D"
                meta, item_title = {"chatId": chat_id}, title
            else:
                tid = key.split(":", 1)[1]
                item_id, url = f"engage:{tid}{i:02d}", f"https://engage.cloud.microsoft.example/main/threads/{tid}"
                meta = {"place": place, "group_id": _h(place or ""), "thread_id": tid, "why": list(why),
                        "kind": "update" if i == 0 else "reply", "likes": max(0, 14 - 4 * i)}
                item_title = title
            self.s.add(Item(
                id=item_id, source=source, thread_key=key, title=item_title, sender_name=name_of(sender),
                sender_email=sender, from_me=sender == ME_EMAIL, participants=parts, ts=when, body=body,
                web_url=url, meta=meta, automated=False, project_id=pid, client_id=cid, theme_ids=tids))
        self.keys.add(key)
        self.analysis[key] = dict(status=status, summary=summary, asks=list(asks), mine=list(mine),
                                  theirs=list(theirs), decisions=list(decisions), importance=importance,
                                  topic=pid, client=cid)

    def recap(self, ev, summary: str, *, mine=(), theirs=(), decisions=(), status="fyi", body="") -> None:
        from saw.models import Item
        key = f"event:{ev.ical_uid}"
        self.s.add(Item(
            id=f"recap:{ev.ical_uid}", source="recap", thread_key=key, title=ev.subject,
            sender_name="Copilot meeting recap", sender_email=None, from_me=False,
            participants=[{"name": a["name"], "email": a["email"]} for a in ev.attendees or []],
            ts=ev.end, body=body or summary, web_url=ev.web_link, meta={"eventId": ev.id}, automated=False,
            project_id=ev.project_id, client_id=ev.client_id, theme_ids=[]))
        ev.recap_status = "done"
        self.keys.add(key)
        self.analysis[key] = dict(status=status, summary=summary, asks=[], mine=list(mine), theirs=list(theirs),
                                  decisions=list(decisions), importance="normal", topic=ev.project_id,
                                  client=ev.client_id)

    def finish(self) -> list:
        from saw.analyse import ANALYSIS_VERSION
        from saw.assign import rebuild_threads
        from saw.models import Thread
        self.s.flush()
        rebuild_threads(self.s, self.keys)
        self.s.flush()
        out = []
        for key, a in self.analysis.items():
            th = self.s.get(Thread, key)
            th.status = a["status"]
            th.summary = a["summary"]
            th.asks = a["asks"]
            th.my_commitments = a["mine"]
            th.their_commitments = a["theirs"]
            th.decisions = a["decisions"]
            th.importance = 5 if a["importance"] == "high" else 3  # integer on Postgres
            th.analysis_source = "llm"
            th.analysis_version = ANALYSIS_VERSION
            th.analysed_count = th.item_count
            th.analysed_at = th.last_ts + timedelta(minutes=12)
            if a["topic"]:
                th.project_id = a["topic"]
            if a["client"]:
                th.client_id = a["client"]
            out.append(th)
        self.s.flush()
        return out


def ask(text: str, who: str, due: date | None = None, copilot: str | None = None, minutes: int | None = None,
        focus: bool | None = None) -> dict:
    out = {"text": text, "from": name_of(who), "due": due.isoformat() if due else None, "copilot": copilot}
    if minutes is not None:  # the analysis's rough estimate (Schedule): 15 to 120 minutes, and whether it's focus work
        out.update(minutes=minutes, focus=bool(focus))
    return out


def mine(text: str, due: date | None = None, copilot: str | None = None) -> dict:
    return {"text": text, "due": due.isoformat() if due else None, "copilot": copilot}


def theirs(text: str, who: str, due: date | None = None) -> dict:
    return {"text": text, "who": name_of(who), "due": due.isoformat() if due else None}

def story_threads(b: Builder) -> None:
    """The threads today's story hangs on."""
    c = b.c
    d1, d2, d3, d4, d5 = (c.workday(n) for n in range(1, 6))
    today, soon = c.today, c.workday_ahead(2)
    dana, liam, nina = "dana.whitfield@harbourside.example", "liam.oconnor@harbourside.example", "nina.patel@harbourside.example"
    sam, mei, jordan, ben = ("sam.ellis@strantheavy.example", "mei.tanaka@strantheavy.example",
                             "jordan.lee@strantheavy.example", "ben.okafor@strantheavy.example")
    marco, aisha = "marco.rossi@kestrel.example", "aisha.khan@kestrel.example"
    tom, grace = "tom.becker@blueridge.example", "grace.liu@blueridge.example"
    priya, ruth = "priya.nair@strantheavy.example", "ruth.adams@strantheavy.example"
    hannah, owen = "hannah.cole@strantheavy.example", "owen.price@strantheavy.example"
    at = c.at

    b.thread(K_DANA, "Wave 2 champions and training dates", [
        (at(d1, 16, 40), dana, "Hi Alex,\n\nAhead of tomorrow's wave 2 planning, could you send me the champion list and "
                               "three training dates? I'd like to take both to the steering group on Thursday.\n\n"
                               "Nina is holding rooms for us.\n\nThanks,\nDana"),
        (at(d1, 17, 5), ME_EMAIL, "Thanks Dana, I'll have the list and dates to you before our 10:00 tomorrow.\n\nAlex"),
        (c.ago(minutes=35), dana, "Morning Alex, just checking we're still on for the list before 10. "
                                  "Nina can only hold the rooms until midday.\n\nDana"),
    ], topic=PILOT, status="waiting_on_me", importance="high", to=[nina],
        summary="Dana needs the champion list and three training dates before the 10:00 planning session; Nina is holding training rooms until midday.",
        asks=[ask("Send the champion list and three training dates", dana, today, "cowork", minutes=30)],
        mine=[mine("Send Dana the champion list and training dates before 10:00", today)],
        theirs=[theirs("Hold three training rooms until midday", nina, today)])

    b.thread(K_LIAM, "Licences for wave 2", [
        (at(d3, 11, 15), ME_EMAIL, "Hi Liam,\n\nAs discussed, wave 2 needs 500 more Microsoft 365 Copilot licences. "
                                   "Wave 1 numbers for the business case: 78% of users active each week, about 4.1 hours "
                                   "saved per person per week.\n\nCould you confirm by Friday?\n\nThanks,\nAlex"),
        (at(d2, 9, 50), liam, "Thanks Alex, it's with finance. I'll come back to you.\n\nLiam"),
        (at(d1, 9, 10), ME_EMAIL, "Hi Liam, any news on the 500 licences? Training starts next week.\n\nAlex"),
    ], topic=PILOT, status="waiting_on_others",
        summary="You asked Liam to approve 500 more Copilot licences for wave 2; it's with Harbourside finance and not confirmed yet.",
        theirs=[theirs("Confirm the extra 500 licences", liam, today)])

    b.thread(K_DASH, "Copilot adoption dashboard", [
        (at(d4, 15, 20), ME_EMAIL, f"Hi Dana,\n\nAs promised in the retro, here's the wave 1 adoption dashboard: "
                                   f"{HSP}/sites/DigitalWorkplace/Wave1-adoption\n\nHeadline: 78% weekly active, "
                                   "4.1 hours saved per person per week, Teams meeting recaps the most used feature.\n\nAlex"),
        (at(d4, 16, 2), dana, "Brilliant, thanks Alex. Sharing with the exec team this week.\n\nDana"),
    ], topic=PILOT, status="done", summary="You shared the wave 1 adoption dashboard with Dana; she's passing it to the exec team.")

    b.thread(K_NINA, "Training rooms for wave 2", [
        (at(d1, 11, 20), nina, "Hi Alex,\n\nI've provisionally booked Level 3 rooms A, B and C for Tuesday to Thursday "
                               "next week, 10:00 to 11:30. I can hold them until midday tomorrow.\n\nI've attached the "
                               "CoPilot champions training plan.docx from wave 1 for reference.\n\nNina"),
    ], topic=PILOT, status="fyi", attach=True,
        summary="Nina has provisionally booked three training rooms for next week and can hold them until midday today.",
        theirs=[theirs("Hold Level 3 rooms A, B and C until midday", nina, today)])

    b.thread(K_PILOT, "Harbourside pilot team", [
        (at(d2, 10, 5), sam, "Draft champion list is in the Wave 2 folder: 6 from Clinical Support, 4 from Finance."),
        (at(d2, 10, 21), dana, "Great. Let's do Clinical Support and Finance first, they're the keenest."),
        (at(d2, 10, 34), mei, "Agree. Can we demo Co-Work in session 2? People keep asking about it."),
        (at(d2, 10, 40), dana, "Yes, session 2 works."),
        (at(d1, 13, 12), ME_EMAIL, "Perfect. I'll confirm dates with Nina and send Dana the final list."),
        (c.ago(minutes=50), sam, "Morning! Are the rooms still on hold? Happy to run session 1 if that helps."),
    ], topic=PILOT, status="fyi",
        summary="The team agreed the wave 2 order and a Cowork demo in training session 2; Sam offered to run session 1.",
        decisions=["Clinical Support and Finance go first in wave 2",
                   "10 champions: 6 from Clinical Support, 4 from Finance",
                   "Demo Cowork in training session 2"],
        theirs=[theirs("Run training session 1", sam, None)])

    b.thread(K_COMMS, "Wave 2 comms", [
        (at(d3, 14, 2), mei, "I've started the wave 2 comms plan. Want to pair on it Thursday?"),
        (at(d3, 14, 9), sam, "Can we mention Agent365 in the 'what's next' bit?"),
        (at(d3, 14, 30), ME_EMAIL, "Let's keep Agent 365 out of wave 2 comms for now. Thursday works, Mei."),
        (at(d1, 16, 15), mei, "Fine by me. Draft by Friday?"),
    ], topic=PILOT, themes=[AGENT365], status="waiting_on_me",
        summary="Mei started the wave 2 comms plan and wants a draft from you by Friday; Agent 365 stays out of it for now.",
        asks=[ask("Draft the wave 2 comms plan with Mei by Friday", mei, soon, minutes=90, focus=True)],
        decisions=["Keep Agent 365 out of wave 2 comms"])

    # No date set, just "after the holidays" (or, outside November and December, "next month"): Schedule suggests one.
    when = "after the holidays" if c.today.month in (11, 12) else "next month"
    b.thread(K_COFFEE, "Dana Whitfield", [
        (c.ago(minutes=48), dana, "Thanks again for the retro, Alex. Really useful for the steering group."),
        (c.ago(minutes=44), ME_EMAIL, "Glad it helped! Thanks for making the time."),
        (c.ago(minutes=41), dana, f"Let's grab a coffee in Sydney {when}."),
    ], client="Harbourside Health", status="fyi",
        summary=f"Dana thanked you for the retro and suggested coffee in Sydney {when}; no date set.")

    b.thread(K_MARCO, "Marco Rossi", [
        (at(d1, 15, 30), marco, "Alex, Eastfield goes live in 3 weeks. Westgate supervisors say the agent ignores "
                                "shift-hours limits on split shifts."),
        (at(d1, 15, 48), ME_EMAIL, "Thanks Marco, we've reproduced it. Jordan is sizing the fix."),
        (c.ago(minutes=25), marco, "Can you send me an estimate for the shift-hours fix before our check-in? "
                                   "I need it for the Co Pilot steering pack."),
    ], topic=DEPOT, status="waiting_on_me", importance="high",
        summary="Marco wants an estimate for the shift-hours fix before the 11:30 check-in; Eastfield goes live in 3 weeks.",
        asks=[ask("Send an estimate for the shift-hours fix", marco, today, "chat", minutes=15)])

    b.thread(K_JORDAN, "Jordan Lee", [
        (at(d1, 17, 20), jordan, "Sized the shift-hours fix: about 3 days including retest. I can start Monday."),
        (at(d1, 17, 24), jordan, "Also, the Agent365 demo for Kestrel is ready for Wednesday."),
        (at(d1, 17, 41), ME_EMAIL, "Legend, thanks Jordan."),
    ], topic=DEPOT, themes=[AGENT365], status="fyi",
        summary="Jordan sized the shift-hours fix at about 3 days including retest and has the Agent 365 demo ready.",
        theirs=[theirs("Start the shift-hours fix on Monday", jordan, c.workday_ahead(3))])

    b.thread(K_AISHA, "Depot agent UAT: week 2 results", [
        (at(d2, 16, 5), aisha, "Hi Alex,\n\nUAT update: 41 of 44 test cases pass. The 3 failures are all shift-hours "
                               "on split shifts at Westgate. We'll retest once it's fixed.\n\nAisha"),
        (at(d2, 16, 40), ME_EMAIL, "Thanks Aisha, Jordan is sizing the fix. I'll let you know the retest date.\n\nAlex"),
    ], topic=DEPOT, status="fyi",
        summary="UAT: 41 of 44 cases pass; the 3 failures are shift-hours on split shifts. Retest after the fix.",
        mine=[mine("Tell Aisha the retest date")])

    b.thread(K_TOM, "Intranet proposal: pricing", [
        (at(d1, 14, 10), tom, "Alex,\n\nCan you review the pricing in the intranet proposal before I take it to our "
                              "exec on Thursday? I need it by midday tomorrow.\n\nTom"),
        (at(d1, 14, 30), ME_EMAIL, "Will do, Tom. You'll have it by midday.\n\nAlex"),
    ], topic=INTRANET, status="waiting_on_me", importance="high", attach=True,
        summary="Tom needs your review of the intranet proposal pricing by midday today, before his exec meeting on Thursday.",
        asks=[ask("Review the intranet proposal pricing by midday", tom, today, "chat", minutes=45, focus=True)],
        mine=[mine("Send Tom the pricing review by midday", today)])

    b.thread(K_GRACE, "Content audit results", [
        (at(d3, 10, 0), grace, "Hi Alex,\n\nThe audit's done: 4,180 pages across 23 Share-Point sites. About 60% "
                               "haven't been updated in two years.\n\nGrace"),
        (at(d3, 10, 45), ME_EMAIL, "Very useful, thanks Grace. I'll fold it into the proposal.\n\nAlex"),
    ], topic=INTRANET, status="fyi",
        summary="Grace's audit found 4,180 pages across 23 SharePoint sites, about 60% stale for two years.")

    b.thread(K_BEN, "Ben Okafor", [
        (at(d5, 11, 0), ben, "Can you send me day rates for the Kestrel renewal? Principal, senior and consultant."),
        (at(d4, 9, 30), ME_EMAIL, "Principal 1,850, Senior 1,450, Consultant 1,100 AUD a day, ex GST."),
        (at(d4, 9, 33), ben, "Perfect, thanks!"),
    ], client="Kestrel Logistics", status="fyi",
        summary="Ben asked for day rates for the Kestrel renewal and you sent them.",
        asks=[ask("Send day rates for the Kestrel renewal", ben, d3)])

    b.thread(K_PRIYA, "Guest access review: findings", [
        (at(d1, 16, 0), priya, "Hi Alex,\n\nFindings ahead of tomorrow's review:\n\n- 212 stale guests across 38 teams "
                               "(no sign-in for 90+ days)\n- 17 One-Drive folders shared with 'anyone' links\n\n"
                               "Proposal: remove stale guests in two batches and expire 'anyone' links after 30 days.\n\nPriya"),
    ], topic=GUESTS, status="waiting_on_me", attach=True,
        summary="Priya found 212 stale guests across 38 teams and 17 OneDrive folders with 'anyone' links; she proposes a two-batch clean-up.",
        asks=[ask("Read the findings before the 13:00 review", priya, today, minutes=30, focus=True)])

    b.thread(K_RUTH, "Practice forecast: next quarter", [
        (at(d2, 8, 45), ruth, "Hi Alex,\n\nCan you update your forecast for next quarter by Friday? Include Blue Ridge "
                              "if you think it's likely.\n\nRuth"),
    ], topic=PRACTICE, status="waiting_on_me",
        summary="Ruth wants your next-quarter forecast by Friday, including Blue Ridge if it's likely.",
        asks=[ask("Update next quarter's forecast", ruth, soon, minutes=60, focus=True)])

    # Viva Engage
    b.thread("engage:demo-champions-1", "Prompt of the week", [
        (at(d2, 9, 0), mei, "Prompt of the week: 'Summarise this thread and list who owes what by when.' Share yours below!"),
        (at(d2, 9, 40), sam, "Mine: 'Turn these meeting notes into a one-page update for the steering group.'"),
        (at(d1, 12, 5), owen, "Love this. More of these please."),
    ], place="Copilot Champions", why=("interest",), status="fyi",
        summary="Mei started a prompt-sharing thread; Sam added a steering-update prompt.")
    b.thread("engage:demo-ai-1", "Agent 365 early access", [
        (at(d3, 12, 0), owen, "Good news: we've been accepted into Agent 365 early access. Jordan will run a "
                              "lunch-and-learn next week."),
        (at(d3, 12, 30), jordan, "Slides coming. I'll show the Agent365 demo we built on the Kestrel depot scenario."),
        (at(d2, 8, 15), hannah, "Can we cover governance too? Guests and agents should follow the same rules."),
    ], place="AI at Strant Heavy", why=("topic", "people"), themes=[AGENT365], status="fyi",
        summary="Strant Heavy joined Agent 365 early access; Jordan will demo the Kestrel scenario and Hannah asked for governance.")
    b.thread("engage:demo-cyber-1", "Reusing the Harbourside guest playbook", [
        (at(d1, 10, 30), hannah, "@Alex Morgan could you share how Harbourside handled guest access in wave 1? "
                                 "We'd like to reuse it for our own review."),
    ], place="Cyber Security", why=("me",), topic=GUESTS, status="waiting_on_me",
        summary="Hannah asked you to share the Harbourside guest-access approach for the internal review.",
        asks=[ask("Share how Harbourside handled guest access", hannah, c.workday_ahead(1))])
    b.thread("engage:demo-allco-1", "Brisbane office opening", [
        (at(d3, 8, 30), owen, "Our Brisbane office opens on the 1st! Desks are bookable from Monday."),
        (at(d3, 9, 2), ruth, "Great news. The Modern Work team will be in on Wednesdays."),
    ], place="All Company", why=("people",), status="fyi",
        summary="The Brisbane office opens on the 1st; desks are bookable from Monday.")
    b.thread("engage:demo-mw-1", "Wins this month", [
        (at(d4, 15, 0), ruth, "Wins this month: Harbourside wave 1 (78% weekly active), Kestrel depot agent in UAT, "
                              "Blue Ridge proposal in progress. Great work everyone."),
        (at(d4, 15, 20), ME_EMAIL, "Thanks Ruth. Big shout-out to Sam and Mei on the Harbourside champions."),
    ], place="Modern Work practice", why=("people", "topic"), topic=PRACTICE, status="fyi",
        summary="Ruth shared the practice's wins this month, including Harbourside wave 1.")
    b.thread("engage:demo-champions-2", "Co-Work tips from the first week", [
        (c.ago(hours=1, minutes=10), sam, "First week with Co-Work: give it the folder, not the files, and ask for a plan "
                                          "before it starts. What's worked for you?"),
        (c.ago(minutes=50), mei, "Asking it to check its own work against the brief at the end. Saves a round of edits."),
    ], place="Copilot Champions", why=("interest", "people"), status="fyi",
        summary="Sam and Mei are swapping Cowork tips: hand it the folder, ask for a plan first, and have it check its work.")
    b.thread("engage:demo-ai-2", "Depot agent demo recording", [
        (at(d1, 16, 0), jordan, "Recording of the Kestrel depot agent demo is up (30 min). The shift-rules part starts at 12:40."),
        (at(d1, 16, 25), ruth, "Great demo. Worth showing Blue Ridge too."),
        (at(d1, 17, 2), ME_EMAIL, "Agreed, I'll mention it in Tom's proposal review."),
    ], place="AI at Strant Heavy", why=("topic", "people"), topic=DEPOT, status="fyi",
        summary="Jordan posted the depot agent demo recording; Ruth suggested showing it to Blue Ridge.")
    b.thread("engage:demo-cyber-2", "Phishing simulation results", [
        (at(d2, 10, 0), hannah, "November's phishing simulation: 4% clicked, down from 9%. Thanks for reporting the "
                                "suspicious ones. Next one is in January."),
    ], place="Cyber Security", why=("people",), status="fyi",
        summary="November's phishing test: 4% clicked, down from 9%.")
    b.thread("engage:demo-mw-2", "Who's going to the Copilot summit?", [
        (at(d2, 14, 30), ruth, "We have four passes for next month's Copilot summit in Sydney. Reply if you'd like one."),
        (at(d2, 14, 45), sam, "Yes please!"),
        (at(d2, 15, 10), jordan, "Keen, especially for the agents track."),
    ], place="Modern Work practice", why=("people",), topic=PRACTICE, status="fyi",
        summary="Ruth has four passes for the Copilot summit; Sam and Jordan want one.")

# Extra examples for serve.py --testing, grouped under one topic for filtering in Asked of me.
HANDOVER = "Eastfield handover"
HANDOVER_TOPIC = (HANDOVER, "engagement", "Kestrel Logistics", [HANDOVER],
                  "Weekend cover and induction for the new Eastfield depot.", False)
K_ROSTER = "mail:AAQkDemoKestrel-roster"


def testing_threads(b: Builder) -> None:
    from saw.models import File, FileShare, Item

    c = b.c
    previous, upcoming = c.workday(1), c.workday_ahead(1)
    aisha, marco, pete = "aisha.khan@kestrel.example", "marco.rossi@kestrel.example", "pete.walsh@kestrel.example"
    b.thread(K_ROSTER, "Eastfield weekend roster", [
        (c.at(previous, 9), aisha, "Hi Alex, could you confirm the supervisor list today? "
         "I've attached the weekend roster and the handover notes. Marco and Pete are copied in."),
        (c.at(previous, 11), ME_EMAIL, "I've checked the supervisor list against the depot directory. All names are current."),
        (c.ago(minutes=20), aisha, f"Thanks Alex. By {c.today:%d %B}, can you check the roster against the notes and "
         f"tell Marco who can cover any gaps? Please send Pete the final roster by {upcoming:%d %B}."),
    ], topic=HANDOVER, status="waiting_on_me", to=[marco, pete], attach=True,
        summary="The supervisor list is confirmed. Aisha needs the weekend cover checked before Pete gets the roster.",
        asks=[ask("Confirm the Eastfield supervisor list", aisha, previous),
              ask("Compare the Eastfield weekend roster with the handover notes and send Marco a list of shifts "
                  "without a supervisor, including who can cover each gap before the depot opens",
                  aisha, c.today, "chat", minutes=45, focus=True),
              ask("Send Pete the final Eastfield roster", aisha, upcoming)])

    # Mail attachments have distinct IDs but share the URL of the message they came with.
    first = b.s.query(Item).filter_by(thread_key=K_ROSTER).order_by(Item.ts).first()
    for name, size in [("Weekend roster.xlsx", 48_500), ("Handover notes.docx", 27_300)]:
        fid = f"demo-file-{_h(first.id + name)}"
        b.s.add(File(id=fid, source="mail", name=name, size=size, web_url=first.web_url, origin="shared",
                     modified_at=first.ts, modified_by=first.sender_name, modified_by_email=first.sender_email,
                     project_id=first.project_id, client_id=first.client_id, seen_at=c.now))
        b.s.add(FileShare(file_id=fid, item_id=first.id, thread_key=K_ROSTER, shared_by=first.sender_name,
                          shared_at=first.ts, how="attachment"))

    b.thread("mail:AAQkDemoKestrel-passes", "Eastfield visitor passes", [
        (c.at(c.workday(2), 14), pete, f"Alex, could you send the visitor numbers by {previous:%d %B} for the gate passes?"),
        (c.ago(minutes=32), pete, "The gatehouse is still waiting on those numbers. Can you chase them up?"),
    ], topic=HANDOVER, status="waiting_on_me", summary="Pete is waiting for a headcount to order gate passes.",
        asks=[ask("Send Pete the visitor numbers for Eastfield", pete, previous)])
    b.thread("chat:19:eastfield-induction_demo@thread.v2", "Eastfield induction", [
        (c.ago(minutes=41), marco, "Alex, when you get a chance, can you find a buddy for the new starters at Eastfield?"),
    ], topic=HANDOVER, status="waiting_on_me", summary="Marco wants a buddy for the new starters. No date set.",
        asks=[ask("Find a buddy for the new starters at Eastfield", marco)])


SVC = "service.desk@strantheavy.example"
PEOPLE[SVC] = ("Service Desk", "IT Service Desk", "IT", ORG, None)

# title, source, topic, client, sender, ask (or None), their message, my reply, summary
BACKGROUND = [
    ("Wave 1 survey results", "mail", PILOT, None, "nina.patel@harbourside.example", None,
     "Survey closed: 312 responses, 84% would recommend Copilot to a colleague.", "Great result, thanks Nina.",
     "Wave 1 survey: 312 responses, 84% would recommend Copilot."),
    ("Licence assignment groups", "mail", PILOT, None, "dana.whitfield@harbourside.example",
     "Confirm the security groups for wave 2 licence assignment",
     "Which security groups should we use to assign wave 2 licences?", "Use the two wave 2 groups we set up; I've sent the names.",
     "Agreed the security groups for wave 2 licence assignment."),
    ("Steering group pack", "mail", PILOT, None, "dana.whitfield@harbourside.example", "Send two slides on adoption for the steering pack",
     "Could you send two slides on adoption for the steering pack?", "Attached, two slides as asked.",
     "You sent Dana two adoption slides for the steering pack."),
    ("Champion FAQ draft", "chat", PILOT, None, "mei.tanaka@strantheavy.example", "Review the champion FAQ",
     "FAQ draft for champions is up, can you review?", "Reviewed, a few comments added. Looks great.",
     "You reviewed Mei's champion FAQ."),
    ("Copilot prompt library", "chat", PILOT, None, "sam.ellis@strantheavy.example", None,
     "Started a CoPilot prompt library for Harbourside finance.", "Nice, let's add the month-end ones.",
     "Sam started a prompt library for Harbourside finance."),
    ("Meeting recap policy", "mail", PILOT, None, "dana.whitfield@harbourside.example", "Check the recap retention settings",
     "Legal want to know how long meeting recaps are kept.", "Checked: they follow the meeting recording retention. Summary sent.",
     "You answered Harbourside legal's question on recap retention."),
    ("Westgate roster export", "mail", DEPOT, None, "pete.walsh@kestrel.example", "Send the roster export format",
     "What format do you need the roster export in?", "CSV with one row per shift; template attached.",
     "You sent Pete the roster export template."),
    ("Eastfield go-live checklist", "mail", DEPOT, None, "marco.rossi@kestrel.example", None,
     "Here's the Eastfield go-live checklist for review.", "Thanks Marco, two items added on supervisor training.",
     "You added supervisor training to the Eastfield checklist."),
    ("Agent test data refresh", "chat", DEPOT, None, "aisha.khan@kestrel.example", "Refresh the UAT test data",
     "Can you refresh the test data before week 2 of UAT?", "Done, refreshed from last month's rosters.",
     "You refreshed the UAT test data for Aisha."),
    ("Depot agent: Power Automate licensing", "chat", DEPOT, None, "jordan.lee@strantheavy.example", None,
     "Checked licensing for the depot flows; premium connectors are covered.", "Great, one less thing.",
     "Jordan confirmed the depot flows' licensing is covered."),
    ("Public holiday shift rules", "mail", DEPOT, None, "pete.walsh@kestrel.example", "Add public holiday rules to the agent",
     "The agent needs to know about public holiday penalty rates.", "Added to the backlog for the next sprint.",
     "Public holiday rules added to the depot agent backlog."),
    ("Discovery workshop notes", "mail", INTRANET, None, "grace.liu@blueridge.example", None,
     "Notes from the discovery workshop attached.", "Thanks Grace, really useful.",
     "Grace shared notes from the intranet discovery workshop."),
    ("Hosting and search options", "mail", INTRANET, None, "tom.becker@blueridge.example", "Compare search options for the intranet",
     "Can you compare our search options for the new intranet?", "Comparison attached; recommend SharePoint search with Copilot.",
     "You sent Tom a comparison of search options."),
    ("Proposal timeline", "chat", INTRANET, None, "ben.okafor@strantheavy.example", None,
     "Blue Ridge want the proposal by the 20th.", "Doable. Draft by the 15th.",
     "Ben shared the Blue Ridge deadline; draft due on the 15th."),
    ("Navigation card sort", "mail", INTRANET, None, "grace.liu@blueridge.example", None,
     "Card sort results: people look for 'Pay' and 'Leave' first.", "Makes sense, we'll lead with those.",
     "Grace's card sort put Pay and Leave at the top of navigation."),
    ("Timesheets reminder", "mail", PRACTICE, None, "ruth.adams@strantheavy.example", "Submit timesheets",
     "Reminder: timesheets due today.", "Done.", "Ruth's timesheet reminder; you submitted yours."),
    ("Pre-sales review: Blue Ridge", "mail", INTRANET, None, "ben.okafor@strantheavy.example", "Join the Blue Ridge pre-sales review",
     "Can you join the pre-sales review on Thursday?", "Yes, I'll be there.",
     "You agreed to join the Blue Ridge pre-sales review."),
    ("Brown bag: Copilot Studio tips", "chat", AGENT365, None, "jordan.lee@strantheavy.example", None,
     "Brown bag recording is up: Copilot Studio tips and the Agent 365 preview.", "Watched it, great session.",
     "Jordan shared the Copilot Studio brown bag recording."),
    ("Guest owner comms", "mail", GUESTS, None, "priya.nair@strantheavy.example", "Review the email to team owners",
     "Draft email to team owners about guest clean-up, can you review?", "Reviewed, softened the second paragraph.",
     "You reviewed Priya's email to team owners."),
    ("Laptop refresh", "mail", None, None, SVC, None,
     "Your laptop is due for refresh. Book a slot at the service desk.", "Booked for next Tuesday.",
     "Laptop refresh booked."),
    ("Fernhill data pipeline", "mail", DEPOT, None, "chris.dunn@fernhill.example", "Share the roster schema with Fernhill",
     "Could you share the roster schema so we can build the pipeline?", "Schema attached.",
     "You shared the roster schema with Chris at Fernhill."),
    ("Training budget", "mail", PRACTICE, None, "ruth.adams@strantheavy.example", None,
     "Training budget approved for the Copilot Studio course.", "Thanks Ruth!", "Your Copilot Studio course budget was approved."),
    ("Planning offsite", "mail", PRACTICE, None, "owen.price@strantheavy.example", None,
     "Planning offsite is on the 28th. Agenda to follow.", "Looking forward to it.", "The planning offsite is on the 28th."),
    ("Harbourside invoice query", "mail", PILOT, None, "liam.oconnor@harbourside.example", "Check the March invoice line items",
     "Two line items on the March invoice look doubled.", "You're right, corrected invoice sent.",
     "You fixed a doubled line on the Harbourside invoice."),
    ("Depot agent demo feedback", "chat", DEPOT, None, "marco.rossi@kestrel.example", None,
     "Supervisors loved the demo. One ask: show who changed a roster.", "Good idea, adding an audit trail.",
     "Marco's supervisors asked for an audit trail on roster changes."),
    ("Agent 365 licensing questions", "mail", AGENT365, None, "tom.becker@blueridge.example", "Explain Agent 365 licensing",
     "How would Agent 365 be licensed for us?", "Short summary sent; happy to go through it on a call.",
     "You explained Agent 365 licensing to Tom."),
]


def background_threads(b: Builder) -> list[tuple[str, datetime]]:
    """Six weeks of everyday traffic so lists, patterns and search have depth. Returns (key, my reply time)."""
    rng = random.Random(42)
    out = []
    for n, (title, source, topic, client, sender, ask_text, theirs_, reply, summary) in enumerate(BACKGROUND):
        back = 2 + (n * 29) // len(BACKGROUND) + rng.randint(0, 2)
        if n >= len(BACKGROUND) - 3:
            back += 35 + 4 * (n - len(BACKGROUND) + 3)  # a little older history, back past 90 days
        day = b.c.workday(back)
        h = rng.choice([8, 9, 10, 11, 13, 14, 15, 16])
        t1 = b.c.at(day, h, rng.randint(0, 50))
        late = rng.random() < 0.25
        t2 = b.c.at(day, rng.choice([19, 20, 21]), rng.randint(0, 50)) if late else t1 + timedelta(minutes=rng.randint(12, 140))
        if source == "chat":
            key = f"chat:19:demo-{_h(title)}@unq.gbl.spaces"
            ttl = name_of(sender) if "@strantheavy" in sender or rng.random() < 0.5 else title
        else:
            key, ttl = f"mail:AAQkDemo-{_h(title)}", title
        tclient = client or (b.topics[topic].client_id and next(
            k for k, v in b.clients.items() if v.id == b.topics[topic].client_id) if topic else None)
        themes = [AGENT365] if topic == AGENT365 or "Agent 365" in theirs_ else None
        b.thread(key, ttl, [(t1, sender, theirs_), (t2, ME_EMAIL, reply)],
                 topic=topic if topic != AGENT365 else None, client=tclient, themes=themes,
                 status="done" if ask_text else "fyi", summary=summary,
                 asks=[ask(ask_text, sender, day)] if ask_text else [])
        if ask_text:
            out.append((key, t2))
    return out

def _event(b: Builder, eid: str, subject: str, start: datetime, minutes: int, organiser: str, others: list[str], *,
           topic=None, client=None, response=None, location="Microsoft Teams Meeting", body="", personal=False,
           show_as="busy", online=True):
    from saw.models import Event
    pid, cid, _ = b.ids(topic, client, None)
    att = [{"name": name_of(e), "email": e, "response": "accepted" if e != organiser else "organizer", "type": "required"}
           for e in [organiser, *others] if e != ME_EMAIL or organiser == ME_EMAIL]
    if organiser != ME_EMAIL:
        att.append({"name": ME_NAME, "email": ME_EMAIL, "response": response or "accepted", "type": "required"})
    ev = Event(
        id=eid, ical_uid=eid, subject=subject, start=start, end=start + timedelta(minutes=minutes), all_day=False,
        cancelled=False, join_url=f"https://teams.microsoft.com/l/meetup-join/19%3ameeting_{_h(eid)}%40thread.v2/0" if online else None,
        organizer_name=name_of(organiser), organizer_email=organiser, attendees=[] if personal else att,
        location=None if personal else location, show_as=show_as,
        response="organizer" if organiser == ME_EMAIL else (response or "accepted"),
        web_link=f"https://outlook.office365.com/calendar/item/AAMkDemo{_h(eid)}", body_preview=body,
        personal=personal, project_id=pid, client_id=cid, recap_status=None, recap_attempts=0)
    b.s.add(ev)
    return ev


# subject, organiser, others, minutes, topic, client
PAST_MEETINGS = [
    ("Harbourside: weekly check-in", "dana.whitfield@harbourside.example", ["sam.ellis@strantheavy.example"], 30, PILOT, None),
    ("Kestrel: depot agent check-in", "marco.rossi@kestrel.example", ["aisha.khan@kestrel.example", "jordan.lee@strantheavy.example"], 30, DEPOT, None),
    ("Depot agent: sprint review", ME_EMAIL, ["jordan.lee@strantheavy.example", "aisha.khan@kestrel.example"], 60, DEPOT, None),
    ("Blue Ridge: discovery workshop", "tom.becker@blueridge.example", ["grace.liu@blueridge.example", "ben.okafor@strantheavy.example"], 90, INTRANET, None),
    ("Champions programme planning", "mei.tanaka@strantheavy.example", ["sam.ellis@strantheavy.example"], 45, PILOT, None),
    ("1:1 Ruth / Alex", "ruth.adams@strantheavy.example", [], 30, PRACTICE, None),
    ("Modern Work practice sync", "ruth.adams@strantheavy.example", ["sam.ellis@strantheavy.example", "mei.tanaka@strantheavy.example", "jordan.lee@strantheavy.example"], 60, PRACTICE, None),
    ("Pre-sales: Blue Ridge pricing", "ben.okafor@strantheavy.example", [], 30, INTRANET, None),
    ("Guest access review: kick-off", "priya.nair@strantheavy.example", ["hannah.cole@strantheavy.example"], 30, GUESTS, None),
    ("Agent 365 brown bag", "jordan.lee@strantheavy.example", ["sam.ellis@strantheavy.example", "owen.price@strantheavy.example"], 45, None, None),
    ("Fernhill: roster data pipeline", "chris.dunn@fernhill.example", ["jordan.lee@strantheavy.example"], 30, DEPOT, None),
    ("Harbourside: licence planning", ME_EMAIL, ["liam.oconnor@harbourside.example", "dana.whitfield@harbourside.example"], 30, PILOT, None),
]


def events(b: Builder) -> dict:
    c = b.c
    rng = random.Random(7)
    at = c.at
    team = ["sam.ellis@strantheavy.example", "mei.tanaka@strantheavy.example", "jordan.lee@strantheavy.example"]
    ruth, dana = "ruth.adams@strantheavy.example", "dana.whitfield@harbourside.example"
    today = {}
    today["standup"] = _event(b, "demo-evt-standup-today", "Delivery stand-up", at(0, 9), 15, ruth, team, topic=PRACTICE)
    today["wave2"] = _event(
        b, E_WAVE2, "Harbourside: wave 2 planning", at(0, 10), 60, dana,
        ["liam.oconnor@harbourside.example", "nina.patel@harbourside.example", "sam.ellis@strantheavy.example"],
        topic=PILOT, body="Agenda: 1. Champion list 2. Training dates 3. 500 extra licences 4. Comms and steering group")
    today["kestrel"] = _event(
        b, "demo-evt-kestrel-today", "Kestrel: depot agent check-in", at(0, 11, 30), 30, "marco.rossi@kestrel.example",
        ["aisha.khan@kestrel.example", "pete.walsh@kestrel.example", "jordan.lee@strantheavy.example"], topic=DEPOT,
        body="Shift-hours fix estimate, UAT status, Eastfield go-live")
    today["lunch"] = _event(b, "demo-evt-lunch-today", "Lunch", at(0, 12, 15), 45, ME_EMAIL, [], personal=True, online=False)
    today["guests"] = _event(
        b, "demo-evt-guests-today", "Guest access review: findings", at(0, 13), 45, "priya.nair@strantheavy.example",
        ["hannah.cole@strantheavy.example"], topic=GUESTS, body="Walk through the stale guest findings and agree the clean-up.")
    today["blueridge"] = _event(
        b, "demo-evt-blueridge-today", "Blue Ridge: intranet proposal review", at(0, 15), 60, ME_EMAIL,
        ["tom.becker@blueridge.example", "grace.liu@blueridge.example", "ben.okafor@strantheavy.example"], topic=INTRANET)

    ahead = [
        (1, 10, 0, "Harbourside: wave 2 steering group", dana, ["liam.oconnor@harbourside.example"], 60, PILOT),
        (1, 14, 0, "1:1 Ruth / Alex", ruth, [], 30, PRACTICE),
        (2, 11, 0, "Kestrel: Agent 365 demo", ME_EMAIL, ["marco.rossi@kestrel.example", "jordan.lee@strantheavy.example"], 45, DEPOT),
        (2, 15, 0, "Modern Work practice sync", ruth, team, 60, PRACTICE),
        (3, 10, 0, "Blue Ridge: proposal follow-up", "tom.becker@blueridge.example", ["ben.okafor@strantheavy.example"], 30, INTRANET),
        (3, 12, 30, "Agent 365 lunch-and-learn", "jordan.lee@strantheavy.example", team[:2], 60, None),
        (4, 9, 30, "Harbourside: champions training 1", "sam.ellis@strantheavy.example", ["nina.patel@harbourside.example", dana], 90, PILOT),
        (5, 9, 0, "Delivery stand-up", ruth, team, 15, PRACTICE),
    ]
    for n, (d, h, m, subj, org, others, mins, topic) in enumerate(ahead):
        _event(b, f"demo-evt-ahead-{n}", subj, at(c.workday_ahead(d), h, m), mins, org, others, topic=topic)

    # Six weeks of past meetings, for Work patterns and the calendar context.
    for back in range(1, 31):
        day = c.workday(back)
        _event(b, f"demo-evt-standup-{back}", "Delivery stand-up", at(day, 9), 15, ruth, team, topic=PRACTICE)
        slots = rng.sample([10, 11, 13, 14, 15, 16], rng.randint(2, 4))
        for k, h in enumerate(sorted(slots)):
            subj, org, others, mins, topic, client = rng.choice(PAST_MEETINGS)
            r = rng.random()
            response = "accepted" if r < 0.7 else "tentativelyAccepted" if r < 0.82 else "notResponded" if r < 0.9 else "declined"
            _event(b, f"demo-evt-past-{back}-{k}", subj, at(day, h, rng.choice([0, 0, 30])), mins, org, others,
                   topic=topic, client=client, response=response)
        if rng.random() < 0.3:
            _event(b, f"demo-evt-gym-{back}", "Gym", at(day, 7, 0), 60, ME_EMAIL, [], personal=True, online=False)

    harbour = ["dana.whitfield@harbourside.example", "sam.ellis@strantheavy.example", "mei.tanaka@strantheavy.example",
               "nina.patel@harbourside.example"]
    retro = _event(b, K_RETRO.split(":", 1)[1], "Harbourside: wave 1 retro", at(c.workday(5), 14), 60, dana, harbour[1:], topic=PILOT)
    plan1 = _event(b, K_PLAN1.split(":", 1)[1], "Harbourside: wave 2 planning", at(c.workday(10), 10), 60, dana,
                   ["liam.oconnor@harbourside.example", "sam.ellis@strantheavy.example"], topic=PILOT)
    kcheck = _event(b, K_KCHECK.split(":", 1)[1], "Kestrel: depot agent check-in", at(c.workday(5), 11, 30), 30,
                    "marco.rossi@kestrel.example", ["aisha.khan@kestrel.example", "jordan.lee@strantheavy.example"], topic=DEPOT)
    b.s.flush()
    b.recap(retro, "Wave 1 retro: 78% weekly active and 4.1 hours saved per person; meeting recaps were the favourite feature. "
                   "Wave 2 should start with the keenest teams and lean on champions.",
            mine=[mine("Share the wave 1 adoption dashboard with Dana", c.workday(3)),
                  mine("Draft the wave 2 comms plan with Mei", c.workday_ahead(2))],
            theirs=[theirs("Nominate champions from Clinical Support and Finance", "dana.whitfield@harbourside.example", c.workday(2))],
            decisions=["Wave 2 starts with the keenest teams", "Champions get early access to Cowork"])
    b.recap(plan1, "First wave 2 planning session: scope agreed at 500 more licences, with training in small groups "
                   "and a champion per 50 users.",
            decisions=["Wave 2 is 500 more licences", "One champion per 50 users"],
            theirs=[theirs("Start the licence approval", "liam.oconnor@harbourside.example", c.workday(4))])
    b.recap(kcheck, "Kestrel check-in: UAT underway, split-shift rules need work, Eastfield go-live on track.",
            mine=[mine("Get an estimate for the shift-hours fix", c.workday(1))])
    return today

FILES = [
    # name, source, url, topic, location, by, days back, origin, shared in thread
    ("Wave 2 rollout plan.docx", "sharepoint", f"{SP}/sites/ClientWork/Shared Documents/Harbourside/Wave 2/Wave 2 rollout plan.docx",
     PILOT, "ClientWork/Harbourside/Wave 2", "dana.whitfield@harbourside.example", 1, "shared", K_PILOT),
    ("Wave 2 champion list.xlsx", "sharepoint", f"{SP}/sites/ClientWork/Shared Documents/Harbourside/Wave 2/Wave 2 champion list.xlsx",
     PILOT, "ClientWork/Harbourside/Wave 2", "sam.ellis@strantheavy.example", 2, "shared", K_PILOT),
    ("Wave 1 adoption dashboard.pbix", "sharepoint", f"{HSP}/sites/DigitalWorkplace/Shared Documents/Wave1-adoption.pbix",
     PILOT, "DigitalWorkplace/Reports", ME_EMAIL, 4, "shared", K_DASH),
    ("CoPilot champions training plan.docx", "mail", f"{SP}/sites/ClientWork/Shared Documents/Harbourside/Wave 1/Champions training plan.docx",
     PILOT, "ClientWork/Harbourside/Wave 1", "nina.patel@harbourside.example", 1, "shared", K_NINA),
    ("Wave 2 comms plan (draft).docx", "onedrive", f"{OD}/Harbourside/Wave 2 comms plan (draft).docx",
     PILOT, "Documents/Harbourside", ME_EMAIL, 3, "search", None),
    ("Steering group update.pptx", "sharepoint", f"{SP}/sites/ClientWork/Shared Documents/Harbourside/Steering/Steering group update.pptx",
     PILOT, "ClientWork/Harbourside/Steering", ME_EMAIL, 6, "folder", None),
    ("Depot agent: shift rules.xlsx", "sharepoint", f"{SP}/sites/ClientWork/Shared Documents/Kestrel/Depot agent/Shift rules.xlsx",
     DEPOT, "ClientWork/Kestrel/Depot agent", "jordan.lee@strantheavy.example", 1, "shared", K_JORDAN),
    ("UAT test log - week 2.xlsx", "sharepoint", f"{SP}/sites/ClientWork/Shared Documents/Kestrel/UAT/UAT test log - week 2.xlsx",
     DEPOT, "ClientWork/Kestrel/UAT", "aisha.khan@kestrel.example", 2, "shared", K_AISHA),
    ("Eastfield go-live checklist.docx", "sharepoint", f"{SP}/sites/ClientWork/Shared Documents/Kestrel/Eastfield go-live checklist.docx",
     DEPOT, "ClientWork/Kestrel", "marco.rossi@kestrel.example", 8, "folder", None),
    ("Agent 365 demo script.docx", "onedrive", f"{OD}/Kestrel/Agent 365 demo script.docx",
     DEPOT, "Documents/Kestrel", "jordan.lee@strantheavy.example", 1, "search", None),
    ("Intranet proposal v3.docx", "sharepoint", f"{SP}/sites/Sales/Shared Documents/Blue Ridge/Intranet proposal v3.docx",
     INTRANET, "Sales/Blue Ridge", ME_EMAIL, 1, "shared", K_TOM),
    ("Intranet pricing.xlsx", "sharepoint", f"{SP}/sites/Sales/Shared Documents/Blue Ridge/Intranet pricing.xlsx",
     INTRANET, "Sales/Blue Ridge", "ben.okafor@strantheavy.example", 1, "shared", K_TOM),
    ("Content audit.xlsx", "mail", f"{SP}/sites/Sales/Shared Documents/Blue Ridge/Content audit.xlsx",
     INTRANET, "Sales/Blue Ridge", "grace.liu@blueridge.example", 3, "shared", K_GRACE),
    ("Guest access findings.pptx", "mail", f"{SP}/sites/CyberSecurity/Shared Documents/Reviews/Guest access findings.pptx",
     GUESTS, "CyberSecurity/Reviews", "priya.nair@strantheavy.example", 1, "shared", K_PRIYA),
    ("Stale guests export.csv", "sharepoint", f"{SP}/sites/CyberSecurity/Shared Documents/Reviews/Stale guests export.csv",
     GUESTS, "CyberSecurity/Reviews", "priya.nair@strantheavy.example", 2, "folder", None),
    ("Next quarter forecast.xlsx", "onedrive", f"{OD}/Practice/Next quarter forecast.xlsx",
     PRACTICE, "Documents/Practice", ME_EMAIL, 5, "search", None),
    ("Modern Work rate card.pdf", "sharepoint", f"{SP}/sites/ModernWork/Shared Documents/Rate card.pdf",
     PRACTICE, "ModernWork/Commercial", "ruth.adams@strantheavy.example", 12, "folder", None),
    ("Copilot prompt library.docx", "sharepoint", f"{SP}/sites/ClientWork/Shared Documents/Harbourside/Prompt library.docx",
     PILOT, "ClientWork/Harbourside", "sam.ellis@strantheavy.example", 9, "folder", None),
]


def files(b: Builder) -> None:
    from saw.models import File, FileShare, Item
    c = b.c
    for n, (name, source, url, topic, loc, by, back, origin, key) in enumerate(FILES):
        pid, cid, _ = b.ids(topic, None, None)
        fid = f"demo-file-{_h(url)}"
        when = c.at(c.workday(back), 9 + n % 8, 15)
        b.s.add(File(id=fid, source=source, name=name, web_url=url, is_folder=False, modified_at=when,
                     modified_by=name_of(by), modified_by_email=by, created_by=name_of(by), project_id=pid,
                     client_id=cid, origin=origin, folder_path="/" + loc, size=48_000 + n * 21_731, seen_at=c.now,
                     location=loc, located_at=c.now, topic_locked=False))
        if key:
            first = b.s.query(Item).filter(Item.thread_key == key).order_by(Item.ts).first()
            if first:
                b.s.add(FileShare(file_id=fid, item_id=first.id, thread_key=key, shared_by=first.sender_name,
                                  from_me=first.from_me, shared_at=first.ts,
                                  how="teams" if key.startswith("chat:") else "attachment" if source == "mail" else "link"))


def tasks(b: Builder) -> None:
    from saw.models import Task
    c = b.c
    rows = [
        ("planner", "Send champion list to Dana", "Harbourside wave 2", c.today, "urgent", "in_progress", PILOT),
        ("planner", "Book training sessions with Nina", "Harbourside wave 2", c.today, "important", "open", PILOT),
        ("planner", "Wave 2 comms plan", "Harbourside wave 2", c.workday_ahead(2), "normal", "open", PILOT),
        ("planner", "Steering group one-pager", "Harbourside wave 2", c.workday_ahead(1), "important", "open", PILOT),
        ("planner", "Shift-hours fix: estimate and plan", "Kestrel depot agent", c.today, "urgent", "open", DEPOT),
        ("planner", "Retest split shifts with Aisha", "Kestrel depot agent", c.workday_ahead(5), "normal", "open", DEPOT),
        ("planner", "Eastfield supervisor training", "Kestrel depot agent", c.workday_ahead(8), "normal", "open", DEPOT),
        ("todo", "Review Blue Ridge pricing", "Tasks", c.today, "important", "open", INTRANET),
        ("todo", "Read Priya's guest findings", "Tasks", c.today, "normal", "open", GUESTS),
        ("todo", "Update next quarter forecast", "Tasks", c.workday_ahead(2), "normal", "open", PRACTICE),
        ("todo", "Book Brisbane desk for Wednesday", "Tasks", c.workday_ahead(3), "low", "open", None),
        ("todo", "Share Harbourside guest playbook with Hannah", "Tasks", c.workday_ahead(1), "normal", "open", GUESTS),
        ("planner", "Wave 1 adoption dashboard", "Harbourside wave 2", c.workday(4), "normal", "completed", PILOT),
        ("todo", "Send day rates to Ben", "Tasks", c.workday(4), "normal", "completed", None),
    ]
    for n, (src, title, container, due, prio, status, topic) in enumerate(rows):
        pid, cid, _ = b.ids(topic, None, None)
        tid = f"{src}:demo{n:03d}"
        url = (f"https://planner.cloud.microsoft.example/webui/plan/demo/task/{n}" if src == "planner"
               else f"https://to-do.office.example/tasks/id/demo{n}/details")
        b.s.add(Task(id=tid, source=src, title=title, container=container, container_id=_h(container),
                     notes=None, status=status, percent_complete=100 if status == "completed" else 50 if status == "in_progress" else 0,
                     priority=prio, due_at=c.at(due, 17), created_at=c.ago(days=6 + n),
                     completed_at=c.at(due, 15) if status == "completed" else None, web_url=url, project_id=pid,
                     client_id=cid, seen_at=c.now))


def notes(b: Builder) -> None:
    from saw.models import Note
    c = b.c
    rows = [
        ("Harbourside", "Wave 2 planning: questions for Dana", PILOT, 1,
         "Champion list: 6 Clinical Support, 4 Finance. Training dates: Tue-Thu next week. Who signs off the 500 licences? "
         "Steering group pack: one page."),
        ("Harbourside", "Wave 1 retro notes", PILOT, 5,
         "78% weekly active. 4.1 hours saved per person per week. Meeting recaps most loved. Start wave 2 with keen teams."),
        ("Kestrel", "Depot agent: split shift rules", DEPOT, 2,
         "Split shifts must respect the 10-hour span. Westgate uses two 4-hour blocks. Retest the 3 failing UAT cases."),
        ("Kestrel", "Eastfield rollout risks", DEPOT, 7, "Supervisor training, roster export format, public holiday rates."),
        ("Blue Ridge", "Intranet proposal outline", INTRANET, 3,
         "Phase 1 content clean-up (4,180 pages), phase 2 new navigation (Pay and Leave first), phase 3 Copilot-ready search."),
        ("Practice", "1:1 with Ruth", PRACTICE, 6, "Forecast, Blue Ridge likelihood, Copilot Studio course."),
        ("Practice", "Guest access review prep", GUESTS, 1, "212 stale guests, 38 teams, 17 'anyone' links. Two batches."),
    ]
    for n, (section, title, topic, back, text) in enumerate(rows):
        pid, cid, _ = b.ids(topic, None, None)
        when = c.at(c.workday(back), 8, 30 + n)
        b.s.add(Note(id=f"demo-note-{n}", notebook="Alex @ Strant Heavy", section=section, title=title, text=text,
                     web_url=f"https://strantheavy-my.sharepoint.example/personal/alex_morgan/Notebooks/Alex/{section}/{n}",
                     created_at=when - timedelta(days=2), modified_at=when, content_at=when, project_id=pid,
                     client_id=cid, seen_at=c.now))


def browsing(b: Builder) -> None:
    from saw.models import BrowseDay, BrowsePage
    c = b.c
    rng = random.Random(11)
    pages = [(f[2], f[0], f[3]) for f in FILES[:10]]
    for url, title, topic in pages:
        pid, cid, _ = b.ids(topic, None, None)
        b.s.add(BrowsePage(id=hashlib.sha1(url.encode()).hexdigest(), key=url.lower(), url=url, title=title, name=title,
                           domain=url.split("/")[2], kind="doc", profile="Work", first_seen=c.ago(days=12),
                           last_seen=c.ago(hours=rng.randint(2, 40)), visits=rng.randint(2, 14),
                           seconds=rng.randint(300, 4000), project_id=pid, client_id=cid, matched=True))
    for back in range(0, 30):
        day = c.workday(back)
        for dom, base in (("strantheavy.sharepoint.example", 30), ("outlook.office365.com", 50),
                          ("teams.microsoft.com", 40), ("copilot.cloud.microsoft", 15), ("harbourside.sharepoint.example", 8)):
            b.s.add(BrowseDay(day=day, domain=dom, visits=base + rng.randint(0, 20),
                              seconds=(base + rng.randint(0, 20)) * 45))


def copilot(b: Builder) -> None:
    from saw.copilot_sessions import ingest
    c = b.c

    def ms(t: datetime) -> str:
        return t.strftime("%Y-%m-%dT%H:%M:%S.000Z")
    chats = [
        ("Summarise Harbourside wave 1 results", 0.3, None),
        ("Day rates for the Kestrel renewal", 4, None),
        ("Compare SharePoint search options for Blue Ridge", 6, None),
        ("Agent 365 licensing in plain English", 3, "/agents/researcher"),
        ("Draft steering group one-pager", 1, None),
        ("Split-shift rules: edge cases", 2, "/agents/analyst"),
        ("Guest access clean-up email to team owners", 5, None),
        ("Market scan: intranet platforms for energy companies", 9, "/agents/researcher"),
    ]
    rows = []
    for n, (title, days, path) in enumerate(chats):
        t = c.ago(days=days, minutes=n * 13)
        row = {"conversationId": f"demo-chat-{n:02d}-{_h(title)}", "chatName": title, "createTimeUtc": ms(t - timedelta(minutes=20)),
               "updateTimeUtc": ms(t)}
        if path:
            row["path"] = f"{path}/conversation/demo-chat-{n:02d}"
        rows.append(row)
    ingest(b.s, {"kind": "chat", "chats": rows}, now=c.now)
    tasks_ = [
        ("Build the wave 2 champion list from wave 1 usage", "Picked 10 champions (6 Clinical Support, 4 Finance) from the "
         "most active wave 1 users and drafted an email to Dana.", "Completed", "Harbourside wave 2", 0.2),
        ("Turn Grace's content audit into a phased plan", "Grouped 4,180 pages into three phases and drafted the proposal "
         "section with effort estimates.", "Completed", "Blue Ridge intranet", 3),
        ("Prepare the guest clean-up batches", "Split 212 stale guests into two batches by team owner and drafted owner emails.",
         "Waiting for input", "Guest access review", 1),
        ("Kestrel Agent 365 demo storyboard", "Outlined a 15-minute demo on the depot rostering scenario.",
         "In progress", "Kestrel depot agent", 0.1),
    ]
    ingest(b.s, {"kind": "cowork", "tasks": [
        {"taskId": f"demo-task-{n}", "title": t, "progressSummary": p, "state": st, "parentName": proj,
         "createdAt": ms(c.ago(days=d + 0.1)), "lastActivity": ms(c.ago(days=d))}
        for n, (t, p, st, proj, d) in enumerate(tasks_)]}, now=c.now)

class FakeMcp:
    """Stands in for the Logic App connector client: drafts and posts 'succeed', reads fail softly."""

    mailbox = None  # optional Outlook fixtures shared with the Graph stand-in

    def __init__(self, *args, **kwargs):
        self.calls = 0
        self.n = 0

    def draft(self, tool: str, args: dict) -> dict:
        self.n += 1
        return {"webLink": f"https://outlook.office365.com/mail/drafts/id/AAMkDemoDraft{self.n:04d}"}

    def post_chat(self, chat: str, html: str) -> dict:
        self.n += 1
        return {"messageId": str(1790000000000 + self.n)}

    def unpost_chat(self, *args, **kwargs) -> dict:
        return {}

    # Blocks booked in this demo session (the class's, as the app makes a new client per request), and deleted ones.
    events: dict[str, dict] = {}
    deleted: set[str] = set()

    def call(self, server: str = "", tool: str = "", args: dict | None = None, *rest, **kwargs):
        from saw.mcp import McpError
        if self.mailbox:
            from saw.schedule import _event_time
            from saw.text import iso_z, parse_dt

            self.calls += 1
            if tool == "GetMyDetails":
                return self.mailbox.profile
            if tool == "SearchMessagesQueryParameters":
                return {"value": self.mailbox.messages}
            if tool == "GetAttachments":
                return {"data": self.mailbox.attachments}
            if tool == "ListCalendarView":
                rows = []
                for e in self.mailbox.events:
                    start, end = _event_time(e["start"]), _event_time(e["end"])
                    if start < parse_dt(args["endDateTime"]) and end > parse_dt(args["startDateTime"]):
                        rows.append({**e, "start": {"dateTime": iso_z(start)}, "end": {"dateTime": iso_z(end)}})
                return {"value": rows + list(FakeMcp.events.values())}
        if server == "calendar" and tool == "ListCalendarView":  # Book's live check: only what was booked here
            return {"value": list(FakeMcp.events.values())}
        raise McpError("Demo mode: no Microsoft 365 connection.")

    def free_busy(self, emails: list[str], start: str, end: str, interval: int = 15) -> dict:
        """Colleagues' free/busy, made up from the demo world: busy in their meetings with me, and in a few of their own."""
        from zoneinfo import ZoneInfo

        from saw.config import settings
        from saw.db import SessionLocal
        from saw.models import Event
        from saw.text import aware, parse_dt
        tz = ZoneInfo(settings.timezone)
        lo, hi = parse_dt(start), parse_dt(end)
        step = timedelta(minutes=interval)
        c = Clock(datetime.now(UTC), tz)
        own = {"mei.tanaka@strantheavy.example": [(c.at(c.workday_ahead(1), 8, 30), c.at(c.workday_ahead(1), 10))],
               "sam.ellis@strantheavy.example": [(c.at(c.workday_ahead(1), 13), c.at(c.workday_ahead(1), 15))]}
        with SessionLocal() as s:
            events = s.query(Event).filter(Event.start < hi, Event.end > lo, Event.cancelled.is_(False)).all()
        rows = []
        for email in emails:
            busy = own.get(email, []) + [(aware(e.start), aware(e.end)) for e in events
                                         if any((a or {}).get("email") == email for a in e.attendees or [])]
            view = "".join("2" if any(a <= lo + i * step < z for a, z in busy) else "0"
                           for i in range(int((hi - lo) / step)))
            rows.append({"scheduleId": email, "availabilityView": view, "scheduleItems": [],
                         "workingHours": {"daysOfWeek": ["monday", "tuesday", "wednesday", "thursday", "friday"],
                                          "startTime": "08:30:00.0000000", "endTime": "17:30:00.0000000",
                                          "timeZone": {"name": settings.timezone}}})
        return {"value": rows}

    def block_event(self, subject: str, start: str, end: str, body_html: str = "", transaction_id: str | None = None) -> dict:
        self.n += 1
        eid = f"AAMkDemoBlock{len(FakeMcp.events) + 1:04d}"
        FakeMcp.events[eid] = {
            "id": eid, "subject": subject, "showAs": "busy", "attendees": [], "isOnlineMeeting": False,
            "transactionId": transaction_id, "webLink": f"https://outlook.office365.com/calendar/item/{eid}",
            "start": {"dateTime": start.rstrip("Z"), "timeZone": "UTC"}, "end": {"dateTime": end.rstrip("Z"), "timeZone": "UTC"}}
        return FakeMcp.events[eid]

    def block_dedupes(self) -> bool:
        return True

    def get_event(self, event_id: str) -> dict:
        from saw.mcp import McpToolError
        if event_id in FakeMcp.deleted:
            raise McpToolError("calendar.getEvent: ErrorItemNotFound")
        if event_id == "AAMkDemoBlockRetest":  # the block seeded in the demo world
            from saw.db import SessionLocal
            from saw.schedule import ScheduledItem
            with SessionLocal() as s:
                r = s.query(ScheduledItem).filter(ScheduledItem.event_id == event_id).first()
                if r is not None:
                    from saw.text import aware, iso_z
                    return {"id": event_id, "subject": r.event_title, "attendees": [],
                            "start": {"dateTime": iso_z(aware(r.start_at)).rstrip("Z"), "timeZone": "UTC"},
                            "end": {"dateTime": iso_z(aware(r.end_at)).rstrip("Z"), "timeZone": "UTC"}}
        if event_id not in FakeMcp.events:
            raise McpToolError("calendar.getEvent: ErrorItemNotFound")
        return FakeMcp.events[event_id]

    def unblock_event(self, event_id: str) -> dict:
        FakeMcp.events.pop(event_id, None)
        FakeMcp.deleted.add(event_id)
        return {}

    def close(self) -> None:
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def people_states(b: Builder) -> None:
    from saw import manager, org
    from saw.state import set_state
    c = b.c
    set_state(b.s, "me", {"id": "00000000-demo-4a1e-9000-000000000001", "email": ME_EMAIL, "name": ME_NAME,
                          "given": "Alex", "title": "Principal Consultant", "fetched": c.now.isoformat()})
    profiles = {}
    for email, (name, title, dept, company, mgr) in PEOPLE.items():
        profiles[email] = {"displayName": name, "jobTitle": title, "department": dept, "companyName": company,
                           "officeLocation": "Sydney" if company == ORG else None, "city": "Sydney" if company == ORG else None,
                           "country": "Australia", "manager": name_of(mgr) if mgr else None, "manager_email": mgr,
                           "manager_title": PEOPLE[mgr][1] if mgr else None, "fetched": c.now.isoformat()}
    set_state(b.s, "people.profiles", profiles)
    org.save(b.s, name=ORG, partners=[{"name": "Fernhill Analytics", "domains": ["fernhill.example"]}])
    manager.pick(b.s, {"name": "Ruth Adams", "email": "ruth.adams@strantheavy.example", "title": "Practice Lead, Modern Work"})


def facts(b: Builder) -> None:
    from saw.knowledge import Fact
    c = b.c
    rows = [
        ("role", None, "Principal Consultant in the Modern Work practice at Strant Heavy Industries.", "confirmed", "told"),
        ("work", None, "Leads Microsoft 365 Copilot rollouts and agent projects for clients.", "confirmed", "learned"),
        ("client", "Harbourside Health", "Harbourside Health is rolling out Copilot in waves; Dana Whitfield is the sponsor.", "confirmed", "learned"),
        ("client", "Kestrel Logistics", "Kestrel Logistics is building a depot scheduling agent; Marco Rossi owns it.", "confirmed", "learned"),
        ("person", "Ruth Adams", "Ruth Adams is Alex's manager and leads the Modern Work practice.", "confirmed", "learned"),
        ("person", "Jordan Lee", "Jordan Lee is the go-to architect for agents and Agent 365.", "confirmed", "learned"),
        ("pattern", None, "Most client meetings are mid-morning; afternoons are kept for proposals.", "confirmed", "learned"),
        ("preference", None, "Prefers short emails with bullet points and a clear next step.", "confirmed", "told"),
        ("style", None, "Writes in Australian English and signs off with 'Alex'.", "confirmed", "told"),
        ("expertise", None, "Copilot adoption, champions programmes and change management.", "confirmed", "learned"),
        ("client", "Blue Ridge Energy", "Blue Ridge Energy is likely to become a client after the intranet proposal.", "proposed", "learned"),
    ]
    for n, (cat, subj, text, status, origin) in enumerate(rows):
        b.s.add(Fact(category=cat, subject=subj, text=text, status=status, origin=origin,
                     confidence=0.9 if status == "confirmed" else 0.6, times_seen=3 + n % 4,
                     evidence=[K_DANA] if cat == "client" and subj == "Harbourside Health" else [K_TOM] if subj == "Blue Ridge Energy" else [],
                     meta={}, created_at=c.ago(days=40 - n), updated_at=c.ago(days=2 + n),
                     confirmed_at=c.ago(days=30 - n) if status == "confirmed" else None, last_seen_at=c.ago(days=1)))
    from saw.knowledge import BOOTSTRAP_DAYS, PROGRESS_KEY
    from saw.state import set_state
    floor = (c.now - timedelta(days=BOOTSTRAP_DAYS)).isoformat()
    set_state(b.s, PROGRESS_KEY, {"forward_until": c.ago(hours=3).isoformat(), "back_until": floor,
                                  "bootstrap_floor": floor, "last_run": c.ago(hours=3).isoformat(),
                                  "last_result": {"direction": "forward", "slices": 1, "new": 1, "reinforced": 4}})


def ask_session(b: Builder) -> None:
    from saw.ask import AskMessage, AskSession
    c = b.c
    q = "Where is Harbourside up to?"
    pid, cid, _ = b.ids(PILOT, None, None)
    sess = AskSession(title="Where Harbourside is up to", title_by="model", created_at=c.ago(minutes=20), updated_at=c.ago(minutes=19))
    b.s.add(sess)
    b.s.flush()
    b.s.add(AskMessage(session_id=sess.id, role="user", content=q, steps=[], attachments=[], created_at=c.ago(minutes=20)))
    steps = [
        {"tool": "get_project", "args": {"name": PILOT}, "label": f"Looked at {PILOT}", "ms": 380},
        {"tool": "list_open_items", "args": {"client": "Harbourside Health"}, "label": "Checked open items for Harbourside Health", "ms": 210},
        {"tool": "get_calendar", "args": {"days": 2}, "label": "Checked your calendar", "ms": 140},
    ]
    b.s.add(AskMessage(session_id=sess.id, role="assistant",
                       content=ASK_ANSWERS["harbourside"].format(dana=K_DANA, liam=K_LIAM, pilot=K_PILOT),
                       steps=steps, attachments=[], created_at=c.ago(minutes=19)))
    other = AskSession(title="What did Kestrel decide about Eastfield?", title_by="auto", created_at=c.ago(days=2), updated_at=c.ago(days=2))
    b.s.add(other)
    b.s.flush()
    b.s.add(AskMessage(session_id=other.id, role="user", content="What did Kestrel decide about Eastfield?", created_at=c.ago(days=2)))
    b.s.add(AskMessage(session_id=other.id, role="assistant", created_at=c.ago(days=2), steps=[],
                       content="Eastfield goes live in three weeks, after the shift-hours fix is retested in UAT."))


def usage(b: Builder) -> None:
    """Allowances 18 days into a 30-day cycle (whatever today's date), and Azure's calendar month to date."""
    import calendar

    from saw import cowork_usage
    from saw.credits import _month_before, record_history
    from saw.state import set_state
    c = b.c
    today = c.today
    reset = today + timedelta(days=12)
    start = _month_before(reset)
    rng = random.Random(5)
    used, day = 0, start
    while day <= today:
        if day.weekday() < 5:
            used += rng.randint(6, 14)
        record_history(b.s, "copilot.usage.history", datetime(day.year, day.month, day.day, 12, tzinfo=UTC), used)
        day += timedelta(days=1)
    set_state(b.s, "copilot.usage", {
        "login": "alex-morgan-demo", "plan": "business", "orgs": ["strant-heavy"], "unlimited": False, "entitlement": 300,
        "remaining": 300 - used, "used": used, "percent_remaining": round(100 * (300 - used) / 300, 1),
        "overage_permitted": False, "overage_count": 0, "as_of": c.now.isoformat(), "reset_date": reset.isoformat(),
        "fetched_at": c.now.isoformat(), "checked_at": c.now.isoformat(), "error": None, "token_rejected": False})

    version = cowork_usage.extension_version() or "1.7.0"
    daily, total, group, day = {}, 0.0, 0, start
    while day <= today:
        credits = 0 if day.weekday() >= 5 else round(rng.uniform(14, 46), 1)
        daily[day.isoformat()] = credits
        total += credits
        group += rng.randint(2600, 4400)
        when = datetime(day.year, day.month, day.day, 6, tzinfo=UTC)
        cowork_usage.ingest(b.s, {"policy": {"name": "Cowork pilot group", "consumed": group, "limit": 100_000},
                                  "user": {"consumed": round(total), "limit": 1_500}, "daily": dict(daily),
                                  "resetOn": reset.isoformat(), "extension_version": version}, now=min(when, c.now))
        day += timedelta(days=1)
    set_state(b.s, "extension.hello", {"version": version, "at": c.now.isoformat()})

    # Azure bills by calendar month: spend so far is the month's share of a ~A$170 month.
    frac = (today.day - 0.5) / calendar.monthrange(today.year, today.month)[1]
    sub = "00000000-demo-4c0f-8000-00000000a2b3"
    set_state(b.s, "azure.usage", {
        "subscription": sub, "subscription_name": "Strant Heavy - Pay-As-You-Go", "currency": "AUD",
        "groups": [{"name": "workstation", "cost": round(56.4 * frac, 2)},
                   {"name": "copilot-studio-sandbox", "cost": round(87.3 * frac, 2)},
                   {"name": "agent365-demo", "cost": round(25.2 * frac, 2)}],
        "station_groups": ["workstation"], "forecast": 171.2, "budget": None, "fetched_at": c.now.isoformat()})
    set_state(b.s, "azure.usage.settings", {"subscription": sub, "credit": 230})
    set_state(b.s, "setup.target", {"subscription": sub, "resource_group": "WorkStation", "location": "australiaeast"})

def followups(b: Builder, threads: list, done_bg: list[tuple[str, datetime]]) -> None:
    from saw import followup
    from saw.followup import Followup, decide
    from saw.models import Item
    from saw.state import set_state
    c = b.c
    set_state(b.s, followup.SINCE_KEY, c.ago(days=60).isoformat())
    followup.sync_threads(b.s, threads, now=c.now)
    b.s.flush()
    for f in b.s.query(Followup):
        f.created_at = f.first_seen or c.now
    if K_ROSTER in b.keys:
        # Only the first request is done. Keep the other two open in the same conversation.
        confirmed = b.s.query(Followup).filter_by(thread_key=K_ROSTER, list="asks", position=0).one()
        decide(b.s, confirmed, "done", now=c.ago(minutes=5))
    # My own past decisions (Done for you, Work patterns).
    # The ask was read soon after it arrived and I marked it done as I replied, so Work patterns shows it come and go.
    from saw.models import Thread
    for key, when in done_bg:
        first = b.s.get(Thread, key).first_ts
        first = first.replace(tzinfo=UTC) if first.tzinfo is None else first
        for f in b.s.query(Followup).filter(Followup.thread_key == key, Followup.state.in_(followup.SHOWN)):
            f.first_seen = f.created_at = first + timedelta(minutes=15)
            decide(b.s, f, "done", by="me", now=min(c.now, when + timedelta(minutes=5)), action="changed")

    def propose(key: str, lst: str, words: str, evidence_key: str, from_me: bool, reason: str):
        f = next((f for f in b.s.query(Followup).filter(Followup.thread_key == key, Followup.list == lst)
                  if words.lower() in f.text.lower()), None)
        it = (b.s.query(Item).filter(Item.thread_key == evidence_key, Item.from_me == from_me)
              .order_by(Item.ts.desc()).first())
        if not f or not it:
            return
        ev = [{"id": f"{f.id}.1", "kind": "item", "thread_key": it.thread_key, "item_id": it.id, "event_id": None,
               "when": it.ts.replace(tzinfo=UTC).isoformat() if it.ts.tzinfo is None else it.ts.isoformat(),
               "who": "You" if it.from_me else it.sender_name, "quote": it.body[:220], "title": it.title}]
        at = c.ago(hours=2)
        check = {"at": at.isoformat(), "hash": _h(it.id), "verdict": "done", "confidence": "high", "level": "balanced"}
        f.proposal = {"verdict": "done", "reason": reason, "evidence": ev, "confidence": "high",
                      "checked_at": at.isoformat(), "evidence_hash": _h(it.id), "basis": f"{f.fingerprint}|{f.due or ''}",
                      "source": "model", "check": check, "level": "balanced"}
        entry = decide(b.s, f, "proposed", by="auto", now=at, action="proposed", reason=reason, evidence=ev)
        if entry is not None:
            entry.subject = {**(entry.subject or {}), "check": {"level": "balanced", "confidence": "high"}}

    propose(K_BEN, "asks", "day rates", K_BEN, True, "You sent Ben the principal, senior and consultant day rates.")
    propose(K_RETRO, "mine", "dashboard", K_DASH, True, "You emailed Dana the wave 1 adoption dashboard after the retro.")
    propose(K_KCHECK, "mine", "estimate", K_JORDAN, False, "Jordan sized the shift-hours fix at about 3 days including retest.")


def crimes(b: Builder) -> None:
    from saw import crimes as cr
    from saw.rules import Exclusions
    from saw.state import set_state
    set_state(b.s, "crimes.dictionary", {"fetched_at": b.c.now.isoformat(), "attempted_at": b.c.now.isoformat(),
                                         "entries": cr.bundled_entries()})
    cr.scan_crimes(b.s, full=True, allow_fetch=False, excl=Exclusions())


def done_for_you(b: Builder) -> None:
    from saw import drafts
    from saw.config import settings
    c = b.c
    mcp = FakeMcp()
    old = settings.email_drafts, settings.teams_post
    settings.email_drafts = settings.teams_post = True
    try:
        drafts.save(b.s, mcp, {"mode": "new", "to": ["tom.becker@blueridge.example"],
                               "subject": "Intranet proposal: next steps",
                               "body": "Hi Tom,\n\nThanks for the time on the proposal. I'll send the pricing review by midday.\n\nAlex"})
        drafts.post(b.s, mcp, K_BEN, "Principal 1,850, Senior 1,450, Consultant 1,100 AUD a day, ex GST.",
                    about="Send day rates for the Kestrel renewal", now=c.at(c.workday(4), 9, 30))
        drafts.post(b.s, mcp, K_JORDAN, "Legend, thanks Jordan.", now=c.at(c.workday(1), 17, 41))
    finally:
        settings.email_drafts, settings.teams_post = old


def schedule(b: Builder) -> None:
    """Schedule (#11): the coffee chat's follow-up cue (as the analysis finds it), a reminder that's due, one still to
    come and a block already booked on the calendar (with its Done for you entry)."""
    from saw.actions import record
    from saw.followup import Followup
    from saw.models import Item, Thread
    from saw.schedule import BLOCK_TITLE, ScheduledItem
    from saw.text import aware
    c = b.c
    coffee = b.s.get(Thread, K_COFFEE)
    said = b.s.query(Item).filter(Item.thread_key == K_COFFEE, Item.from_me.is_(False)).order_by(Item.ts.desc()).first()
    when = "after the holidays" if c.today.month in (11, 12) else "next month"
    coffee.follow_up = {"action": "Get in touch with Dana to arrange coffee", "when": when,
                        "quote": f"Let's grab a coffee in Sydney {when}", "said_at": aware(said.ts).isoformat(),
                        "who": "Dana Whitfield", "from_me": False, "item_id": said.id}
    liam = b.s.query(Followup).filter(Followup.thread_key == K_LIAM).first()
    b.s.add_all([
        ScheduledItem(kind="remind", thread_key=K_LIAM, followup_id=liam.id if liam else None, title=b.s.get(Thread, K_LIAM).title,
                      note="Chase Liam for the licence quote", person="Liam O'Connor", start_at=c.ago(minutes=40),
                      tz=c.tz.key, state="pending", source="preset",
                      notified_at=c.ago(minutes=40), created_at=c.ago(days=3), updated_at=c.ago(days=3)),
        ScheduledItem(kind="remind", thread_key=K_TOM, title=b.s.get(Thread, K_TOM).title,
                      note="Check Tom has signed off the pricing", person="Tom Becker",
                      start_at=c.at(c.workday_ahead(3), 9), tz=c.tz.key, state="pending", source="manual",
                      created_at=c.ago(days=1), updated_at=c.ago(days=1)),
    ])
    start, end = c.at(c.workday_ahead(2), 14), c.at(c.workday_ahead(2), 15)
    block = ScheduledItem(kind="block", thread_key=K_AISHA, title=b.s.get(Thread, K_AISHA).title,
                          note="Plan the shift-hours retest with Aisha", person="Aisha Khan", start_at=start, end_at=end,
                          tz=c.tz.key, state="pending", source="suggested", event_id="AAMkDemoBlockRetest",
                          event_link="https://outlook.office365.com/calendar/item/AAMkDemoBlockRetest",
                          event_title=BLOCK_TITLE, request_id="demo-block-retest", created_at=c.ago(hours=20),
                          updated_at=c.ago(hours=20))
    b.s.add(block)
    b.s.flush()
    entry = record(b.s, "booked", "me", now=c.ago(hours=20), subject={
        "kind": "calendar_block", "event_id": block.event_id, "item_id": block.id, "start": start.isoformat(),
        "end": end.isoformat(), "event_title": BLOCK_TITLE, "text": block.note, "thread_key": K_AISHA,
        "title": block.title, "web_url": block.event_link},
        reason="You chose the time and clicked Book. It's on your calendar only: no one was invited.")
    block.action_id = entry.id


def misc_state(b: Builder) -> None:
    from saw import APP_VERSION
    from saw.models import Run
    from saw.state import set_state
    c = b.c
    set_state(b.s, "ui.intros", {"since": APP_VERSION, "seen": {}})
    set_state(b.s, "whats_new", {"seen": APP_VERSION, "pledges": 0, "objections": 0})
    b.s.add(Run(trigger="schedule", status="ok", requested_at=c.ago(minutes=11), started_at=c.ago(minutes=11),
                finished_at=c.ago(minutes=9), stats={"mail": 14, "chat": 9, "events": 6}, error=None))


def ai_results(b: Builder, wave2_id: str) -> None:
    from saw import daybrief, prep
    prep.prepare(b.s, wave2_id, client=None, complete=fake_complete_json)
    daybrief.make(b.s, "start", now=b.c.now, complete=fake_complete_json)

def _check_target(engine) -> None:
    url = str(engine.url)
    if not url.startswith("sqlite"):
        raise SystemExit(f"Refusing to seed a non-SQLite database ({engine.url.drivername}). The demo world is for throwaway SQLite files.")
    db = (engine.url.database or "").lower()
    real = os.path.join(os.environ.get("LOCALAPPDATA", ""), "WorkStation").lower()
    if os.environ.get("LOCALAPPDATA") and os.path.abspath(db).startswith(real + os.sep):
        raise SystemExit("Refusing to seed inside WorkStation's own data folder.")


def seed(s=None, now: datetime | None = None, *, testing: bool = False) -> dict:
    """Wipe the database the app is configured for (it must be SQLite) and fill it with the demo world.
    Returns counts per table. `now` defaults to the current time. `testing` adds the Eastfield handover examples."""
    from zoneinfo import ZoneInfo

    from sqlalchemy import func, select

    from saw.config import settings
    from saw.db import Base, SessionLocal, engine, init_db
    from saw.models import Client, Project

    _check_target(engine)
    init_db()
    own = s is None
    s = s or SessionLocal()
    try:
        for t in reversed(Base.metadata.sorted_tables):
            s.execute(t.delete())
        s.flush()
        clock = Clock(now or datetime.now(UTC), ZoneInfo(settings.timezone))
        clients = {}
        for name, domains, keywords in CLIENTS:
            clients[name] = Client(name=name, domains=domains, keywords=keywords, active=True)
            s.add(clients[name])
        s.flush()
        topics = {}
        topic_rows = TOPICS + [HANDOVER_TOPIC] if testing else TOPICS
        for name, kind, client, keywords, desc, pin in topic_rows:
            topics[name] = Project(name=name, kind=kind, domains=[], keywords=keywords, active=True, pin_menu=pin,
                                   pin_home=pin, client_id=clients[client].id if client else None, description=desc,
                                   suggested=False)
            s.add(topics[name])
        s.flush()

        b = Builder(s, clock, clients, topics)
        people_states(b)
        story_threads(b)
        done_bg = background_threads(b)
        today = events(b)
        if testing:
            testing_threads(b)
        threads = b.finish()
        files(b)
        tasks(b)
        notes(b)
        browsing(b)
        copilot(b)
        facts(b)
        ask_session(b)
        usage(b)
        followups(b, threads, done_bg)
        schedule(b)
        done_for_you(b)
        misc_state(b)
        s.flush()
        crimes(b)
        ai_results(b, today["wave2"].id)
        s.commit()
        counts = {t.name: s.execute(select(func.count()).select_from(t)).scalar() for t in Base.metadata.sorted_tables}
        return {k: v for k, v in counts.items() if v}
    except Exception:
        s.rollback()
        raise
    finally:
        if own:
            s.close()


if __name__ == "__main__":
    for table, n in seed().items():
        print(f"{table:24} {n}")
