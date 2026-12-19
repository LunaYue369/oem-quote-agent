import datetime as dt

import pytest

from intake.timeline import weeks_from_said

TODAY = dt.date(2026, 10, 5)


def _dur(amount, unit):
    return {"kind": "duration", "amount": amount, "unit": unit}


def _date(month, *, year=None, day=None, part=None):
    return {"kind": "date", "year": year, "month": month, "day": day, "part": part}


@pytest.mark.parametrize(
    "said, weeks",
    [
        (_dur(3, "month"), 13),
        (_dur(6, "week"), 6),
        (_dur(45, "day"), 7),
        (_dur(3, "day"), 1),
        (_dur(1.5, "month"), 7),
        (_date(11, part="end"), 8),
        (_date(11), 8),
        (_date(11, part="start"), 4),
        (_date(11, part="mid"), 6),
        (_date(11, day=15, part="end"), 6),
        (_date(1, year=2027, day=15), 15),
        (_date(3), 26),
        (_date(10, day=5), 53),
        (_date(2, part="end"), 21),
    ],
)
def test_weeks(said, weeks):
    assert weeks_from_said(said, TODAY) == weeks


@pytest.mark.parametrize(
    "said",
    [
        _dur(0, "month"),
        _dur(-1, "week"),
        _dur("3", "month"),
        _dur(True, "week"),
        _dur(3, "year"),
        _date(13),
        _date(0),
        _date(2, day=30),
        _date(11, year="明年"),
        {"kind": "soon"},
        _date(9, year=2026, part="end"),
        _date(10, year=2026, day=5),
    ],
)
def test_cannot_convert(said):
    assert weeks_from_said(said, TODAY) is None
