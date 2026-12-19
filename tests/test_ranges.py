from decimal import Decimal
from pathlib import Path

import pytest
import yaml

from intake.answers import validate_answers
from intake.defaults import fill_defaults
from intake.gaps import compute_gaps
from pricing.apply import apply_pricing
from pricing.ranges import _estimate_class, _widened_affects, quote_range

KNOWLEDGE = Path(__file__).resolve().parent.parent / "knowledge"


def _load(path):
    return yaml.safe_load((KNOWLEDGE / path).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def tracker():
    return _load("archetypes/gps_tracker.yaml")


@pytest.fixture(scope="module")
def monitor():
    return _load("archetypes/air_quality_monitor.yaml")


@pytest.fixture(scope="module")
def rules():
    return _load("pricing/pricing_rules.yaml")


@pytest.fixture(scope="module")
def pt30(merged_catalog):
    gs = merged_catalog
    return next(p for p in gs["products"] if p["model"] == "NW-PT30"), gs["tiers"]


def _a(value):
    return {"status": "answered", "value": value}


UNKNOWN = {"status": "unknown"}

TRACKER_FULL = {
    "base_route": _a("major_change"),
    "stage": _a("mass_production"),
    "quantity": _a(1000),
    "firmware_owner": _a("customer_firmware"), "software_owner": _a("customer_software"),
    "industrial_design_owner": _a("acme_design"),
    "form_factor": _a("夹在衣领上"),
    "target_markets": _a(["us", "eu"]),
    "certification_owner": _a("acme"),
    "connectivity": _a("lte_m"),
    "water_resistance": _a("ip67"),
    "positioning": _a("gnss_wifi_lbs"),
    "runtime": _a("每天 8 小时"),
    "target_unit_price": _a("$60 以内"),
    "timeline": _a(10),
}


def _prepare(archetype, answers):
    assert validate_answers(archetype, answers) == []
    return compute_gaps(archetype, answers), fill_defaults(archetype, answers)


def _quote(archetype, answers, rules, pt30):
    gaps, req = _prepare(archetype, answers)
    product, tiers = pt30
    result = apply_pricing(req.values, product, tiers, rules, None, req.defaulted)
    return quote_range(result, gaps, req, archetype, rules)


@pytest.mark.parametrize(
    "over, expect",
    [
        ({}, "class_3"),
        ({"base_route": _a("white_label")}, None),
        ({"water_resistance": UNKNOWN}, "class_4"),
        ({"stage": UNKNOWN}, "class_5"),
        ({"connectivity": None}, "class_5"),
    ],
)
def test_estimate_class(tracker, over, expect):
    answers = {**TRACKER_FULL, **over}
    answers = {k: v for k, v in answers.items() if v is not None}
    assert _estimate_class(*_prepare(tracker, answers)) == expect


def test_class_4_custom_route(tracker, rules, pt30):
    q = _quote(tracker, {**TRACKER_FULL, "target_markets": UNKNOWN}, rules, pt30)
    assert q.estimate_class == "class_4"
    assert q.widened == ["nre", "tooling", "certification", "lead_time"]
    assert (q.unit_price_low_usd, q.unit_price_high_usd) == (Decimal("27.50"), Decimal("27.50"))
    assert q.one_time_rule_ranges == {"tooling": (Decimal("7600.00"), Decimal("12350.00"))}
    assert (q.one_time_low_usd, q.one_time_high_usd) == (Decimal("7600.00"), Decimal("12350.00"))
    assert q.widths_estimated is True


def test_only_affected_lines_widen(tracker, rules, pt30):
    q = _quote(tracker, {**TRACKER_FULL, "base_route": _a("white_label"), "certification_owner": UNKNOWN}, rules, pt30)
    assert q.widened == ["certification", "lead_time"]
    assert q.one_time_rule_ranges["branding"] == (Decimal("450"), Decimal("450"))
    assert q.one_time_rule_ranges["certification"] == (Decimal("8560.00"), Decimal("13910.00"))
    assert (q.unit_price_low_usd, q.unit_price_high_usd) == (Decimal("28.30"), Decimal("28.30"))
    q = _quote(tracker, {**TRACKER_FULL, "base_route": _a("white_label"), "target_markets": UNKNOWN}, rules, pt30)
    assert "certification" not in q.one_time_rule_ranges


def test_unit_price_widens(tracker, rules, pt30):
    q = _quote(tracker, {**TRACKER_FULL, "base_route": _a("minor_change"), "water_resistance": UNKNOWN}, rules, pt30)
    assert q.estimate_class == "class_4"
    assert q.widened == ["unit_price", "nre", "tooling", "lead_time"]
    assert (q.unit_price_low_usd, q.unit_price_high_usd) == (Decimal("22.64"), Decimal("36.79"))


def test_off_the_shelf_unit_price_not_widened(tracker, rules, pt30):
    q = _quote(tracker, {**TRACKER_FULL, "base_route": _a("white_label"), "water_resistance": UNKNOWN}, rules, pt30)
    assert q.estimate_class == "class_4"
    assert q.widened == []
    assert q.unit_price_low_usd == q.unit_price_high_usd == Decimal("28.30")


def test_class_3_custom_full(tracker, rules, pt30):
    q = _quote(tracker, TRACKER_FULL, rules, pt30)
    assert q.estimate_class == "class_3"
    assert q.widened == ["nre", "tooling", "lead_time"]
    assert q.one_time_rule_ranges["certification"] == (Decimal("10700"), Decimal("10700"))
    assert q.one_time_rule_ranges["tooling"] == (Decimal("8550.00"), Decimal("10925.00"))


def test_no_range_white_label(tracker, rules, pt30):
    q = _quote(tracker, {**TRACKER_FULL, "base_route": _a("white_label")}, rules, pt30)
    assert (q.estimate_class, q.widened, q.widths_estimated) == (None, [], False)
    assert q.unit_price_low_usd == q.unit_price_high_usd == Decimal("28.30")
    assert q.one_time_low_usd == q.one_time_high_usd == Decimal("11150")


def test_no_range_as_is(tracker, rules, pt30):
    q = _quote(tracker, {**TRACKER_FULL, "base_route": _a("as_is")}, rules, pt30)
    assert (q.estimate_class, q.widened, q.widths_estimated) == (None, [], False)
    assert q.unit_price_low_usd == q.unit_price_high_usd == Decimal("27.50")
    assert q.one_time_low_usd == q.one_time_high_usd == Decimal("0")


def test_optional_gaps_do_not_widen(tracker):
    gaps, req = _prepare(tracker, {**TRACKER_FULL, "base_route": _a("white_label"), "water_resistance": UNKNOWN})
    assert {"enclosure", "packaging"} <= {g.key for g in gaps.gaps}
    gaps, req = _prepare(tracker, {**TRACKER_FULL, "base_route": _a("white_label"), "target_markets": UNKNOWN})
    assert "unit_price" not in _widened_affects(tracker, gaps, req)


def test_range_field_not_widened(tracker):
    gaps, req = _prepare(tracker, {**TRACKER_FULL, "base_route": _a("white_label"), "quantity": UNKNOWN})
    assert req.ranges == {"quantity": (500, 5000)}
    assert _widened_affects(tracker, gaps, req) == []


def test_split_field_not_widened(monitor):
    answers = {
        "system_composition": UNKNOWN,
        "base_route": _a("white_label"),
        "stage": _a("mass_production"),
        "quantity": _a(1000),
        "firmware_owner": _a("stock_firmware"), "software_owner": _a("stock_software"),
        "readings_mode": _a("cloud"),
        "phone_dependency": _a("phone_required"),
        "local_storage": _a("none"),
        "sensor_calibration": _a("licensed"),
        "target_markets": _a(["us"]),
        "certification_owner": _a("acme"),
        "runtime": _a("4 小时"),
        "target_unit_price": _a("$80 以内"),
        "timeline": _a(8),
    }
    gaps, req = _prepare(monitor, answers)
    assert "system_composition" in req.splits
    assert _estimate_class(gaps, req) == "class_5"
    assert _widened_affects(monitor, gaps, req) == []
