"""Background bookings: timed calendar events too long to be meetings.

Someone sometimes books a "weekly series" as one event running for weeks. It overlaps every hour of every day,
so treating it as a meeting makes the whole calendar look busy. Like an all-day event, it's shown as context
but never counted as a meeting or as busy time.
"""

from datetime import timedelta

from .models import Event
from .text import aware

BACKGROUND_HOURS = 10
BACKGROUND_AFTER = timedelta(hours=BACKGROUND_HOURS)


def is_background(e: Event) -> bool:
    """A timed (not all-day) event longer than 10 hours.

    An event that runs across more than one local day is already longer than 10 hours. One that only crosses
    midnight, like a 2-hour meeting from 11pm to 1am, is still a normal meeting: anything up to 10 hours is.
    """
    if e.all_day or e.start is None or e.end is None:
        return False
    return aware(e.end) - aware(e.start) > BACKGROUND_AFTER
