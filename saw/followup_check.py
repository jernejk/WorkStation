"""Spotting items that look finished, from the evidence, with the AI model.

After the rules (followup_rules), each open item older than a few hours gets its evidence gathered
(followup_evidence). Items whose evidence has changed since they were last checked go to the model in batches, which
says for each: done, not needed, on hold (and until what), not done, or unclear, with a one-line reason and the
evidence it relied on. It may also say an item is the same piece of work as another in the same list.

Done, not needed and on hold (with medium or high confidence), and "same as", become a proposal for the person to
confirm in Asked of me. Nothing is ever closed here. Anything else is left as it is, with a note of what was checked so
it isn't asked about again until new evidence appears. "Not yet" is remembered: the item only comes back with
evidence newer than that answer.

Quotes shown to the person come from the stored evidence, never from the model's words. The model can only cite
evidence ids it was given for that item; an answer that cites anything else is noted, never put to the person.

`check(..., dry_run=True)` changes nothing, for trying it on real data (scripts/followup_check_dry_run.py).

How keen it is (#188, Settings → Spotting finished items, ``settings.done_check``): LEVELS says which confidences
become a proposal, which ones Done all confirms, how long a new item is left first, and how the model is told to
weigh the evidence. Balanced is how it has always worked. Each proposal, and its entry in Done for you, notes the level
and confidence it was made with.

Check what I've done (#191, ``check_now``) runs the rules and this check straight away, in the background, without the
wait for new items, at most MAX_PER_RUN items a click. One run at a time (followup_rules.BUSY), with the collection's.
"""

import json
import logging
import re
import threading
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from . import llm_usage
from .actions import ActionError, ActionLog, record
from .config import settings
from .db import SessionLocal
from .followup import SHOWN, Followup, _aware, decide
from .followup_evidence import LOOKBACK, candidates, evidence_hash, load_events, load_pool, target
from .followup_rules import BUSY, _day, _tz, names_in, source
from .followup_rules import apply as apply_rules
from .knowledge import Feedback, similar
from .models import Thread
from .state import get_state, set_state

log = logging.getLogger(__name__)

CHECK_AFTER = timedelta(hours=3)  # an item is left this long before it's checked (Balanced and Cautious)
BATCH = 8  # items per model call
MAX_PER_RUN = 40  # items checked per run
MAX_SAME = 4  # other items offered as "maybe the same"
EXAMPLES = 10  # my recent corrections shown to the model
PROPOSE = ("done", "not_needed", "on_hold")
VERDICTS = PROPOSE + ("not_done", "unclear")
MODEL_VERDICTS = PROPOSE + ("duplicate_of",)  # proposals from this check (the rules make overdue and did_it_happen)
LOOKS_DONE = ("done", "not_needed")
ANSWERS = ("done", "not_needed", "on_hold", "not_yet", "same", "different")
KEEP = ("not_same",)  # carried across new proposals
RUN_KEY = "followup.check.run"
SWEEP_KEY = "followup.check.sweep"
EVIDENCE_KEYS = ("id", "kind", "thread_key", "item_id", "event_id", "when", "who", "quote", "title")

STRICT = """Be strict: "done" needs evidence that this specific thing happened, not
  just that the people talked. An item with no relevant evidence is "unclear"."""
KEEN = """Say "done" when the evidence makes it likely that this specific thing
  happened, even if nobody spells it out, and use "low" confidence when you're unsure rather than "unclear". The people
  just talking about it isn't enough. An item with no relevant evidence is "unclear"."""

# How keen the check is to say something's done (#188). "propose": the confidences put to the person; "confirm_all":
# the ones Done all marks done; "after": how long a new item is left before it's checked; "care": the prompt's wording.
LEVELS = {
    "cautious": {"propose": ("high",), "confirm_all": ("high",), "after": CHECK_AFTER, "care": STRICT},
    "balanced": {"propose": ("high", "medium"), "confirm_all": ("high",), "after": CHECK_AFTER, "care": STRICT},
    "keen": {"propose": ("high", "medium", "low"), "confirm_all": ("high", "medium"), "after": timedelta(hours=1),
             "care": KEEN},
}
RANK = {"cautious": 0, "balanced": 1, "keen": 2}


def level() -> str:
    """The level set in Settings (Balanced if it's anything else)."""
    return settings.done_check if settings.done_check in LEVELS else "balanced"

SYSTEM = """You check whether items on {given}'s follow-up lists are finished, using only the evidence given for each.

Lists: "asks" = someone asked {given} for something. "mine" = {given} said they would do it. "theirs" = someone else
said they would do it.

For each item, answer:
- verdict: "done" (the evidence shows this thing was done), "not_needed" (it no longer needs doing: someone else did
  it, it was called off, or events overtook it), "on_hold" (it's waiting on something specific), "not_done" (the
  evidence shows it's still to do), or "unclear".
- reason: one sentence in plain {english} English, written to {given} as "you", saying what happened and when, e.g.
  "You emailed Max on Fri 6 Nov saying the security work waits on permissions." No long quotes.
- condition: for on_hold only, what it waits on, e.g. "until Paul confirms he's installed it". Otherwise null.
- evidence: the ids of the evidence you relied on. Only ids listed for that item.
- confidence: "high", "medium" or "low". {care}
- same_as: if the item is the same piece of work as one of its "maybe_same" items, just worded differently, that
  item's id. Otherwise null.

What counts:
- Evidence counts only if it's about the same matter as the item: the same piece of work, for the same client or
  project, with the same people. A similar job for someone else, or a different meeting, release or install, is not
  evidence. When in doubt, "unclear".
- "said_as" is the message the item came from. If {given} later did what it says (sent, shared, showed, replied,
  told them), even in the same conversation soon after, that's "done".
- For "theirs", "done" needs evidence that they (or someone for them) did it. A plan, a promise or a date still to
  come is not done: that's "on_hold" or "not_done".
- A meeting is evidence only if it's the meeting the item is about.
- Doing it late (after the date it was due) still counts as "done"; say it was late in the reason.

Answer JSON only: {{"items": [{{"id": 12, "verdict": "done", "reason": "...", "condition": null,
"evidence": ["12.1"], "confidence": "high", "same_as": null}}]}}"""


def _complete(system: str, user: str) -> dict:
    """The model call (tests replace this)."""
    from .analyse import complete_json

    return complete_json(system, user)


def _me(s: Session) -> dict:
    me = get_state(s, "me") or {}
    return {"email": me.get("email"), "name": me.get("name") or me.get("given"), "given": me.get("given")}


def _when(iso: str | None) -> str:
    if not iso:
        return ""
    dt = _aware(datetime.fromisoformat(iso)).astimezone(_tz())
    return f"{_day(dt)} {dt:%H:%M}"


def eligible(f: Followup, now: datetime, after: timedelta | None = None) -> bool:
    """Still listed, old enough (``after``: the level's wait unless given), and not already suggested by this check
    (the rules' questions are checked too)."""
    if f.gone_at is not None or f.state not in SHOWN:
        return False
    after = LEVELS[level()]["after"] if after is None else after
    if _aware(f.first_seen) and _aware(f.first_seen) > now - after:
        return False
    return not (f.state == "proposed" and (f.proposal or {}).get("verdict") in MODEL_VERDICTS)


def _keener(c: dict, lv: str) -> bool:
    """Checked before at a stricter level, with an answer this level would put to the person: worth asking again."""
    return (RANK.get(c.get("level") or "balanced", 1) < RANK[lv] and c.get("verdict") in PROPOSE
            and c.get("confidence") in LEVELS[lv]["propose"])


def _maybe_same(f: Followup, t: Thread | None, others: list[tuple[Followup, Thread | None]], not_same: set) -> list:
    """Older items in the same list that share a client, topic or person: the model may say it's one of them."""
    names = set(names_in(f.text, f.person))
    out = []
    for o, ot in others:
        if o.id == f.id or o.list != f.list or o.id in not_same:
            continue
        if (_aware(o.first_seen), o.id) >= (_aware(f.first_seen), f.id):
            continue  # the newer one is the duplicate; the suggestion sits on it
        shared = (t and ot and ((t.client_id and t.client_id == ot.client_id)
                                or (t.project_id and t.project_id == ot.project_id))) or names & set(
            names_in(o.text, o.person))
        if shared:
            out.append((similar(f.text, o.text), o))
    out.sort(key=lambda x: x[0], reverse=True)
    return [o for _, o in out[:MAX_SAME]]


def prepare(s: Session, rows: list[Followup], now: datetime, force: bool = False, after: timedelta | None = None,
            lv: str | None = None, *, retry_invalid: bool = False) -> list[dict]:
    """The items worth asking the model about: with evidence (or a possible duplicate) that has changed since the
    last check, and, after "Not yet", evidence newer than that answer."""
    lv = lv or level()
    rows = [f for f in rows if eligible(f, now, after)]
    if not rows:
        return []
    me = _me(s)
    keys = {f.thread_key for f in rows}
    shown = s.query(Followup).filter(Followup.gone_at.is_(None), Followup.state.in_(SHOWN)).all()
    keys |= {o.thread_key for o in shown}
    threads = {t.key: t for t in s.query(Thread).filter(Thread.key.in_(keys))}
    others = [(o, threads.get(o.thread_key)) for o in shown if not (threads.get(o.thread_key) and
                                                                      threads[o.thread_key].automated)]
    targets = []
    for f in rows:
        t = threads.get(f.thread_key)
        if t is None or t.automated:
            continue
        targets.append((f, t, target(s, f, t, me, now)))
    if not targets:
        return []
    since = max(min(tg["said"] for *_, tg in targets), now - LOOKBACK)
    pool = load_pool(s, since, now, me=me)
    events = load_events(s, since, now)
    out = []
    for f, t, tg in targets:
        p = f.proposal or {}
        ev = candidates(tg, pool, events)
        same = _maybe_same(f, t, others, set(p.get("not_same") or []))
        if not ev and not same:
            continue
        h = evidence_hash(ev, [o.id for o in same])
        c = p.get("check") or {}
        # Background checks wait for new evidence. A manual check can retry an unusable reply.
        retry = retry_invalid and c.get("invalid")
        changed = c.get("basis") and c["basis"] != f"{f.fingerprint}|{f.due or ''}"
        if not force and not retry and not changed and c.get("hash") == h and not _keener(c, lv):
            continue
        decided = _aware(f.decided_at) if f.decided_by == "me" else None
        if decided and not any(_aware(datetime.fromisoformat(e["when"])) > decided for e in ev if e.get("when")):
            continue  # "Not yet" (or Still needed): only with something newer, even when forced
        out.append({"row": f, "thread": t, "evidence": ev, "same": same, "hash": h, "not_yet": decided,
                    "said": tg["said"], "said_as": tg.get("said_as")})
    out.sort(key=lambda x: _aware(x["row"].last_seen) or now, reverse=True)
    if retry_invalid:
        # New work first, then oldest failed attempt first so repeated failures cannot monopolise the limit.
        def retry_order(x):
            previous = (x["row"].proposal or {}).get("check") or {}
            return previous.get("at", "") if previous.get("invalid") else ""

        out.sort(key=retry_order)
    return out


def examples(s: Session, n: int = EXAMPLES) -> list[str]:
    """My latest corrections and explanations, for the model to learn from."""
    out = []
    for fb in s.query(Feedback).filter(Feedback.kind == "followup").order_by(Feedback.id.desc()).limit(n):
        d = fb.detail or {}
        line = f"- \"{(d.get('item') or '')[:160]}\" ({d.get('list') or 'a list'}): {d.get('from')} → {d.get('to')}"
        if d.get("by") == "WorkStation":
            line += " (WorkStation's change, which I explained)"
        if d.get("explanation"):
            line += f". I said: {d['explanation'][:300]}"
        out.append(line)
    return out


def prompt(s: Session, batch: list[dict], now: datetime, lv: str | None = None,
           *, template: str = SYSTEM) -> tuple[str, str]:
    me = _me(s)
    given = me.get("given") or (me.get("name") or "the user").split()[0]
    system = template.format(given=given, english=settings.english or "", care=LEVELS[lv or level()]["care"])
    ex = examples(s)
    if ex:
        system += f"\n\nHow {given} answered or corrected earlier items (learn from these):\n" + "\n".join(ex)
    items = []
    for x in batch:
        f = x["row"]
        items.append({
            "id": f.id, "list": f.list, "text": f.text, "person": f.person, "due": f.due,
            "conversation": x["thread"].title, "said": _when(x["said"].isoformat()) if x["said"] else None,
            "said_as": x.get("said_as"),
            **({"not_yet": f"{given} said 'not yet' on {_when(x['not_yet'].isoformat())}"} if x["not_yet"] else {}),
            "evidence": [{"id": e["id"], "kind": e["kind"], "when": _when(e.get("when")), "who": e.get("who"),
                          "where": e.get("title"), "text": e.get("quote")} for e in x["evidence"]],
            "maybe_same": [{"id": o.id, "text": o.text} for o in x["same"]],
        })
    return system, json.dumps({"today": _when(now.isoformat()), "items": items}, ensure_ascii=False)


def _item_id(value) -> int | None:
    """Older replies can quote a number. Never round floats or treat true as item 1."""
    if type(value) is int and value > 0:
        return value
    if isinstance(value, str) and re.fullmatch(r"[1-9][0-9]{0,18}", value):
        return int(value)
    return None


def _answers(data) -> dict[int, dict | None]:
    """A missing or ambiguous reply affects only that item."""
    rows = data.get("items") if isinstance(data, dict) else None
    answers = {}
    if not isinstance(rows, list):
        return answers
    for row in rows:
        key = _item_id(row.get("id")) if isinstance(row, dict) else None
        if key is not None:
            answers[key] = None if key in answers else row
    return answers


def _cancellation(x: dict, res: dict) -> tuple[dict, bool] | None:
    """Show the actual message, only for work tied to this meeting in the original conversation.
    A bare cancellation on its own cannot support a suggestion to close the work.
    """
    f = x["row"]
    if res.get("invalid") or res["verdict"] not in ("unclear", "not_done", "done", "not_needed"):
        return None
    if not re.search(r"\b(send|share|prepare|bring|give|provide|draft|deliver|write|review)\b", f.text, re.I):
        return None
    match = re.search(r"\b(?:for|before|at|by|to) (?:the |our )?((?:[\w'-]+ ){0,4}meeting)\b", f.text, re.I)
    if not match:
        return None
    subject = re.escape(match[1])
    message = re.compile(rf"(?:the |our )?{subject} (?:is |was |has been )?cancell?ed"
                         r"(?: at short notice)?[.!]?", re.I)
    closing = res["verdict"] in LOOKS_DONE
    records = res.get("evidence") if closing else x["evidence"]
    for e in records or []:
        if e.get("thread_key") != f.thread_key:
            continue
        quote = (e.get("quote") or "").strip()
        # Extra sentences or sources might expressly release the task. Ask the person to review those.
        if any(message.fullmatch(line) for line in re.split(r"(?<=[.!])\s+", quote)):
            bare = len(records) == 1 and bool(message.fullmatch(quote))
            return {k: e.get(k) for k in EVIDENCE_KEYS}, bare
    return None


def check_notice(f: Followup) -> dict | None:
    """Expose the actionable part of the last check, never a raw model reply or an old item's warning."""
    p = f.proposal or {}
    c = p.get("check") or {}
    if c.get("basis") != f"{f.fingerprint}|{f.due or ''}":
        return None
    if (p.get("answer") or {}).get("at", "") >= c.get("at", ""):
        return None
    if c.get("invalid"):
        return {"kind": "invalid"}
    if c.get("cancellation"):
        return {"kind": "meeting_cancelled", "source": c["cancellation"]}
    return None


def interpret(x: dict, answer: dict | None, lv: str | None = None) -> dict:
    """The model's answer for one item, kept to what it was given. Returns {"verdict", ...}, with "propose": True
    when it's to be put to the person (at a confidence the level accepts); anything else is just noted."""
    if not isinstance(answer, dict):
        return {"verdict": "unclear", "confidence": None, "invalid": True}
    accept = LEVELS[lv or level()]["propose"]
    verdict, confidence = answer.get("verdict"), answer.get("confidence")
    if verdict not in VERDICTS or confidence not in ("high", "medium", "low"):
        return {"verdict": "unclear", "confidence": None, "invalid": True}
    invalid = {"verdict": verdict, "confidence": confidence, "invalid": True}
    if any(answer.get(k) is not None and not isinstance(answer[k], str) for k in ("reason", "condition")):
        return invalid
    same = {o.id: o for o in x["same"]}
    same_as = _item_id(answer.get("same_as"))
    if answer.get("same_as") not in (None, "", "null") and same_as not in same:
        return invalid
    given = {e["id"]: e for e in x["evidence"]}
    # Dropping a bad citation could leave a convincing quote from a different record. In particular,
    # a JSON number such as 12.10 has already become 12.1 by the time we see it.
    refs = answer.get("evidence")
    if refs is None:  # Missing or null means no citations. "Same as" can still use the two original items.
        refs = []
    if not isinstance(refs, list) or any(not isinstance(ref, str) or ref not in given for ref in refs):
        return invalid
    cited = [given[ref] for ref in dict.fromkeys(refs)]
    reason = " ".join((answer.get("reason") or "").split())[:300]
    condition = " ".join((answer.get("condition") or "").split())[:160] or None
    if verdict in PROPOSE and (not cited or not reason):
        return invalid
    if verdict in PROPOSE and confidence in accept:
        out = {"verdict": verdict, "reason": reason, "evidence": [{k: e.get(k) for k in EVIDENCE_KEYS} for e in cited],
               "confidence": confidence, "propose": True}
        if verdict == "on_hold" and condition:
            out["condition"] = condition
        return out
    if same_as in same and confidence in accept and verdict not in PROPOSE:
        o = same[same_as]
        return {"verdict": "duplicate_of", "duplicate_of": o.id, "duplicate_text": o.text, "confidence": confidence,
                "propose": True,
                "reason": reason or f"It looks like the same piece of work as “{o.text[:120]}”."}
    return {"verdict": verdict, "confidence": confidence}


def _apply(s: Session, x: dict, res: dict, now: datetime, lv: str | None = None) -> bool:
    """Store the outcome on the item. Returns True if it's now a proposal."""
    lv = lv or level()
    f = x["row"]
    p = dict(f.proposal or {})
    check = {"at": now.isoformat(), "hash": x["hash"], "verdict": res["verdict"], "confidence": res.get("confidence"),
             "level": lv}
    if res.get("invalid") or res.get("cancellation"):
        check["basis"] = f"{f.fingerprint}|{f.due or ''}"
        check.update({k: res[k] for k in ("invalid", "cancellation") if k in res})
    if not res.get("propose"):
        f.proposal = {**p, "check": check}
        return False
    res = {k: v for k, v in res.items() if k not in ("propose", "cancellation")}
    evidence = res.get("evidence") or []
    if res["verdict"] == "duplicate_of":
        o = s.get(Followup, res["duplicate_of"])
        if o is None:
            f.proposal = {**p, "check": check}
            return False
        evidence = [{**src, "when": src["when"].isoformat() if src.get("when") else None, "kind": "item"}
                    for src in (source(s, f, x["thread"]), source(s, o, s.get(Thread, o.thread_key)))]
    f.proposal = {**{k: p[k] for k in KEEP if k in p}, **res, "evidence": evidence, "checked_at": now.isoformat(),
                  "evidence_hash": x["hash"], "basis": f"{f.fingerprint}|{f.due or ''}", "source": "model",
                  "check": check, "level": lv,
                  **({"was": p["verdict"]} if p.get("verdict") in ("overdue", "did_it_happen") else {})}
    if f.state != "proposed":
        entry = decide(s, f, "proposed", by="auto", now=now, action="proposed", reason=res["reason"], evidence=evidence)
    else:  # already asked about by the rules (overdue, did it happen?): this replaces the question
        f.decided_by, f.decided_at = "auto", now
        entry = record(s, "proposed", "workstation", f, "proposed", "proposed", reason=res["reason"], evidence=evidence,
                       now=now)
    if entry is not None:  # Done for you says how keen the check was, and how sure the model was
        entry.subject = {**(entry.subject or {}), "check": {"level": lv, "confidence": res.get("confidence")}}
    return True


def check(s: Session, rows: list[Followup], now: datetime | None = None, dry_run: bool = False, force: bool = False,
          limit: int = MAX_PER_RUN, complete=None, lv: str | None = None, after: timedelta | None = None,
          progress=None, *, template: str = SYSTEM, retry_invalid: bool = False) -> dict:
    """Check these items. Returns {"stats": counts, "results": one per item checked, "error": the model's last error
    or None}. With dry_run nothing is written; the model is still asked unless `complete` says otherwise. ``lv``: how
    keen (the setting unless given); ``after``: how long a new item is left first (the level's unless given);
    ``progress(checked, total)`` after each batch."""
    now = now or datetime.now(timezone.utc)
    if not dry_run and template != SYSTEM:
        raise ValueError("A preview prompt is only available in a dry run.")
    complete = complete or _complete
    lv = lv or level()
    stats = {"checked": 0, "proposed": 0, "duplicates": 0, "model_calls": 0, "waiting": 0, "failed": 0,
             "invalid": 0}
    todo = prepare(s, rows, now, force, after, lv, retry_invalid=retry_invalid)
    stats["waiting"] = max(0, len(todo) - limit)
    todo = todo[:limit]
    results, error = [], None
    if progress:
        progress(0, len(todo))
    for i in range(0, len(todo), BATCH):
        batch = todo[i:i + BATCH]
        system, user = prompt(s, batch, now, lv, template=template)
        try:
            data = complete(system, user)
        except json.JSONDecodeError:
            data = None  # a reply arrived but was not usable JSON
        except Exception as e:  # noqa: BLE001 - try again next run
            log.warning("follow-up check: the model didn't answer (%s)", e)
            stats["failed"] += len(batch)
            error = str(e)[:300]
            if progress:
                progress(min(i + BATCH, len(todo)), len(todo))
            continue
        stats["model_calls"] += 1
        answers = _answers(data)
        for x in batch:
            res = interpret(x, answers.get(x["row"].id), lv)
            cancellation = _cancellation(x, res)
            if cancellation:
                source_record, bare = cancellation
                if res.get("propose") and not bare:
                    res["cancellation"] = source_record
                else:
                    res = {"verdict": "unclear", "confidence": None, "cancellation": source_record}
            stats["invalid" if res.get("invalid") else "checked"] += 1
            results.append({"id": x["row"].id, "list": x["row"].list, "text": x["row"].text,
                            "gathered": x["evidence"], "maybe_same": [o.id for o in x["same"]], **res})
            if dry_run:
                continue
            if _apply(s, x, res, now, lv):
                stats["duplicates" if res["verdict"] == "duplicate_of" else "proposed"] += 1
        if progress:
            progress(min(i + BATCH, len(todo)), len(todo))
    return {"stats": stats, "results": results, "error": error}


def run(s: Session, now: datetime | None = None) -> dict:
    """After each collection (and the rules): items whose evidence may have changed. Once a day, every open item.
    Skipped while Check what I've done is running."""
    if not settings.llm_enabled:
        return {}
    if not BUSY.acquire(blocking=False):
        return {}
    try:
        return _run(s, now)
    finally:
        BUSY.release()


def _run(s: Session, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    today = now.astimezone(_tz()).date().isoformat()
    q = s.query(Followup).filter(Followup.gone_at.is_(None), Followup.state.in_(SHOWN))
    last = get_state(s, RUN_KEY)
    since = _aware(datetime.fromisoformat(last)) if last else None
    if get_state(s, SWEEP_KEY) != today or since is None:
        rows = q.all()
        set_state(s, SWEEP_KEY, today)
    else:
        rows = _touched(s, q.all(), since, now)
    set_state(s, RUN_KEY, now.isoformat())
    with llm_usage.task("followup_check", background=True):
        out = check(s, rows, now)["stats"]
    if out["checked"] or out["waiting"] or out["invalid"]:
        log.info("follow-up check: %s", out)
    return {f"followup_check_{k}": v for k, v in out.items()}


def _touched(s: Session, rows: list[Followup], since: datetime, now: datetime) -> list[Followup]:
    """Items that are new, or that something collected since `since` could be evidence for."""
    fresh = [f for f in rows if _aware(f.last_seen) and _aware(f.last_seen) >= since]
    rest = [f for f in rows if f not in fresh and eligible(f, now)]
    if not rest:
        return fresh
    me = _me(s)
    pool = load_pool(s, now - LOOKBACK, now, created_since=since, me=me)
    if not pool:
        return fresh
    threads = {t.key: t for t in s.query(Thread).filter(Thread.key.in_({f.thread_key for f in rest}))}
    return fresh + [f for f in rest if candidates(target(s, f, threads.get(f.thread_key), me, now), pool, limit=1)]


# --- answering a proposal ------------------------------------------------------------------------------------------

def review(s: Session, f: Followup, answer: str, now: datetime | None = None) -> ActionLog | None:
    """My answer to a proposal or a question about an item: ✓ Done, No longer needed, On hold, Not yet, or for a
    possible duplicate Yes, same thing / No, different. Logged (Done for you) and undoable."""
    if answer not in ANSWERS:
        raise ActionError(f"Unknown answer: {answer}", 422)
    if f.state != "proposed":
        raise ActionError("It's been changed since. Reload to see where it is.")
    now = now or datetime.now(timezone.utc)
    p = dict(f.proposal or {})
    verdict = p.get("verdict")
    if answer in ("same", "different") and verdict != "duplicate_of":
        raise ActionError("This item isn't suggested as the same as another.", 400)
    if answer == "same":
        o = s.get(Followup, p.get("duplicate_of"))
        if o is None or o.gone_at is not None or o.state not in SHOWN:
            raise ActionError("The other item isn't on the lists any more.")
        return decide(s, f, "merged", by="me", now=now, action="confirmed", reason=p.get("reason"),
                      evidence=p.get("evidence"), merged_into=o.id)
    if answer in ("not_yet", "different"):
        if answer == "different":
            p["not_same"] = sorted({*(p.get("not_same") or []), p.get("duplicate_of")} - {None})
        f.proposal = {**p, "answer": {"answer": answer, "at": now.isoformat()}}
        return decide(s, f, "open", by="me", now=now, action="changed",
                      reason="Not the same thing." if answer == "different" else "Not yet.")
    if answer == verdict:
        return decide(s, f, answer, by="me", now=now, action="confirmed", reason=p.get("reason"),
                      evidence=p.get("evidence"))
    return decide(s, f, answer, by="me", now=now, action="changed")


def done_all(s: Session, ids: list[int], now: datetime | None = None) -> list[ActionLog]:
    """Confirm every one of these that looks done at a confidence the level's Done all takes (high, unless Keen)."""
    sure = LEVELS[level()]["confirm_all"]
    out = []
    for f in s.query(Followup).filter(Followup.id.in_(ids or [-1])).order_by(Followup.id):
        p = f.proposal or {}
        if (f.state == "proposed" and f.gone_at is None and p.get("verdict") == "done"
                and p.get("confidence") in sure and not check_notice(f)):
            e = review(s, f, "done", now)
            if e:
                out.append(e)
    return out


# --- Check what I've done (#191) -----------------------------------------------------------------------------------

_job = {"status": "idle", "step": None, "done": 0, "total": 0, "started_at": None, "finished_at": None, "outcome": None}


class Busy(Exception):
    """Check what I've done can't start: the collection is checking the lists right now."""


def check_now(now: datetime | None = None) -> dict:
    """Run the rules and the check now, in the background. Returns the job's status, or raises Busy."""
    if not BUSY.acquire(blocking=False):
        if _job["status"] == "running":
            return status()
        raise Busy("WorkStation is checking your lists already. Try again in a minute.")
    _job.update(status="running", step="rules", done=0, total=0, finished_at=None, outcome=None,
                started_at=datetime.now(timezone.utc).isoformat())
    threading.Thread(target=_check_now, args=(now,), name="check-done", daemon=True).start()
    return status()


def _check_now(now: datetime | None = None) -> None:
    out = {"level": level(), "rules": {}, "checked": 0, "proposed": 0, "duplicates": 0, "waiting": 0, "failed": 0,
           "invalid": 0, "error": None, "no_model": not settings.llm_enabled}
    try:
        with SessionLocal() as s:
            now = now or datetime.now(timezone.utc)
            listed = s.query(Followup).filter(Followup.gone_at.is_(None), Followup.state.in_(SHOWN))
            out["rules"] = apply_rules(s, listed.all(), now, (get_state(s, "me") or {}).get("email"))
            s.commit()
            if settings.llm_enabled:
                _job.update(step="checking")
                with llm_usage.task("followup_check"):
                    res = check(s, listed.all(), now, after=timedelta(0), retry_invalid=True,
                                progress=lambda done, total: _job.update(done=done, total=total))
                s.commit()
                out.update({k: res["stats"][k] for k in ("checked", "proposed", "duplicates", "waiting", "failed", "invalid")})
                out["error"] = res["error"]
        log.info("check what I've done: %s", {k: v for k, v in out.items() if v})
    except Exception as e:  # noqa: BLE001 - said on Asked of me
        log.exception("Check what I've done failed")
        out["error"] = str(e)[:300]
    finally:
        BUSY.release()
        _job.update(status="done", step=None, finished_at=datetime.now(timezone.utc).isoformat(), outcome=out)


def status() -> dict:
    return dict(_job)


def wait_checked(timeout: float = 30) -> bool:
    """Until Check what I've done has finished. For tests."""
    import time

    end = time.monotonic() + timeout
    while _job["status"] == "running" and time.monotonic() < end:
        time.sleep(0.05)
    return _job["status"] != "running"
