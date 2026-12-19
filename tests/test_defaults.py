from pathlib import Path

import pytest
import yaml

from intake.answers import validate_answers
from intake.defaults import fill_defaults
from pricing.apply import apply_pricing

KNOWLEDGE = Path(__file__).resolve().parent.parent / "knowledge"


def _load(name):
    return yaml.safe_load((KNOWLEDGE / "archetypes" / f"{name}.yaml").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def tracker():
    return _load("gps_tracker")


@pytest.fixture(scope="module")
def monitor():
    return _load("air_quality_monitor")


def _a(value):
    return {"status": "answered", "value": value}


UNKNOWN = {"status": "unknown"}


def _fill(archetype, answers):
    assert validate_answers(archetype, answers) == []
    return fill_defaults(archetype, answers)


def test_every_kind(monitor):
    answers = {
        "system_composition": UNKNOWN,
        "stage": _a("prototype"),
        "quantity": UNKNOWN,
        "phone_dependency": _a("standalone"),
        "sensor_calibration": UNKNOWN,
        "target_markets": _a(["us"]),
        "timeline": _a(8),
    }
    r = _fill(monitor, answers)
    assert list(r.values) == [f["key"] for f in monitor["required_fields"]]
    assert {k: v for k, v in r.values.items() if v is not None} == {
        "stage": "prototype",
        "firmware_owner": "stock_firmware",
        "industrial_design_owner": "acme_design",
        "readings_mode": "cloud",
        "phone_dependency": "standalone",
        "local_storage": "none",
        "target_markets": ["us"],
        "certification_owner": "acme",
        "sample_grade": "a_functional",
        "timeline": 8,
    }
    assert r.defaulted == ["firmware_owner", "readings_mode", "local_storage", "certification_owner", "sample_grade", "industrial_design_owner"]
    assert r.ranges == {"quantity": (500, 5000)}
    assert r.splits == {"system_composition": ["single_unit", "hub_plus_nodes"],
                        "sensor_calibration": ["licensed", "in_house"]}
    assert list(r.unresolved) == ["base_route", "software_owner"]
    assert "single_unit -> minor_change" in r.unresolved["base_route"]
    assert "hub_plus_nodes -> no single value" in r.unresolved["software_owner"]
    assert r.values["room_sensors"] is None


def test_by_field_follows_answer(monitor):
    r = _fill(monitor, {"system_composition": _a("single_unit")})
    assert (r.values["base_route"], r.values["software_owner"]) == ("minor_change", "stock_software")
    assert {"base_route", "software_owner"} <= set(r.defaulted)


def test_by_field_null_branch(monitor):
    r = _fill(monitor, {"system_composition": _a("hub_plus_nodes")})
    assert r.values["base_route"] == "new_design"
    assert r.values["software_owner"] is None
    assert r.unresolved == {"software_owner": "no single value when system_composition is hub_plus_nodes"}
    assert r.values["room_sensors"] == "co2_only"


def test_answer_beats_default(tracker):
    r = _fill(tracker, {"target_markets": _a(["other"]), "quantity": _a(300)})
    assert r.values["target_markets"] == ["other"]
    assert r.values["quantity"] == 300
    assert "quantity" not in r.ranges
    assert "target_markets" not in r.defaulted


def test_customer_range(tracker):
    req = _fill(tracker, {"quantity": _a({"min": 500, "max": 1000})})
    assert req.values["quantity"] is None
    assert req.ranges == {"quantity": (500, 1000)}
    assert "quantity" not in req.defaulted


def test_customer_tiers(tracker):
    req = _fill(tracker, {"quantity": _a([100, 500, 2000, 10000])})
    assert req.values["quantity"] is None
    assert req.ranges == {"quantity": (100, 500, 2000, 10000)}
    assert "quantity" not in req.defaulted


def test_tracker_unresolved(tracker):
    r = _fill(tracker, {})
    assert list(r.unresolved) == ["base_route", "connectivity"]
    assert r.values["packaging"] is None
    assert r.values["target_markets"] == ["us"]


def test_default_list_is_a_copy(tracker):
    r = _fill(tracker, {})
    r.values["target_markets"].append("other")
    assert _fill(tracker, {}).values["target_markets"] == ["us"]


def test_values_feed_apply_pricing(tracker, merged_catalog):
    rules = yaml.safe_load((KNOWLEDGE / "pricing" / "pricing_rules.yaml").read_text(encoding="utf-8"))
    gs = merged_catalog
    product = next(p for p in gs["products"] if p["model"] == "NW-PT30")
    r = _fill(tracker, {"base_route": _a("white_label"), "stage": _a("mass_production"), "quantity": _a(1000)})
    result = apply_pricing(r.values, product, gs["tiers"], rules, None, r.defaulted)
    cert = next(ln for ln in result.lines if ln.key == "certification")
    assert (cert.status, cert.one_time_usd) == ("reference", 4200)
    assert "target_markets" in r.defaulted and result.one_time_usd == 450


def test_as_is_skipped_fields(tracker):
    r = _fill(tracker, {"base_route": _a("as_is"), "quantity": _a(500)})
    assert r.values["stage"] == "mass_production"
    assert r.values["connectivity"] is None and r.values["target_markets"] is None
    assert r.defaulted == [] and r.unresolved == {} and r.splits == {}
    r = _fill(tracker, {"base_route": _a("as_is"), "stage": _a("samples")})
    assert r.values["stage"] == "mass_production"
