from pathlib import Path

import pytest
import yaml

from intake.answers import answer_state, validate_answers

ARCHETYPES = Path(__file__).resolve().parent.parent / "knowledge" / "archetypes"


@pytest.fixture(scope="module")
def tracker():
    return yaml.safe_load((ARCHETYPES / "gps_tracker.yaml").read_text(encoding="utf-8"))


def _a(value):
    return {"status": "answered", "value": value}


UNKNOWN = {"status": "unknown"}


def test_answer_state():
    answers = {"quantity": _a(300), "target_markets": UNKNOWN}
    assert answer_state(answers, "quantity") == "answered"
    assert answer_state(answers, "target_markets") == "unknown"
    assert answer_state(answers, "packaging") == "not_asked"


def test_empty_answers_ok(tracker):
    assert validate_answers(tracker, {}) == []


def test_every_type_ok(tracker):
    answers = {
        "base_route": _a("white_label"),
        "target_markets": _a(["us", "eu"]),
        "quantity": _a(300),
        "sample_quantity": _a(5),
        "timeline": _a(7),
        "runtime": _a("每天用 8 小时，至少撑 3 天"),
        "water_resistance": UNKNOWN,
    }
    assert validate_answers(tracker, answers) == []


def test_every_archetype_accepts_pricing_answers():
    answers = {"base_route": _a("white_label"), "stage": _a("mass_production"), "quantity": _a(1000),
               "target_markets": _a(["us"]), "timeline": _a(7)}
    for f in sorted(ARCHETYPES.glob("*.yaml")):
        assert validate_answers(yaml.safe_load(f.read_text(encoding="utf-8")), answers) == [], f.stem


def test_quantity_range_ok(tracker):
    assert validate_answers(tracker, {"quantity": _a({"min": 500, "max": 1000})}) == []
    assert validate_answers(tracker, {"quantity": _a([100, 500, 2000, 10000, 50000])}) == []
    assert validate_answers(tracker, {"quantity": _a([500, 1000])}) == []


@pytest.mark.parametrize(
    "key, ans, expect",
    [
        ("colour", _a("红色"), "is not a required field of gps_tracker"),
        ("quantity", {"status": "not_asked"}, "must be answered or unknown"),
        ("quantity", {"status": "skipped"}, "must be answered or unknown"),
        ("quantity", 300, "must be answered or unknown"),
        ("quantity", {"status": "answered"}, "may only have the keys"),
        ("quantity", {"status": "unknown", "value": 300}, "may only have the keys"),
        ("quantity", {"status": "unknown", "said_by": "user"}, "said_by of quantity must be"),
        ("quantity", {"status": "unknown", "said_by": "customer", "value": 300}, "may only have the keys"),
        ("quantity", {"status": "answered", "value": 300, "said_by": "customer"}, "may only have the keys"),
        ("quantity", {"status": "answered", "value": 300, "note": "大概"}, "may only have the keys"),
        ("base_route", _a("white-label"), "must be one of these options"),
        ("base_route", _a(["white_label"]), "must be one of these options"),
        ("target_markets", _a([]), "must be a non-empty list"),
        ("target_markets", _a("us"), "must be a non-empty list"),
        ("target_markets", _a(["us", "jp"]), "values outside the options"),
        ("target_markets", _a(["us", "us"]), "duplicate options"),
        ("sample_quantity", _a("5"), "must be a positive integer"),
        ("sample_quantity", _a(-5), "must be a positive integer"),
        ("sample_quantity", _a(2.5), "must be a positive integer"),
        ("sample_quantity", _a(True), "must be a positive integer"),
        ("sample_quantity", _a({"min": 3, "max": 5}), "must be a positive integer"),
        ("quantity", _a("300"), "must be a positive integer, a range"),
        ("quantity", _a(0), "must be a positive integer, a range"),
        ("quantity", _a(True), "must be a positive integer, a range"),
        ("quantity", _a({"min": 1000, "max": 500}), "must be a positive integer, a range"),
        ("quantity", _a({"min": 500, "max": 500}), "must be a positive integer, a range"),
        ("quantity", _a({"min": 500}), "must be a positive integer, a range"),
        ("quantity", _a({"min": 500, "max": 1000, "note": "大概"}), "must be a positive integer, a range"),
        ("quantity", _a({"min": 0, "max": 1000}), "must be a positive integer, a range"),
        ("quantity", _a({"min": "500", "max": 1000}), "must be a positive integer, a range"),
        ("quantity", _a({"min": True, "max": 1000}), "must be a positive integer, a range"),
        ("quantity", _a([500]), "must be a positive integer, a range"),
        ("quantity", _a([1000, 500]), "must be a positive integer, a range"),
        ("quantity", _a([500, 500]), "must be a positive integer, a range"),
        ("quantity", _a([100, "500"]), "must be a positive integer, a range"),
        ("quantity", _a([0, 500]), "must be a positive integer, a range"),
        ("quantity", _a([]), "must be a positive integer, a range"),
        ("timeline", _a(0), "must be a positive integer"),
        ("timeline", _a("6 周"), "must be a positive integer"),
        ("runtime", _a(""), "must be non-empty text"),
        ("runtime", _a("   "), "must be non-empty text"),
        ("runtime", _a(8), "must be non-empty text"),
    ],
)
def test_bad_answer(tracker, key, ans, expect):
    problems = validate_answers(tracker, {key: ans})
    assert len(problems) == 1 and expect in problems[0], problems


def test_lists_all_problems(tracker):
    answers = {"quantity": _a("300"), "colour": _a("红色"), "timeline": _a(0), "base_route": _a("white_label")}
    assert len(validate_answers(tracker, answers)) == 3
