"""Schedule (#11): the day a follow-up's words point at, worked out by code from the day they were said."""

from datetime import date

import pytest

from saw.schedule_dates import first_working_day, resolve

TUE = date(2026, 12, 8)  # a Tuesday
WEEK = [0, 1, 2, 3, 4]


@pytest.mark.parametrize("words, day", [
    ("tomorrow", date(2026, 12, 9)),
    ("the day after tomorrow", date(2026, 12, 10)),
    ("today", TUE),
    ("Thursday", date(2026, 12, 10)),
    ("on Thursday", date(2026, 12, 10)),
    ("next Thursday", date(2026, 12, 17)),
    ("Thursday next week", date(2026, 12, 17)),
    ("next Friday", date(2026, 12, 18)),
    ("by Fri", date(2026, 12, 11)),
    ("next week", date(2026, 12, 14)),
    ("early next week", date(2026, 12, 14)),
    ("end of next week", date(2026, 12, 18)),
    ("the week after next", date(2026, 12, 21)),
    ("end of the week", date(2026, 12, 11)),
    ("in two weeks", date(2026, 12, 22)),
    ("in a couple of weeks", date(2026, 12, 22)),
    ("in a fortnight", date(2026, 12, 22)),
    ("2 weeks from now", date(2026, 12, 22)),
    ("in 3 days", date(2026, 12, 11)),
    ("in a week", date(2026, 12, 15)),
    ("grab a coffee in two weeks", date(2026, 12, 22)),
    ("next month", date(2027, 1, 4)),
    ("early January", date(2027, 1, 4)),
    ("in January", date(2027, 1, 4)),
    ("mid January", date(2027, 1, 15)),
    ("end of January", date(2027, 1, 29)),
    ("in May", date(2027, 5, 3)),
    ("2026-12-11", date(2026, 12, 11)),
    ("15 January", date(2027, 1, 15)),
    ("January 15th", date(2027, 1, 15)),
])
def test_clear_words_get_a_day(words, day):
    cue = resolve(words, TUE, WEEK)
    assert cue is not None and cue.day == day


@pytest.mark.parametrize("words", ["after the holidays", "After the holidays.", "in the new year", "after Christmas",
                                   "grab a coffee in Brisbane after the holidays", "after the break"])
def test_after_the_holidays_in_december_is_my_first_working_day_of_january(words):
    cue = resolve(words, TUE, WEEK)
    # 1 January 2027 is a Friday (New Year's Day, never used); the 2nd and 3rd are a weekend.
    assert cue.day == date(2027, 1, 4)
    assert cue.assumed and "New Year" in cue.why


def test_after_the_holidays_said_outside_november_and_december_gets_no_day():
    assert resolve("after the holidays", date(2027, 3, 10), WEEK) is None


@pytest.mark.parametrize("words", ["soon", "at some point", "later", "when things calm down", "we may catch up", "", None,
                                   "a coffee", "Jan said she'd call"])
def test_vague_words_get_no_day(words):
    assert resolve(words, TUE, WEEK) is None


def test_a_named_day_off_moves_to_my_next_working_day_and_says_why():
    cue = resolve("3 January", TUE, WEEK)  # a Sunday
    assert cue.day == date(2027, 1, 4) and cue.assumed and "Sun 3 Jan" in cue.why
    assert resolve("Saturday", TUE, WEEK).day == date(2026, 12, 14)


def test_a_deadline_on_a_day_off_moves_back_so_the_reminder_is_in_time():
    cue = resolve("2026-12-12", TUE, WEEK, deadline=True)  # a Saturday
    assert cue.day == date(2026, 12, 11) and cue.assumed


def test_a_weekday_said_on_that_weekday_is_the_next_one():
    assert resolve("Thursday", date(2026, 12, 10), WEEK).day == date(2026, 12, 17)


def test_my_own_working_week_is_used():
    sun_to_thu = [6, 0, 1, 2, 3]
    assert resolve("Friday", TUE, sun_to_thu).day == date(2026, 12, 13)  # Friday off: the Sunday after
    assert first_working_day(2027, 1, sun_to_thu) == date(2027, 1, 3)


def test_next_month_in_december_skips_new_years_day():
    assert resolve("next month", date(2026, 11, 20), WEEK).day == date(2026, 12, 1)
    assert first_working_day(2029, 1, WEEK) == date(2029, 1, 2)  # 1 January 2029 is a Monday


def test_two_days_offered_is_a_choice_not_a_day():
    assert resolve("Friday or Monday", TUE, WEEK) is None
    assert resolve("next week or so", TUE, WEEK).day == date(2026, 12, 14)
