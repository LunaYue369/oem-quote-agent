import copy
from decimal import Decimal
from pathlib import Path

import pytest
import yaml

from pricing.apply import apply_pricing

RULES_PATH = Path(__file__).resolve().parent.parent / "knowledge" / "pricing" / "pricing_rules.yaml"


@pytest.fixture(scope="module")
def gs(merged_catalog):
    data = merged_catalog
    return {"tiers": data["tiers"], "by_model": {p["model"]: p for p in data["products"]}}


@pytest.fixture(scope="module")
def rules_file():
    return yaml.safe_load(RULES_PATH.read_text(encoding="utf-8"))


@pytest.fixture
def filled(rules_file):
    rf = copy.deepcopy(rules_file)
    for sec in [*rf["rules"], rf["unit_cost"], rf["margin_floor"]]:
        sec["basis"] = [b for b in sec["basis"] if b["source"] != "estimate"]
    rules = {r["key"]: r for r in rf["rules"]}
    rules["certification"]["params"]["usd_by_market"].update(us="3000", eu="4000", other=None)
    rules["branding"]["params"].update(setup_usd="200", unit_price_add_usd="0.50")
    rules["tooling"]["params"]["usd_by_route"].update(major_change="8000", new_design=None)
    rules["rush"]["params"]["surcharge_pct"] = "15"
    rules["rush"]["params"]["normal_weeks_by_stage"].update(samples=None, prototype=None, mass_production="8")
    rf["unit_cost"]["pct_of_list_price"] = None
    rf["margin_floor"]["min_margin_pct"] = None
    return rf


def _req(**over):
    req = {"base_route": "white_label", "quantity": 1000, "target_markets": ["us"],
           "stage": "mass_production", "timeline": None}
    req.update(over)
    return req


def _run(gs, rf, model="NW-PT30", unit_cost=None, **over):
    return apply_pricing(_req(**over), gs["by_model"][model], gs["tiers"], rf, unit_cost, [])


def _status(result):
    return {ln.key: ln.status for ln in result.lines}


NO_CUSTOM_FEES = {"rnd": "not_applicable", "industrial_design": "not_applicable",
                  "mechanical_design": "not_applicable", "samples": "not_applicable"}


def test_real_file_all_estimated(gs, rules_file):
    r = _run(gs, rules_file)
    assert _status(r) == {"certification": "priced", "branding": "priced",
                          "tooling": "not_applicable", "rush": "not_applicable", **NO_CUSTOM_FEES}
    assert r.one_time_usd == Decimal("4650")
    assert r.unit_price_usd == Decimal("28.30")
    assert r.complete is True
    assert {ln.key: ln.estimated for ln in r.lines} == {"certification": True, "branding": True,
                                                         "tooling": False, "rush": False,
                                                         **{k: False for k in NO_CUSTOM_FEES}}
    assert r.flags == ["unit_cost_estimated", "margin_floor_estimated"]


def test_real_file_real_cost(gs, rules_file):
    r = _run(gs, rules_file, unit_cost=Decimal("60"))
    assert r.flags == ["below_margin_floor", "margin_floor_estimated"]


def test_real_file_new_design_rush(gs, rules_file):
    r = _run(gs, rules_file, base_route="new_design", quantity=500, target_markets=["us", "eu"], timeline=4)
    assert _status(r) == {"certification": "priced", "branding": "not_applicable",
                          "tooling": "priced", "rush": "priced",
                          **{k: "needs_manual" for k in NO_CUSTOM_FEES}}
    assert r.one_time_usd == Decimal("27700")
    assert r.unit_price_usd == Decimal("34.16")
    assert r.complete is False
    assert all(ln.estimated for ln in r.lines if ln.status == "priced")


def test_real_file_manual_line_not_estimated(gs, rules_file):
    rf = copy.deepcopy(rules_file)
    next(r for r in rf["rules"] if r["key"] == "certification")["params"]["usd_by_market"]["eu"] = None
    cert = next(ln for ln in _run(gs, rf, target_markets=["eu"]).lines if ln.key == "certification")
    assert (cert.status, cert.estimated) == ("needs_manual", False)


def test_white_label_all_priced(gs, filled):
    r = _run(gs, filled, target_markets=["us", "eu"])
    assert _status(r) == {"certification": "priced", "branding": "priced",
                          "tooling": "not_applicable", "rush": "not_applicable", **NO_CUSTOM_FEES}
    assert r.one_time_usd == Decimal("7200")
    assert r.unit_price_usd == Decimal("28.00")
    assert r.complete is True
    assert r.flags == ["margin_unchecked"]


def test_as_is_list_price_only(gs, filled):
    r = _run(gs, filled, base_route="as_is", target_markets=["us", "eu"])
    assert _status(r) == {"certification": "not_applicable", "branding": "not_applicable",
                          "tooling": "not_applicable", "rush": "not_applicable", **NO_CUSTOM_FEES}
    assert r.one_time_usd == Decimal("0")
    assert r.unit_price_usd == Decimal("27.50")
    assert r.complete is True
    r = _run(gs, filled, base_route="as_is", timeline=4)
    assert _status(r)["rush"] == "priced"
    assert r.unit_price_usd == Decimal("31.63")


def test_major_change_tooling_not_branding(gs, filled):
    r = _run(gs, filled, base_route="major_change")
    assert _status(r)["branding"] == "not_applicable"
    tooling = next(ln for ln in r.lines if ln.key == "tooling")
    assert (tooling.status, tooling.one_time_usd) == ("priced", Decimal("8000"))
    assert r.one_time_usd == Decimal("11000")
    assert r.unit_price_usd == Decimal("27.50")


def test_route_fee_missing(gs, filled):
    r = _run(gs, filled, base_route="new_design")
    tooling = next(ln for ln in r.lines if ln.key == "tooling")
    assert (tooling.status, tooling.note) == ("needs_manual", "no fee set for the `new_design` route")
    assert r.complete is False


def test_custom_route_fees_need_manual(gs, filled):
    r = _run(gs, filled, base_route="minor_change")
    st = _status(r)
    assert st["rnd"] == "needs_manual"
    assert {k: st[k] for k in ("industrial_design", "mechanical_design", "samples")} == {
        "industrial_design": "not_applicable", "mechanical_design": "not_applicable", "samples": "not_applicable"}
    assert r.one_time_usd == Decimal("3200")
    assert r.complete is False
    r = _run(gs, filled, base_route="major_change")
    assert {k: _status(r)[k] for k in NO_CUSTOM_FEES} == {k: "needs_manual" for k in NO_CUSTOM_FEES}
    assert r.one_time_usd == Decimal("11000")
    assert r.complete is False
    rnd = next(x for x in filled["rules"] if x["key"] == "rnd")
    rnd["params"]["usd_by_route"]["major_change"] = "5000"
    r = _run(gs, filled, base_route="major_change")
    line = next(ln for ln in r.lines if ln.key == "rnd")
    assert (line.status, line.one_time_usd) == ("priced", Decimal("5000"))
    assert r.one_time_usd == Decimal("16000")


def test_customer_does_industrial_design(gs, filled):
    r = _run(gs, filled, base_route="major_change", industrial_design_owner="customer_design")
    line = next(ln for ln in r.lines if ln.key == "industrial_design")
    assert (line.status, line.one_time_usd, line.note) == ("not_applicable", None, "the customer does the industrial design")
    assert _status(r)["mechanical_design"] == "needs_manual"
    for owner in ("acme_design", None):
        r = _run(gs, filled, base_route="major_change", industrial_design_owner=owner)
        line = next(ln for ln in r.lines if ln.key == "industrial_design")
        assert (line.status, line.note) == ("needs_manual", "no fee set for the `major_change` route")
    design = next(x for x in filled["rules"] if x["key"] == "industrial_design")
    design["params"]["usd_by_route"]["major_change"] = "6000"
    ours = _run(gs, filled, base_route="major_change", industrial_design_owner="acme_design")
    theirs = _run(gs, filled, base_route="major_change", industrial_design_owner="customer_design")
    assert ours.one_time_usd - theirs.one_time_usd == Decimal("6000")
    r = _run(gs, filled, industrial_design_owner="customer_design")
    line = next(ln for ln in r.lines if ln.key == "industrial_design")
    assert (line.status, line.note) == ("not_applicable", "")


def test_market_without_fee_left_out(gs, filled):
    r = _run(gs, filled, target_markets=["us", "other"])
    cert = next(ln for ln in r.lines if ln.key == "certification")
    assert (cert.status, cert.one_time_usd) == ("priced", Decimal("3000"))
    assert cert.note == "markets left out: `other`; no basis for a certification fee, to be confirmed"
    assert r.one_time_usd == Decimal("3200")
    assert cert.partial is True and r.complete is False
    r = _run(gs, filled, target_markets=["us", "eu", "other"])
    cert = next(ln for ln in r.lines if ln.key == "certification")
    assert (cert.status, cert.one_time_usd) == ("priced", Decimal("7000")) and "other" in cert.note
    assert cert.partial is True and r.complete is False
    r = _run(gs, filled, target_markets=["us", "eu"])
    cert = next(ln for ln in r.lines if ln.key == "certification")
    assert (cert.one_time_usd, cert.note, cert.partial) == (Decimal("7000"), "", False)
    assert r.complete is True and not any(ln.partial for ln in r.lines)


def test_only_markets_without_fee_need_manual(gs, filled):
    r = _run(gs, filled, target_markets=["other"])
    cert = next(ln for ln in r.lines if ln.key == "certification")
    assert (cert.status, cert.one_time_usd) == ("needs_manual", None)
    assert "other" in cert.note
    assert r.one_time_usd == Decimal("200") and r.complete is False


def test_no_certification(gs, filled):
    r = _run(gs, filled, certification_owner="none")
    cert = next(ln for ln in r.lines if ln.key == "certification")
    assert (cert.status, cert.one_time_usd, cert.note) == ("not_applicable", None, "the customer adds no certification")
    assert r.one_time_usd == Decimal("200") and r.complete is True
    r = _run(gs, filled, target_markets=["us", "eu"], certification_owner="customer", certifications=["fcc", "ce_red"])
    cert = next(ln for ln in r.lines if ln.key == "certification")
    assert (cert.status, cert.one_time_usd, cert.note) == ("not_applicable", None, "the customer handles certification")
    assert r.one_time_usd == Decimal("200") and r.complete is True
    r = _run(gs, filled, certification_owner="acme")
    cert = next(ln for ln in r.lines if ln.key == "certification")
    assert (cert.status, cert.one_time_usd, cert.note) == ("priced", Decimal("3000"), "")


def _cert(result):
    return next(ln for ln in result.lines if ln.key == "certification")


def test_named_certifications_decide_markets(gs, filled):
    r = _run(gs, filled, target_markets=["us", "eu"], certifications=["fcc"])
    assert (_cert(r).status, _cert(r).one_time_usd, _cert(r).partial) == ("priced", Decimal("3000"), False)
    assert _cert(r).note == "computed from the certification items the customer named" and r.complete is True
    r = _run(gs, filled, certifications=["fcc", "ce_red", "rohs_reach"])
    assert (_cert(r).one_time_usd, _cert(r).partial) == (Decimal("7000"), False)
    r = _run(gs, filled, target_markets=["us", "eu"], certifications=["ce_red"])
    assert _cert(r).one_time_usd == Decimal("4000")


def test_named_certifications_without_price(gs, filled):
    r = _run(gs, filled, certifications=["fcc", "ce_red", "bqb", "rohs_reach", "un38_3"])
    cert = _cert(r)
    assert (cert.status, cert.one_time_usd, cert.partial) == ("priced", Decimal("7000"), True)
    assert cert.note == "computed from the certification items the customer named; certification items left out: `bqb`, `un38_3`; no separate price, to be confirmed"
    assert r.complete is False
    r = _run(gs, filled, target_markets=["us"], certifications=["bqb", "other_certification"])
    cert = _cert(r)
    assert (cert.status, cert.one_time_usd, cert.partial) == ("needs_manual", None, False)
    assert cert.note == "computed from the certification items the customer named; these certification items have no separate price: `bqb`, `other_certification`"
    assert r.one_time_usd == Decimal("200") and r.complete is False
    next(x for x in filled["rules"] if x["key"] == "certification")["params"]["usd_by_market"]["us"] = None
    r = _run(gs, filled, certifications=["fcc", "ce_red"])
    cert = _cert(r)
    assert (cert.one_time_usd, cert.partial) == (Decimal("4000"), True)
    assert cert.note == "computed from the certification items the customer named; markets left out: `us`; no basis for a certification fee, to be confirmed"


def test_unanswered_field(gs, filled):
    r = _run(gs, filled, target_markets=None)
    assert _status(r)["certification"] == "needs_input"
    assert r.complete is False


def test_rush_surcharge(gs, filled):
    r = _run(gs, filled, base_route="major_change", quantity=500, timeline=5)
    rush = next(ln for ln in r.lines if ln.key == "rush")
    assert (rush.status, rush.unit_price_add_usd) == ("priced", Decimal("4.58"))
    assert r.unit_price_usd == Decimal("35.08")


def test_rush_rounds_to_cent(gs, filled):
    next(r for r in filled["rules"] if r["key"] == "rush")["params"]["surcharge_pct"] = "12.5"
    r = _run(gs, filled, base_route="major_change", timeline=5)
    assert next(ln for ln in r.lines if ln.key == "rush").unit_price_add_usd == Decimal("3.44")


def test_rush_not_needed(gs, filled):
    for weeks in (8, 10):
        assert _status(_run(gs, filled, timeline=weeks))["rush"] == "not_applicable"


def test_rush_normal_weeks_missing(gs, filled):
    r = _run(gs, filled, stage="samples", timeline=2)
    assert _status(r)["rush"] == "needs_manual"


def test_no_base_price(gs, filled):
    product = {"model": "NO-PRICE", "prices_usd": {k: None for k in ("sample", "q200", "q500", "q1000", "q2000", "q5000")}}
    r = apply_pricing(_req(base_route="major_change", timeline=5), product, gs["tiers"], filled, None, [])
    assert r.unit_price_usd is None
    assert _status(r)["rush"] == "needs_manual"
    assert r.complete is False


@pytest.mark.parametrize(
    "unit_cost, floor, flags",
    [
        ("20", "25", []),
        ("22", "25", ["below_margin_floor"]),
        ("21.00", "25", []),
        ("20", None, ["margin_unchecked"]),
        (None, "25", ["margin_unchecked"]),
    ],
)
def test_margin_floor(gs, filled, unit_cost, floor, flags):
    filled["margin_floor"]["min_margin_pct"] = floor
    r = _run(gs, filled, unit_cost=None if unit_cost is None else Decimal(unit_cost))
    assert r.unit_price_usd == Decimal("28.00")
    assert r.flags == flags
