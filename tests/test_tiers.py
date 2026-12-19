from decimal import Decimal

import pytest

from pricing.tiers import lookup_unit_price


@pytest.fixture(scope="module")
def gs(merged_catalog):
    data = merged_catalog
    return {"tiers": data["tiers"], "by_model": {p["model"]: p for p in data["products"]}}


def _lookup(gs, model, qty):
    return lookup_unit_price(gs["by_model"][model], gs["tiers"], qty)


def test_exact_tier(gs):
    r = _lookup(gs, "NW-PT30", 500)
    assert r.unit_price_usd == Decimal("30.50")
    assert (r.reached_tier, r.priced_tier, r.flags) == ("q500", "q500", [])


def test_inside_sample_range(gs):
    for qty in (1, 30, 50):
        r = _lookup(gs, "NW-PT30", qty)
        assert r.unit_price_usd == Decimal("44.00")
        assert r.flags == []


def test_between_tiers_uses_reached_tier(gs):
    r = _lookup(gs, "NW-PT30", 300)
    assert r.unit_price_usd == Decimal("35.50")
    assert (r.reached_tier, r.priced_tier, r.flags) == ("q200", "q200", ["between_tiers"])


def test_between_sample_and_first_tier(gs):
    r = _lookup(gs, "NW-PT30", 120)
    assert r.unit_price_usd == Decimal("44.00")
    assert (r.reached_tier, r.flags) == ("sample", ["between_tiers", "beyond_sample_range"])


def test_beyond_sample_range_only_when_reached_sample(gs):
    assert "beyond_sample_range" not in _lookup(gs, "NW-PT30", 300).flags
    assert "beyond_sample_range" not in _lookup(gs, "NW-AQ10", 300).flags


def test_exact_max_tier_is_not_above(gs):
    r = _lookup(gs, "NW-PT30", 5000)
    assert r.unit_price_usd == Decimal("24.50")
    assert r.flags == []


def test_above_max_tier(gs):
    r = _lookup(gs, "NW-PT30", 10000)
    assert r.unit_price_usd == Decimal("24.50")
    assert (r.reached_tier, r.priced_tier, r.flags) == ("q5000", "q5000", ["above_max_tier"])


def test_missing_tier_falls_back(gs):
    r = _lookup(gs, "NW-AQ10", 300)
    assert r.unit_price_usd == Decimal("68.00")
    assert (r.reached_tier, r.priced_tier) == ("q200", "sample")
    assert r.flags == ["between_tiers", "tier_price_missing"]


def test_missing_tier_exact_quantity(gs):
    r = _lookup(gs, "NW-AQ10", 200)
    assert r.unit_price_usd == Decimal("68.00")
    assert r.flags == ["tier_price_missing"]


def test_above_max_tier_and_missing(gs):
    product = {
        "model": "FAKE-02",
        "prices_usd": {"sample": "90.00", "q200": "60.00", "q500": "45.00", "q1000": "35.00", "q2000": "30.00", "q5000": None},
    }
    r = lookup_unit_price(product, gs["tiers"], 8000)
    assert r.unit_price_usd == Decimal("30.00")
    assert (r.reached_tier, r.priced_tier) == ("q5000", "q2000")
    assert r.flags == ["above_max_tier", "tier_price_missing"]


def test_no_price_at_or_below(gs):
    product = {
        "model": "FAKE-01",
        "prices_usd": {"sample": None, "q200": None, "q500": "40.00", "q1000": "35.00", "q2000": "30.00", "q5000": "25.00"},
    }
    r = lookup_unit_price(product, gs["tiers"], 100)
    assert r.unit_price_usd is None
    assert (r.reached_tier, r.priced_tier) == ("sample", None)
    assert r.flags == ["between_tiers", "tier_price_missing"]


def test_quantity_must_be_positive(gs):
    with pytest.raises(ValueError):
        _lookup(gs, "NW-PT30", 0)
