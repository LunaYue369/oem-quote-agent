"""Convert what the customer said about timing into weeks.

The model only copies numbers and units into fixed slots; the arithmetic is done here.
"""

import calendar
import datetime as dt
import math

UNIT_DAYS = {"day": 1, "week": 7, "month": 30}

PART_DAY = {"start": 1, "mid": 15}


def _positive_number(value: object) -> bool:
    """True for a positive number (booleans excluded)."""
    return not isinstance(value, bool) and isinstance(value, (int, float)) and value > 0


def _target_date(said: dict, today: dt.date) -> dt.date | None:
    """Resolve a date-style statement to a calendar date, or None."""
    month = said["month"]
    if isinstance(month, bool) or not isinstance(month, int) or not 1 <= month <= 12:
        return None

    day = said["day"]
    if day is None:
        day = PART_DAY.get(said["part"])

    year = said["year"]
    guessed = year is None
    if guessed:
        year = today.year

    try:
        last = day is None
        target = dt.date(year, month, calendar.monthrange(year, month)[1] if last else day)
    except (TypeError, ValueError):
        return None

    if guessed and target <= today:
        year += 1
        try:
            target = dt.date(year, month, calendar.monthrange(year, month)[1] if last else day)
        except ValueError:
            return None
    return target


def weeks_from_said(said: dict, today: dt.date) -> int | None:
    """Convert the model-filled timing slots into weeks from today, or None."""
    kind = said.get("kind")
    if kind == "duration":
        if not _positive_number(said["amount"]) or said["unit"] not in UNIT_DAYS:
            return None
        days = said["amount"] * UNIT_DAYS[said["unit"]]
    elif kind == "date":
        target = _target_date(said, today)
        if target is None or target <= today:
            return None
        days = (target - today).days
    else:
        return None

    return math.ceil(days / 7)
