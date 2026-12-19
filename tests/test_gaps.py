from pathlib import Path

import pytest
import yaml

from intake.answers import validate_answers
from intake.gaps import MAX_GAPS_PER_ASK, compute_gaps

ARCHETYPES = Path(__file__).resolve().parent.parent / "knowledge" / "archetypes"


def _load(name):
    return yaml.safe_load((ARCHETYPES / f"{name}.yaml").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def tracker():
    return _load("gps_tracker")


@pytest.fixture(scope="module")
def monitor():
    return _load("air_quality_monitor")


def _a(value):
    return {"status": "answered", "value": value}


UNKNOWN = {"status": "unknown"}

TRACKER_BLOCKING = {
    "base_route": _a("white_label"),
    "stage": _a("mass_production"),
    "quantity": _a(300),
    "firmware_owner": _a("customer_firmware"), "software_owner": _a("customer_software"),
}

TRACKER_CAN_QUOTE = {**TRACKER_BLOCKING, "target_markets": _a(["us", "eu"]), "certification_owner": _a("acme")}


def _gaps(archetype, answers):
    assert validate_answers(archetype, answers) == []
    return compute_gaps(archetype, answers)


def test_nothing_answered(tracker):
    g = _gaps(tracker, {})
    assert len(g.gaps) == 18
    assert all(x.state == "not_asked" for x in g.gaps)
    assert g.can_quote is False
    assert g.next_questions == ["base_route", "quantity", "timeline"]


def test_blocking_first_then_important(tracker):
    answers = {k: TRACKER_BLOCKING[k] for k in ("base_route", "stage", "quantity")}
    g = _gaps(tracker, answers)
    assert g.can_quote is False
    assert g.next_questions == ["firmware_owner", "software_owner", "target_markets"]


def test_all_blocking_answered_can_quote(tracker):
    g = _gaps(tracker, TRACKER_BLOCKING)
    assert g.can_quote is False
    assert g.next_questions == ["target_markets", "certification_owner", "form_factor"]
    g = _gaps(tracker, TRACKER_CAN_QUOTE)
    assert g.can_quote is True
    assert g.next_questions == ["form_factor", "connectivity", "water_resistance"]
    assert all(x.criticality != "blocking" for x in g.gaps)


def test_ask_before_quote_unknown_does_not_block(tracker):
    g = _gaps(tracker, {**TRACKER_BLOCKING, "target_markets": UNKNOWN, "certification_owner": UNKNOWN})
    assert g.can_quote is True
    assert g.next_questions == ["form_factor", "connectivity", "water_resistance"]
    assert {("target_markets", "important", "unknown"), ("certification_owner", "important", "unknown")} <= {
        (x.key, x.criticality, x.state) for x in g.gaps
    }
    assert _gaps(tracker, {**TRACKER_BLOCKING, "target_markets": _a(["us"])}).can_quote is False


def test_ask_before_quote_not_forced_when_route_unknown(tracker):
    g = _gaps(tracker, {**TRACKER_BLOCKING, "base_route": UNKNOWN})
    assert g.can_quote is True
    assert g.next_questions == ["form_factor", "target_markets", "certification_owner"]


def test_blocking_unknown_does_not_block(tracker):
    answers = {**TRACKER_CAN_QUOTE, "quantity": UNKNOWN}
    g = _gaps(tracker, answers)
    assert g.can_quote is True
    assert "quantity" not in g.next_questions
    qty = next(x for x in g.gaps if x.key == "quantity")
    assert (qty.criticality, qty.state) == ("blocking", "unknown")


def test_unknown_not_asked_again(tracker):
    g = _gaps(tracker, {**TRACKER_BLOCKING, "target_markets": UNKNOWN})
    assert "target_markets" in [x.key for x in g.gaps]
    assert g.next_questions == ["certification_owner", "form_factor", "connectivity"]


def test_record_only_never_a_gap(tracker, monitor):
    for archetype in (tracker, monitor):
        g = _gaps(archetype, {})
        assert "certifications" not in [x.key for x in g.gaps] + g.next_questions + g.not_applicable
        owner = next(x for x in g.gaps if x.key == "certification_owner")
        assert owner.criticality == "important"
    assert _gaps(tracker, TRACKER_BLOCKING).next_questions == ["target_markets", "certification_owner", "form_factor"]
    g = _gaps(tracker, {**TRACKER_BLOCKING, "certification_owner": _a("customer"), "certifications": _a(["fcc", "bqb"])})
    assert "certification_owner" not in [x.key for x in g.gaps] and "certifications" not in [x.key for x in g.gaps]
    g = _gaps(tracker, {"base_route": _a("as_is"), "quantity": _a(300)})
    assert {"target_markets", "certification_owner", "certifications"} <= set(g.not_applicable)


def test_optional_never_asked(tracker):
    answers = {
        "certification_owner": _a("acme"),
        **TRACKER_BLOCKING,
        "form_factor": _a("夹在衣领上"),
        "target_markets": _a(["us"]),
        "connectivity": _a("lte_m"),
        "water_resistance": _a("ip67"),
        "positioning": _a("gnss_wifi_lbs"),
        "runtime": _a("每天 8 小时"),
        "target_unit_price": _a("$60 以内"),
        "timeline": _a(7),
    }
    g = _gaps(tracker, answers)
    assert [x.key for x in g.gaps] == ["key_components", "enclosure", "packaging"]
    assert all(x.criticality == "optional" for x in g.gaps)
    assert g.next_questions == []
    assert g.can_quote is True


def test_gap_carries_affects(tracker):
    g = _gaps(tracker, {})
    markets = next(x for x in g.gaps if x.key == "target_markets")
    assert markets.affects == ["certification", "lead_time"]


@pytest.mark.parametrize(
    "composition, room_sensors_asked",
    [
        (_a("single_unit"), False),
        (_a("hub_plus_nodes"), True),
        (None, False),
        (UNKNOWN, False),
    ],
)
def test_ask_when(monitor, composition, room_sensors_asked):
    answers = {} if composition is None else {"system_composition": composition}
    g = _gaps(monitor, answers)
    assert ("room_sensors" in [x.key for x in g.gaps]) is room_sensors_asked
    assert ("room_sensors" in g.not_applicable) is (not room_sensors_asked)


@pytest.mark.parametrize(
    "stage, grade_counted",
    [
        (_a("samples"), True),
        (_a("prototype"), True),
        (_a("mass_production"), False),
        (None, False),
        (UNKNOWN, False),
    ],
)
def test_ask_when_sample_grade(monitor, stage, grade_counted):
    answers = {} if stage is None else {"stage": stage}
    g = _gaps(monitor, answers)
    assert ("sample_grade" in [x.key for x in g.gaps]) is grade_counted
    assert ("sample_grade" in g.not_applicable) is (not grade_counted)


def test_both_conditions_off(monitor):
    g = _gaps(monitor, {"system_composition": _a("single_unit"), "stage": _a("mass_production")})
    assert g.not_applicable == ["room_sensors", "sample_grade"]


def test_ask_when_question_reaches_room_sensors(monitor):
    answers = {
        "system_composition": _a("hub_plus_nodes"),
        "base_route": _a("new_design"),
        "stage": _a("prototype"),
        "quantity": _a(500),
        "firmware_owner": _a("stock_firmware"), "software_owner": _a("acme_app"),
        "industrial_design_owner": _a("acme_design"),
        "readings_mode": _a("cloud"),
        "phone_dependency": _a("phone_required"),
        "local_storage": _a("none"),
        "sensor_calibration": _a("licensed"),
    }
    assert _gaps(monitor, answers).next_questions == ["target_markets", "certification_owner", "room_sensors"]


def test_never_more_than_max(tracker, monitor):
    for a in (tracker, monitor):
        assert len(compute_gaps(a, {}).next_questions) == MAX_GAPS_PER_ASK


@pytest.mark.parametrize(
    "name, left",
    [
        ("gps_tracker", ["base_route", "quantity", "timeline"]),
        ("air_quality_monitor", ["base_route", "quantity", "timeline"]),
        ("generic_hardware", ["product_description", "base_route", "quantity", "timeline"]),
    ],
)
def test_as_is_asks_only_a_few(name, left):
    archetype = _load(name)
    g = _gaps(archetype, {"base_route": _a("as_is")})
    assert sorted(g.not_applicable + left) == sorted(f["key"] for f in archetype["required_fields"])
    assert [x.key for x in g.gaps] == [k for k in left if k != "base_route"]
    g = _gaps(archetype, {"base_route": _a("as_is"), "quantity": _a(500),
                          **({"product_description": _a("NW-CAM03_WIFI")} if name == "generic_hardware" else {})})
    assert g.can_quote is True and g.next_questions == ["timeline"]


@pytest.mark.parametrize(
    "base_route, skipped, asked",
    [
        (_a("white_label"), ["industrial_design_owner"], ["stage", "quantity", "firmware_owner"]),
        (_a("major_change"), [], ["stage", "quantity", "firmware_owner"]),
        (UNKNOWN, [], ["stage", "quantity", "firmware_owner"]),
    ],
)
def test_skip_when_not_met(tracker, base_route, skipped, asked):
    g = _gaps(tracker, {"base_route": base_route})
    assert g.not_applicable == skipped and g.next_questions == asked


@pytest.mark.parametrize("name", ["gps_tracker", "air_quality_monitor", "generic_hardware"])
def test_industrial_design_owner_only_on_custom_routes(name):
    archetype = _load(name)
    for route in ("as_is", "white_label", "minor_change"):
        g = _gaps(archetype, {"base_route": _a(route)})
        assert "industrial_design_owner" in g.not_applicable, route
        assert "industrial_design_owner" not in [x.key for x in g.gaps], route
    for base_route in (_a("major_change"), _a("new_design"), UNKNOWN):
        g = _gaps(archetype, {"base_route": base_route})
        owner = next(x for x in g.gaps if x.key == "industrial_design_owner")
        assert (owner.criticality, owner.state) == ("important", "not_asked")
        assert "industrial_design_owner" not in g.not_applicable
    g = _gaps(archetype, {"base_route": _a("new_design"), "industrial_design_owner": _a("customer_design")})
    assert "industrial_design_owner" not in [x.key for x in g.gaps]


@pytest.mark.parametrize("route", ["major_change", "new_design"])
def test_industrial_design_owner_asked_before_quote(tracker, route):
    blocking = {**TRACKER_CAN_QUOTE, "base_route": _a(route)}
    g = _gaps(tracker, {"base_route": _a(route), "quantity": _a(300)})
    assert g.next_questions == ["stage", "firmware_owner", "software_owner"]
    g = _gaps(tracker, {k: v for k, v in blocking.items() if k not in ("stage", "software_owner")})
    assert g.next_questions == ["stage", "software_owner", "industrial_design_owner"]
    g = _gaps(tracker, blocking)
    assert g.can_quote is False
    assert g.next_questions == ["industrial_design_owner", "form_factor", "connectivity"]
    g = _gaps(tracker, {**blocking, "industrial_design_owner": UNKNOWN})
    assert g.can_quote is True and "industrial_design_owner" not in g.next_questions
    owner = next(x for x in g.gaps if x.key == "industrial_design_owner")
    assert (owner.criticality, owner.state) == ("important", "unknown")
    assert _gaps(tracker, {**blocking, "industrial_design_owner": _a("acme_design")}).can_quote is True


def test_industrial_design_owner_not_forced_when_route_unknown(tracker):
    g = _gaps(tracker, {**TRACKER_CAN_QUOTE, "base_route": UNKNOWN})
    assert g.can_quote is True
    assert g.next_questions == ["form_factor", "connectivity", "water_resistance"]
    assert "industrial_design_owner" in [x.key for x in g.gaps]
