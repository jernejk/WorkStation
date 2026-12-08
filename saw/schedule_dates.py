"""When to follow up: a day from the words someone used ("after the holidays", "next Thursday", "in two weeks").

The analysis (saw/analyse.py) copies the words exactly and never works out a date itself; this does, from the day the
message was sent. Only words with one clear reading get a day:

  tomorrow, a weekday              the next one after the day it was said ("next Thursday": the one in next week)
  next week                        its first working day (Monday), and "end of next week" its last
  in two weeks, in 3 days          counted from the day it was said
  next month, early/mid/late May   my first working day of it, the 15th, or my last working day of it
  3 January, January 3             that day, the next time it comes round
  after the holidays, new year     said in November or December: my first working day of January (never 1 January)

Anything vague ("soon", "at some point", "after the holidays" said in March) gets no day. Where the words don't name a
day ("next month", "after the holidays") the day is marked assumed, and the reason is shown with it.

A suggested day that isn't one of my working days (settings.work_days) moves to my next working day, and says so. A
day I pick myself is kept as it is: that's saw/schedule.py's business, not this module's.
"""

import calendar
import re
from dataclasses import dataclass
from datetime import date, timedelta

WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
SHORT_DAYS = {"tue": 1, "tues": 1, "wed": 2, "weds": 2, "thu": 3, "thur": 3, "thurs": 3, "fri": 4}
MONTHS = {name: i for i, name in enumerate(calendar.month_name) if name} | {
    name: i for i, name in enumerate(calendar.month_abbr) if name} | {"sept": 9}
MONTHS = {k.lower(): v for k, v in MONTHS.items()}
NUMBERS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
           "nine": 9, "ten": 10, "a couple of": 2, "couple of": 2, "a few": 3, "few": 3}

_DAY = "|".join(WEEKDAYS + tuple(SHORT_DAYS))
_MONTH = "|".join(sorted(MONTHS, key=len, reverse=True))
_NUM = "|".join(sorted((re.escape(k) for k in NUMBERS), key=len, reverse=True)) + r"|\d{1,2}"
HOLIDAYS = re.compile(
    r"\b(?:after|post)[- ](?:the )?(?:holidays?|holiday season|festive season|silly season|break|christmas|xmas|new year)"
    r"|\b(?:in|into) the new year\b|\bnew year\b|\bafter (?:the )?(?:christmas|xmas) (?:break|holidays?)\b"
    r"|\b(?:early|start of|beginning of) (?:the )?new year\b")


@dataclass(frozen=True)
class Cue:
    day: date
    assumed: bool = False  # the words don't name this day: it's WorkStation's reading of them
    why: str | None = None  # how it was read, shown with the suggestion


def working(d: date, work_days) -> date:
    """d, or the next day after it that's one of my working days."""
    days = set(work_days or range(7))
    for _ in range(7):
        if d.weekday() in days:
            return d
        d += timedelta(days=1)
    return d


def _last_working(d: date, work_days) -> date:
    days = set(work_days or range(7))
    for _ in range(7):
        if d.weekday() in days:
            return d
        d -= timedelta(days=1)
    return d


def first_working_day(year: int, month: int, work_days) -> date:
    """My first working day of a month; in January, never New Year's Day."""
    return working(date(year, month, 2 if month == 1 else 1), work_days)


def _last_of(year: int, month: int, work_days) -> date:
    return _last_working(date(year, month, calendar.monthrange(year, month)[1]), work_days)


def _monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _clean(words: str) -> str:
    w = (words or "").lower().replace("’", "'").replace("–", "-")
    w = re.sub(r"[^\w' -]+", " ", w)
    return re.sub(r"\s+", " ", w).strip()


def _number(word: str) -> int | None:
    return int(word) if word.isdigit() else NUMBERS.get(word)


def _year_for(month: int, day: int, said: date, year: str | None) -> date | None:
    try:
        if year:
            return date(int(year), month, day)
        d = date(said.year, month, day)
        return d if d > said else date(said.year + 1, month, day)
    except ValueError:
        return None


def _month_cue(month: int, how: str, said: date, year: str | None, work_days) -> Cue | None:
    name = calendar.month_name[month]
    for y in ([int(year)] if year else [said.year, said.year + 1]):
        if how in ("mid", "middle of"):
            d, why = working(date(y, month, 15), work_days), f"the middle of {name}"
        elif how in ("late", "end of", "the end of"):
            d, why = _last_of(y, month, work_days), f"your last working day of {name}"
        else:
            d, why = first_working_day(y, month, work_days), f"your first working day of {name}"
        if d > said:
            return Cue(d, True, why)
    return None


def _raw(w: str, said: date, work_days) -> Cue | None:
    if m := re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", w):
        try:
            return Cue(date(int(m[1]), int(m[2]), int(m[3])))
        except ValueError:
            return None
    if HOLIDAYS.search(w):
        if said.month in (11, 12):
            return Cue(first_working_day(said.year + 1, 1, work_days), True, "your first working day after New Year")
        return None  # which holidays? no reading to go on
    if re.search(r"\bday after tomorrow\b", w):
        return Cue(said + timedelta(days=2))
    if re.search(r"\btomorrow\b", w):
        return Cue(said + timedelta(days=1))
    if re.search(r"\b(?:today|tonight|this (?:morning|afternoon|evening)|later today|end of (?:the )?day|eod)\b", w):
        return Cue(said)
    if re.search(r"\bweek after next\b", w):
        return Cue(working(_monday(said) + timedelta(days=14), work_days), True, "the start of the week after next")
    if m := re.search(rf"\b({_DAY}) (?:of )?next week\b", w):
        wd = WEEKDAYS.index(m[1]) if m[1] in WEEKDAYS else SHORT_DAYS[m[1]]
        return Cue(_monday(said) + timedelta(days=7 + wd))
    if m := re.search(r"\b(early|start of|beginning of|first thing|mid|middle of|late|later|end of|the end of)? ?next week\b", w):
        monday = _monday(said) + timedelta(days=7)
        if m[1] in ("mid", "middle of"):
            return Cue(working(monday + timedelta(days=2), work_days), True, "the middle of next week")
        if m[1] in ("late", "later", "end of", "the end of"):
            return Cue(_last_working(monday + timedelta(days=6), work_days), True, "the end of next week")
        return Cue(working(monday, work_days), True, "the start of next week")
    if re.search(r"\b(?:late|later|end of|the end of) (?:this|the) week\b", w):
        d = _last_working(_monday(said) + timedelta(days=6), work_days)
        return Cue(d, True, "the end of this week") if d > said else None
    if m := re.search(rf"\bnext ({_DAY})\b", w):
        wd = WEEKDAYS.index(m[1]) if m[1] in WEEKDAYS else SHORT_DAYS[m[1]]
        return Cue(_monday(said) + timedelta(days=7 + wd))
    for m in re.finditer(rf"\b(?:in )?(?:a )?(fortnight|{_NUM}) ?(days?|weeks?|months?)?( time)?( from now)?\b", w):
        n, unit = (2, "weeks") if m[1] == "fortnight" else (_number(m[1]), m[2])
        if not (n and unit and (m[0].startswith("in ") or m[3] or m[4])):
            continue  # "a coffee", "3 January": not a span of time from now
        if unit.startswith("day"):
            return Cue(said + timedelta(days=n))
        if unit.startswith("week"):
            return Cue(said + timedelta(weeks=n))
        month = said.month - 1 + n
        y, mo = said.year + month // 12, month % 12 + 1
        return Cue(date(y, mo, min(said.day, calendar.monthrange(y, mo)[1])))
    if re.search(r"\bnext month\b", w):
        y, mo = (said.year + 1, 1) if said.month == 12 else (said.year, said.month + 1)
        return Cue(first_working_day(y, mo, work_days), True, f"your first working day of {calendar.month_name[mo]}")
    if re.search(r"\b(?:end of|the end of) (?:the|this) month\b", w):
        d = _last_of(said.year, said.month, work_days)
        return Cue(d, True, "your last working day of the month") if d > said else None
    if m := re.search(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?(?: of)? ({_MONTH})(?: (\d{{4}}))?\b", w):
        d = _year_for(MONTHS[m[2]], int(m[1]), said, m[3])
        return Cue(d) if d else None
    if m := re.search(rf"\b({_MONTH}) (\d{{1,2}})(?:st|nd|rd|th)?\b(?: (\d{{4}}))?", w):
        d = _year_for(MONTHS[m[1]], int(m[2]), said, m[3])
        return Cue(d) if d else None
    for m in re.finditer(rf"\b(early|start of|beginning of|the start of|the beginning of|first week of|mid|middle of|late|"
                         rf"end of|the end of)? ?(?:in )?({_MONTH})(?: (\d{{4}}))?\b", w):
        if m[2] in ("may", "mar", "jun", "dec", "jan") and not (m[1] or m[3] or re.search(rf"\b(?:in|by|from|until) {m[2]}\b", w)):
            continue  # a bare "may" or "jan" is too likely a word or a name, not a month
        return _month_cue(MONTHS[m[2]], (m[1] or "").replace("the ", ""), said, m[3], work_days)
    if m := re.search(rf"\b(?:on |this |by )?({_DAY})\b", w):
        wd = WEEKDAYS.index(m[1]) if m[1] in WEEKDAYS else SHORT_DAYS[m[1]]
        return Cue(said + timedelta(days=(wd - said.weekday()) % 7 or 7))
    return None


def resolve(words: str | None, said: date, work_days=None, deadline: bool = False) -> Cue | None:
    """The day these words point at, read from the day they were said; None if they don't point at one.

    A day that isn't one of my working days moves to the next one, or for a deadline (an item's due date) to the one
    before, so the reminder comes in time."""
    w = _clean(words or "")
    if not w:
        return None
    # Two days offered ("Friday or Monday") is a choice to make, not a day; "next week or so" is still next week.
    parts = [p.strip() for p in re.split(r"\bor\b", w) if p.strip()]
    if len(parts) > 1 and len({c.day for p in parts if (c := _raw(p, said, work_days))}) > 1:
        return None
    cue = _raw(w, said, work_days)
    if cue is None:
        return None
    day = _last_working(cue.day, work_days) if deadline else working(cue.day, work_days)
    if day != cue.day:
        name = cue.day.strftime("%a %d %b").replace(" 0", " ")
        return Cue(day, True, f"{name} isn't one of your working days, so the {'one before' if deadline else 'next one'}")
    return cue
