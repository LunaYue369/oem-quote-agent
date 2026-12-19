import copy
from decimal import Decimal
from pathlib import Path

import pytest
import yaml

from pricing.quote import OptionSpec, assemble_quote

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
def gs(merged_catalog):
    return merged_catalog


def _a(value):
    return {"status": "answered", "value": value}


UNKNOWN = {"status": "unknown"}

TRACKER_ANSWERS = {
    "base_route": UNKNOWN,
    "stage": _a("mass_production"),
    "quantity": UNKNOWN,
    "firmware_owner": _a("customer_firmware"), "software_owner": _a("customer_software"),
    "target_markets": _a(["us"]),
    "certification_owner": _a("acme"),
    "connectivity": _a("lte_m"),
    "timeline": _a(7),
}

ABC = [
    OptionSpec("A", "NW-PT30", {"base_route": "white_label"}, ""),
    OptionSpec("B", "NW-PT30C", {"base_route": "minor_change"}, ""),
    OptionSpec("C", "NW-PT30", {"base_route": "major_change"}, ""),
]


def _totals(opt):
    return {s.quantity: (s.total_low_usd, s.total_high_usd) for s in opt.scenarios}


def test_three_options(tracker, gs, rules):
    q = assemble_quote(tracker, TRACKER_ANSWERS, ABC, gs, rules, "zh")
    assert (q.archetype, q.can_quote) == ("gps_tracker", True)
    assert [o.key for o in q.options] == ["A", "B", "C"]
    a, b, c = q.options
    assert _totals(a) == {500: (Decimal("20300.00"), Decimal("20300.00")),
                          5000: (Decimal("131150.00"), Decimal("131150.00"))}
    assert _totals(b) == {500: (Decimal("16480.00"), Decimal("30000.00")),
                          5000: (Decimal("101950.00"), Decimal("213150.00"))}
    assert _totals(c) == {500: (Decimal("21525.00"), Decimal("41325.00")),
                          5000: (Decimal("96600.00"), Decimal("202200.00"))}
    assert a.assumed == {"base_route": "white_label"}
    assert a.defaulted == ["water_resistance"]
    assert (a.unresolved, a.open_splits) == ({}, {})


def test_assumption_does_not_narrow_range(tracker, gs, rules):
    q = assemble_quote(tracker, {**TRACKER_ANSWERS, "quantity": _a(1000)}, ABC[:1], gs, rules, "zh")
    assert [s.range.estimate_class for s in q.options[0].scenarios] == ["class_5"]


def test_one_scenario_when_quantity_answered(tracker, gs, rules):
    q = assemble_quote(tracker, {**TRACKER_ANSWERS, "quantity": _a(1000)}, ABC[:1], gs, rules, "zh")
    assert [s.quantity for s in q.options[0].scenarios] == [1000]


def test_customer_range_two_scenarios(tracker, gs, rules):
    q = assemble_quote(tracker, {**TRACKER_ANSWERS, "quantity": _a({"min": 500, "max": 1000})}, ABC[:1], gs, rules, "zh")
    assert [s.quantity for s in q.options[0].scenarios] == [500, 1000]
    assert "quantity" not in [g.key for g in q.final_gaps.gaps]


def test_customer_tiers_one_scenario_each(tracker, gs, rules):
    tiers = [100, 500, 2000, 10000, 50000]
    q = assemble_quote(tracker, {**TRACKER_ANSWERS, "quantity": _a(tiers)}, ABC[:1], gs, rules, "zh")
    assert [s.quantity for s in q.options[0].scenarios] == tiers
    assert "quantity" not in [g.key for g in q.final_gaps.gaps]


def test_unresolved_note_explained(tracker, gs, rules):
    q = assemble_quote(tracker, TRACKER_ANSWERS, [OptionSpec("A", "NW-PT30", {}, "")], gs, rules, "zh")
    opt = q.options[0]
    assert "base_route" in opt.unresolved
    lines = {ln.key: ln for ln in opt.scenarios[0].pricing.lines}
    for key in ("branding", "tooling"):
        assert lines[key].status == "needs_input"
        assert lines[key].note.startswith("no value for base_route: The fallback asks for a range for each of two routes")


@pytest.mark.parametrize(
    "spec, message",
    [
        (OptionSpec("A", "NW-PT30", {"colour": "红色"}, ""), "is not a required field of gps_tracker"),
        (OptionSpec("A", "NW-PT30", {"stage": "samples"}, ""), "must not change stage"),
        (OptionSpec("A", "NW-PT30", {"base_route": "minor-change"}, ""), "invalid assumption"),
        (OptionSpec("A", "NW-ZZ99", {"base_route": "white_label"}, ""), "is not on the price list"),
        (OptionSpec("A", "NW-AQ10", {"base_route": "white_label"}, ""), "NW-AQ10 of option A is not a base model of gps_tracker"),
    ],
)
def test_bad_option(tracker, gs, rules, spec, message):
    with pytest.raises(ValueError, match=message):
        assemble_quote(tracker, TRACKER_ANSWERS, [spec], gs, rules, "zh")


FALLBACK_REASON = "客户要做的产品不在我们现有的公版范围内，需要工程师评估后人工报价"


def test_fallback_archetype_manual_quote(gs, rules):
    fallback = _load("archetypes/generic_hardware.yaml")
    q = assemble_quote(fallback, {}, [OptionSpec("A", None, {}, "不在现有公版范围内")], gs, rules, "zh")
    opt = q.options[0]
    assert opt.model is None and opt.manual_reason == FALLBACK_REASON
    assert [(s.quantity, s.pricing, s.range, s.total_low_usd, s.total_high_usd, s.reference) for s in opt.scenarios] == [
        (500, None, None, None, None, None),
        (5000, None, None, None, None, None),
    ]


def test_fallback_archetype_reference_price(gs, rules):
    fallback = _load("archetypes/generic_hardware.yaml")
    for model, prices in (("NW-CAM03_WIFI", ["39.50", "32.00"]), ("NW-PT30", ["30.50", "24.50"])):
        q = assemble_quote(fallback, {}, [OptionSpec("A", model, {}, "")], gs, rules, "zh")
        opt = q.options[0]
        assert opt.manual_reason == FALLBACK_REASON
        assert all(s.total_low_usd is None and s.pricing is None for s in opt.scenarios)
        assert [(s.reference.model, s.reference.quantity, s.reference.unit_price_usd) for s in opt.scenarios] == [
            (model, 500, Decimal(prices[0])), (model, 5000, Decimal(prices[1]))
        ]


@pytest.mark.parametrize(
    "archetype_file, spec, message",
    [
        ("generic_hardware", OptionSpec("A", "NW-XX99", {}, ""), "model NW-XX99 of option A is not on the price list"),
        ("gps_tracker", OptionSpec("A", None, {"base_route": "white_label"}, ""), "option A has no model"),
    ],
)
def test_bad_model(gs, rules, archetype_file, spec, message):
    archetype = _load(f"archetypes/{archetype_file}.yaml")
    with pytest.raises(ValueError, match=message):
        assemble_quote(archetype, {}, [spec], gs, rules, "zh")


def test_why_copied(tracker, gs, rules):
    spec = OptionSpec("A", "NW-PT30", {"base_route": "white_label"}, "PT30 走 LTE-M、IP67 防水，公版直接贴牌出货最快")
    q = assemble_quote(tracker, TRACKER_ANSWERS, [spec], gs, rules, "zh")
    assert q.options[0].why == "PT30 走 LTE-M、IP67 防水，公版直接贴牌出货最快"


def test_duplicate_option_keys(tracker, gs, rules):
    with pytest.raises(ValueError, match="duplicate option keys"):
        assemble_quote(tracker, TRACKER_ANSWERS, [ABC[0], ABC[0]], gs, rules, "zh")


def test_bad_answers(tracker, gs, rules):
    with pytest.raises(ValueError, match="quantity must be a positive integer"):
        assemble_quote(tracker, {**TRACKER_ANSWERS, "quantity": _a("300")}, ABC, gs, rules, "zh")


def test_options_quantity_must_line_up(tracker, gs, rules):
    specs = [ABC[0], OptionSpec("B", "NW-PT30", {"base_route": "white_label", "quantity": 1000}, "")]
    with pytest.raises(ValueError, match="option B does not line up"):
        assemble_quote(tracker, TRACKER_ANSWERS, specs, gs, rules, "zh")


def test_options_must_line_up(tracker, gs, rules):
    catalog = copy.deepcopy(gs)
    catalog["products"].append({"model": "NO-PRICE", "prices_usd": {t["key"]: None for t in gs["tiers"]}})
    archetype = copy.deepcopy(tracker)
    archetype["base_products"].append({"group": "没价的公版", "models": ["NO-PRICE"]})
    specs = [ABC[0], OptionSpec("B", "NO-PRICE", {"base_route": "white_label"}, "")]
    with pytest.raises(ValueError, match="option B does not line up"):
        assemble_quote(archetype, TRACKER_ANSWERS, specs, catalog, rules, "zh")


MONITOR_ANSWERS = {
    "system_composition": UNKNOWN,
    "stage": _a("mass_production"),
    "quantity": _a(1000),
    "firmware_owner": _a("stock_firmware"), "software_owner": _a("stock_software"),
    "readings_mode": _a("cloud"),
    "phone_dependency": _a("phone_required"),
    "local_storage": _a("none"),
    "sensor_calibration": UNKNOWN,
    "target_markets": _a(["us"]),
    "certification_owner": _a("acme"),
    "runtime": _a("4 小时"),
    "target_unit_price": _a("$80 以内"),
    "timeline": _a(8),
}


def test_blocking_split_must_be_assumed(monitor, gs, rules):
    with pytest.raises(ValueError, match="must assume system_composition"):
        assemble_quote(monitor, MONITOR_ANSWERS, [OptionSpec("A", "NW-AQ10", {}, "")], gs, rules, "zh")


def test_assumed_split_drives_by_field(monitor, gs, rules):
    q = assemble_quote(monitor, MONITOR_ANSWERS,
                       [OptionSpec("A", "NW-AQ10", {"system_composition": "single_unit"}, "")], gs, rules, "zh")
    opt = q.options[0]
    assert "base_route" in opt.defaulted
    assert opt.open_splits == {"sensor_calibration": ["licensed", "in_house"]}
    lines = {ln.key: ln.status for ln in opt.scenarios[0].pricing.lines}
    assert (lines["branding"], lines["tooling"]) == ("priced", "not_applicable")


def test_hub_plus_nodes_manual_quote(monitor, gs, rules):
    specs = [
        OptionSpec("A", "NW-AQ10", {"system_composition": "single_unit", "base_route": "white_label"}, ""),
        OptionSpec("B", "NW-SN03", {"system_composition": "hub_plus_nodes", "base_route": "new_design"}, ""),
    ]
    q = assemble_quote(monitor, {"quantity": _a(1000)}, specs, gs, rules, "zh")
    a, b = q.options
    assert a.manual_reason is None and a.scenarios[0].total_low_usd is not None and a.scenarios[0].reference is None
    assert b.manual_reason.startswith("主机加传感节点没有主机的公版")
    assert b.scenarios[0].total_low_usd is None and b.scenarios[0].pricing is None
    assert (b.scenarios[0].reference.model, b.scenarios[0].reference.unit_price_usd) == ("NW-SN03", Decimal("21.50"))


def test_new_design_manual_quote(tracker, monitor, gs, rules):
    specs = [
        OptionSpec("A", "NW-PT30", {"base_route": "white_label"}, ""),
        OptionSpec("B", "CX216_MD", {"base_route": "new_design"}, ""),
    ]
    q = assemble_quote(tracker, TRACKER_ANSWERS, specs, gs, rules, "zh")
    a, b = q.options
    assert a.manual_reason is None and all(s.total_low_usd is not None for s in a.scenarios)
    assert b.manual_reason.startswith("全新开发不基于现有公版")
    assert all(s.pricing is None and s.total_low_usd is None for s in b.scenarios)
    assert [(s.quantity, s.reference.unit_price_usd) for s in b.scenarios] == [(500, Decimal("15.00")), (5000, Decimal("12.00"))]
    answers = {**TRACKER_ANSWERS, "base_route": _a("new_design")}
    q = assemble_quote(tracker, answers, [OptionSpec("A", "CX216_MD", {}, "")], gs, rules, "en")
    assert q.options[0].manual_reason.startswith("A new design is not based on an existing standard model")
    specs = [
        OptionSpec("A", "NW-AQ10", {"system_composition": "single_unit", "base_route": "new_design"}, ""),
        OptionSpec("B", "NW-SN03", {"system_composition": "hub_plus_nodes", "base_route": "new_design"}, ""),
    ]
    a, b = assemble_quote(monitor, {"quantity": _a(1000)}, specs, gs, rules, "zh").options
    assert a.manual_reason.startswith("全新开发不基于现有公版")
    assert b.manual_reason.startswith("主机加传感节点没有主机的公版")


def test_hub_plus_nodes_answered_by_customer(monitor, gs, rules):
    answers = {"system_composition": _a("hub_plus_nodes"), "quantity": _a(1000)}
    q = assemble_quote(monitor, answers, [OptionSpec("A", "NW-SN01", {"base_route": "new_design"}, "")], gs, rules, "zh")
    assert q.options[0].manual_reason.startswith("主机加传感节点没有主机的公版")


def test_manual_reason_follows_lang(monitor, gs, rules):
    fallback = _load("archetypes/generic_hardware.yaml")
    q = assemble_quote(fallback, {}, [OptionSpec("A", None, {}, "")], gs, rules, "en")
    assert q.options[0].manual_reason == fallback["manual_quote"]["en"]
    answers = {"system_composition": _a("hub_plus_nodes"), "quantity": _a(1000)}
    q = assemble_quote(monitor, answers, [OptionSpec("A", "NW-SN01", {"base_route": "new_design"}, "")], gs, rules, "en")
    assert q.options[0].manual_reason.startswith("There is no standard model for the hub")


def test_manual_option_still_lines_up_quantities(monitor, gs, rules):
    specs = [
        OptionSpec("A", "NW-AQ10", {"system_composition": "single_unit", "base_route": "white_label"}, ""),
        OptionSpec("B", "NW-SN03", {"system_composition": "hub_plus_nodes", "base_route": "new_design", "quantity": 1000}, ""),
    ]
    with pytest.raises(ValueError, match="option B does not line up"):
        assemble_quote(monitor, {}, specs, gs, rules, "zh")
