import json

from pricing.quote import OptionSpec, assemble_quote
from quote_graph import knowledge
from quote_graph.quote_view import bundle_view, quote_view

ARCHETYPES = knowledge.archetypes()
CATALOG = knowledge.catalog()
RULES = knowledge.rules_file()
CERT_BASIS = "estimate: " + next(
    b["reason"] for r in RULES["rules"] if r["key"] == "certification" for b in r["basis"] if b["source"] == "estimate"
)


PT30_SOURCE = {"source_file": "tracker-price-list-2026-06-30.md", "source_date": "2026-06-30"}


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


def _view(key, answers, specs):
    archetype = ARCHETYPES[key]
    quote = assemble_quote(archetype, answers, specs, CATALOG, RULES, "zh")
    return quote_view(quote, archetype, answers, CATALOG, RULES, "zh")


def test_tracker_view():
    view = _view("gps_tracker", TRACKER_ANSWERS, [OptionSpec("A", "NW-PT30", {"base_route": "white_label"}, "要 LTE-M")])
    text = json.dumps(view, ensure_ascii=False)
    assert "margin" not in text and "unit_cost" not in text
    assert view["archetype"] == {"key": "gps_tracker", "label": ARCHETYPES["gps_tracker"]["name"], "name": "GPS 定位器"}
    a = view["options"][0]
    assert (a["model"], a["model_name"], a["why"], a["manual_reason"]) == (
        "NW-PT30", "Pet GPS Tracker", "要 LTE-M", None
    )
    assert a["reference_only"] is False
    assert a["assumed"] == [{"key": "base_route", "label": "Starting point", "name": "开发方式", "value": "white_label",
                             "value_label": "White label (stock model with the customer's logo, colour and packaging only)", "value_name": "公版贴牌"}]
    assert [d["key"] for d in a["defaulted"]] == ["water_resistance"] and a["defaulted"][0]["value"] == "ip67"
    s = a["scenarios"][0]
    assert (s["quantity"], s["manual"], s["estimate_class"], s["range_estimated"]) == (500, False, "class_5", True)
    assert s["total"] == {"low": "20300.00", "high": "20300.00"}
    assert s["unit_price"] == {"low": "31.30", "high": "31.30"}
    assert s["list_unit_price"] == "30.50"
    assert s["tier"] == {"reached": "q500", "priced": "q500", "reached_label": "500 pcs", "priced_label": "500 pcs",
                         "next_label": "1,000 pcs", "priced_qty": {"min": 500, "max": 500}, **PT30_SOURCE, "flags": [], "notes": [], "note_names": []}
    assert (s["reference_unit_price"], s["reference_tier"]) == (None, None)
    lines = {ln["key"]: ln for ln in s["lines"]}
    assert lines["certification"] == {"key": "certification", "label": "Certification", "name": "认证费",
                                      "status": "priced", "partial": False, "status_label": "已算", "status_name": "已算",
                                      "one_time": {"low": "4200.00", "high": "4200.00"}, "unit_price_add": None, "unit_name": None,
                                      "estimated": True, "note": "", "basis": CERT_BASIS}
    assert lines["branding"]["one_time"] == {"low": "450.00", "high": "450.00"} and lines["branding"]["unit_price_add"] == "0.80"
    assert lines["branding"]["name"] == "品牌定制准备费（丝印网版、包装排版）"
    assert lines["branding"]["unit_name"] == "品牌定制（印 logo、定制彩盒）"
    assert lines["rush"]["status"] == "not_applicable" and lines["rush"]["unit_name"] is None
    assert lines["tooling"]["one_time"] is None and lines["tooling"]["status_label"] == "不适用"
    base_route = next(f for f in ARCHETYPES["gps_tracker"]["required_fields"] if f["key"] == "base_route")
    assert view["gaps"][0] == {"key": "base_route", "label": "Starting point", "name": "开发方式", "why": base_route["why"],
                                "criticality": "blocking", "state": "unknown"}
    assert next(g for g in view["gaps"] if g["key"] == "packaging")["why"] is None


def test_partial_line_named_as_partial():
    answers = {**TRACKER_ANSWERS, "target_markets": _a(["us", "other"])}
    specs = [OptionSpec("A", "NW-PT30", {"base_route": "white_label"}, "")]
    archetype = ARCHETYPES["gps_tracker"]
    quote = assemble_quote(archetype, answers, specs, CATALOG, RULES, "zh")
    assert quote.options[0].scenarios[0].pricing.complete is False
    zh = quote_view(quote, archetype, answers, CATALOG, RULES, "zh")["options"][0]["scenarios"][0]
    cert = next(ln for ln in zh["lines"] if ln["key"] == "certification")
    assert (cert["status"], cert["partial"], cert["one_time"]) == ("priced", True, {"low": "4200.00", "high": "4200.00"})
    assert cert["status_label"] == cert["status_name"] == "只算了一部分，其余待确认"
    assert cert["basis"].startswith("markets left out: 其他市场; no basis for a certification fee, to be confirmed. estimate: ")
    assert next(ln for ln in zh["lines"] if ln["key"] == "branding")["partial"] is False
    en = quote_view(quote, archetype, answers, CATALOG, RULES, "en")["options"][0]["scenarios"][0]
    cert = next(ln for ln in en["lines"] if ln["key"] == "certification")
    assert (cert["status_label"], cert["status_name"]) == ("只算了一部分，其余待确认", "Partly included; the rest to be confirmed")


def test_tier_note():
    view = _view("gps_tracker", {**TRACKER_ANSWERS, "quantity": _a(300)},
                 [OptionSpec("A", "NW-PT30", {"base_route": "white_label"}, "")])
    s = view["options"][0]["scenarios"][0]
    assert s["tier"] == {
        "reached": "q200", "priced": "q200", "reached_label": "200 pcs", "priced_label": "200 pcs", "next_label": "500 pcs",
        "priced_qty": {"min": 200, "max": 200}, **PT30_SOURCE,
        "flags": ["between_tiers"],
        "notes": ["台数在两档之间，按已经达到的那一档报"],
        "note_names": ["台数在两档之间，按已经达到的那一档报"],
    }
    assert (s["list_unit_price"], s["unit_price"]) == ("35.50", {"low": "36.30", "high": "36.30"})


def test_tier_fallback_names_the_tier_actually_priced():
    answers = {"base_route": _a("white_label"), "quantity": _a(300), "system_composition": _a("single_unit")}
    view = _view("air_quality_monitor", answers, [OptionSpec("A", "NW-AQ10", {}, "")])
    s = view["options"][0]["scenarios"][0]
    assert s["manual"] is False
    assert s["tier"] == {
        "reached": "q200", "priced": "sample", "reached_label": "200 pcs", "priced_label": "Sample (1-50 pcs)", "next_label": "500 pcs",
        "priced_qty": {"min": 1, "max": 50},
        "source_file": "tracker-price-list-2026-10-15.md", "source_date": "2026-10-15",
        "flags": ["between_tiers", "tier_price_missing"],
        "notes": ["台数在两档之间，按已经达到的那一档报", "价目表这一档没有价，按数量更少、有价的那一档报"],
        "note_names": ["台数在两档之间，按已经达到的那一档报", "价目表这一档没有价，按数量更少、有价的那一档报"],
    }
    assert s["list_unit_price"] == "68.00"


def test_english_names_model_labels_unchanged():
    answers = {**TRACKER_ANSWERS, "quantity": _a(300)}
    specs = [OptionSpec("A", "NW-PT30", {"base_route": "white_label"}, "")]
    archetype = ARCHETYPES["gps_tracker"]
    quote = assemble_quote(archetype, answers, specs, CATALOG, RULES, "en")
    en = quote_view(quote, archetype, answers, CATALOG, RULES, "en")
    zh = quote_view(quote, archetype, answers, CATALOG, RULES, "zh")
    assert en["archetype"]["name"] == "GPS Tracker"
    a = en["options"][0]
    assert (a["assumed"][0]["name"], a["assumed"][0]["value_name"]) == ("Development type", "White label")
    assert a["defaulted"][0]["value_name"] == "IP67"
    s = a["scenarios"][0]
    lines = {ln["key"]: ln for ln in s["lines"]}
    assert (lines["branding"]["name"], lines["branding"]["unit_name"]) == (
        "Branding setup (print screens, packaging layout)", "branding (logo printing, custom box)"
    )
    assert (lines["certification"]["status_name"], lines["tooling"]["status_name"]) == ("Included", "Not applicable")
    assert s["tier"]["note_names"] == ["The quantity falls between two price tiers, so it is quoted at the tier already reached"]
    assert en["gaps"][0]["name"] == "Development type"

    def model_side(view):
        o = view["options"][0]
        sc = o["scenarios"][0]
        return (
            view["archetype"]["label"],
            [(i["label"], i["value_label"]) for i in o["assumed"] + o["defaulted"]],
            [(ln["label"], ln["status_label"]) for ln in sc["lines"]],
            sc["tier"]["notes"],
            [(g["label"], g["why"]) for g in view["gaps"]],
        )

    assert model_side(en) == model_side(zh)
    assert s["tier"]["notes"] == ["台数在两档之间，按已经达到的那一档报"]


def test_manual_with_reference():
    answers = {"product_description": _a("NW-CAM03_WIFI"), "base_route": _a("minor_change"), "quantity": _a(500)}
    view = _view("generic_hardware", answers, [OptionSpec("A", "NW-CAM03_WIFI", {}, "需人工")])
    a = view["options"][0]
    assert a["manual_reason"] == ARCHETYPES["generic_hardware"]["manual_quote"]["zh"]
    assert a["reference_only"] is True
    (s,) = a["scenarios"]
    lines = s.pop("lines")
    spk_source = {"source_file": "tracker-price-list-2026-10-15.md", "source_date": "2026-10-15"}
    assert s == {"quantity": 500, "manual": True, "unit_price": None, "list_unit_price": None, "tier": None,
                 "one_time": None, "total": None, "estimate_class": None, "range_estimated": False,
                 "reference_unit_price": "39.50",
                 "reference_tier": {"reached": "q500", "priced": "q500", "reached_label": "500 pcs", "priced_label": "500 pcs",
                                    "next_label": "1,000 pcs", "priced_qty": {"min": 500, "max": 500}, **spk_source, "flags": [], "notes": [], "note_names": []}}
    assert [ln["key"] for ln in lines] == [r["key"] for r in RULES["rules"]]
    json.dumps(view)


def test_manual_reference_price_says_which_tier_it_came_from():
    prices = next(p for p in CATALOG["products"] if p["model"] == "NW-CAM03_WIFI")["prices_usd"]
    for quantity, tier, label, flags, notes in [
        (100, "sample", "Sample (1-50 pcs)", ["between_tiers", "beyond_sample_range"],
         ["台数在两档之间，按已经达到的那一档报",
          "超过样品档、没到第一个量产档，价目表没有这个台数的价，先按样品价报，实际价格要另外确认"]),
        (10000, "q5000", "5,000 pcs", ["above_max_tier"], ["超过价目表最大一档，按最大一档报，量更大可另议"]),
    ]:
        answers = {"product_description": _a("NW-CAM03_WIFI"), "base_route": _a("minor_change"), "quantity": _a(quantity)}
        (s,) = _view("generic_hardware", answers, [OptionSpec("A", "NW-CAM03_WIFI", {}, "需人工")])["options"][0]["scenarios"]
        assert (s["manual"], s["tier"]) == (True, None)
        assert s["reference_unit_price"] == prices[tier]
        ref = s["reference_tier"]
        assert (ref["reached"], ref["priced"], ref["reached_label"], ref["priced_label"]) == (tier, tier, label, label)
        assert ref["next_label"] == ("200 pcs" if quantity == 100 else None)
        assert (ref["source_file"], ref["source_date"]) == ("tracker-price-list-2026-10-15.md", "2026-10-15")
        assert (ref["flags"], ref["notes"]) == (flags, notes)


def test_spec_checks_listed():
    answers = {"base_route": _a("white_label"), "quantity": _a(500), "connectivity": _a("lte_m"),
               "key_components": _a("STM32U5"), "runtime": {"status": "unknown"}}
    checked = OptionSpec("A", "NW-PT30", {}, "走 LTE-M", {"connectivity": "Connectivity: LTE-M / NB-IoT + Bluetooth 5.0",
                                                          "key_components": "", "runtime": "Battery: 3.7 V 900 mAh Li-Po"})
    plain = OptionSpec("B", "NW-PT30C", {}, "没核对过")
    a, b = _view("gps_tracker", answers, [checked, plain])["options"]
    assert [(c["key"], c["name"], c["value_name"], c["quote"]) for c in a["spec_checks"]] == [
        ("connectivity", "连接方式", "蜂窝 LTE-M / NB-IoT", "Connectivity: LTE-M / NB-IoT + Bluetooth 5.0"),
        ("key_components", "指定器件", "STM32U5", None),
    ]
    assert b["spec_checks"] == []
    assert [c["unconfirmed"] for c in a["spec_checks"]] == [False, False]
    line = "Main chipset (inferred from the model name, not on the price list, pending supplier confirmation): qualcomm  QCX216"
    inferred = OptionSpec("A", "CX216_MD", {}, "定位模组", {"connectivity": "Connectivity: LTE Cat-1 bis + Bluetooth 5.0", "key_components": line})
    (only,) = _view("gps_tracker", answers, [inferred])["options"]
    assert [(c["key"], c["quote"], c["unconfirmed"]) for c in only["spec_checks"]] == [
        ("connectivity", "Connectivity: LTE Cat-1 bis + Bluetooth 5.0", False), ("key_components", line, True)]


def test_spec_checks_flag_unmatched_part_numbers():
    answers = {**TRACKER_ANSWERS, "connectivity": _a("lte_m"),
               "positioning_spec": _a("u-blox MAX-M10S with a ceramic patch antenna"),
               "key_components": _a("STM32U5 + Quectel BG95-M3; LSM6DS3TR-C")}
    generic = OptionSpec("A", "CX216_MD", {}, "定位模组", {
        "connectivity": "Connectivity: LTE Cat-1 bis + Bluetooth 5.0",
        "positioning_spec": "Positioning: dual-band GNSS (L1 + L5), external antenna required",
        "key_components": "Main chip: STM32U5, IMU LSM6DS3TRC"})
    exact = OptionSpec("B", "NW-PT30C", {}, "宠物定位器", {
        "connectivity": "Connectivity: LTE-M / NB-IoT + Bluetooth 5.0",
        "positioning_spec": "GNSS module: u-blox MAX-M10S",
        "key_components": ""})
    a, b = _view("gps_tracker", answers, [generic, exact])["options"]
    assert {c["key"]: c["unmatched_parts"] for c in a["spec_checks"]} == {
        "connectivity": [],
        "positioning_spec": ["MAX-M10S"],
        "key_components": ["BG95-M3"],
    }
    assert {c["key"]: c["unmatched_parts"] for c in b["spec_checks"]} == {
        "connectivity": [],
        "positioning_spec": [],
        "key_components": [],
    }
    answers["positioning_spec"] = _a("要用陶瓷贴片天线，定位精度 2.5 米以内")
    (only,) = _view("gps_tracker", answers, [generic])["options"]
    assert next(c for c in only["spec_checks"] if c["key"] == "positioning_spec")["unmatched_parts"] == []


def test_manual_option_lists_fee_lines():
    answers = {"base_route": _a("new_design"), "stage": _a("prototype"), "quantity": _a(500), "target_markets": _a(["us", "eu"])}
    view = _view("gps_tracker", answers, [OptionSpec("A", "NW-PT30", {}, "参考 PT30")])
    (s,) = view["options"][0]["scenarios"]
    assert s["manual"] is True and s["one_time"] is None and s["total"] is None
    lines = {ln["key"]: ln for ln in s["lines"]}
    assert lines["certification"]["status"] == "reference" and lines["certification"]["estimated"] is True
    assert lines["certification"]["status_name"] == "参考价，不计入总价"
    assert lines["certification"]["one_time"]["low"] == lines["certification"]["one_time"]["high"]
    assert lines["branding"]["status"] == "not_applicable"
    for key in ("rnd", "industrial_design", "mechanical_design", "samples"):
        assert lines[key]["status"] == "needs_manual" and lines[key]["one_time"] is None, key
        assert lines[key]["status_name"] == "待工程师确认" and lines[key]["note"] == "no fee set for the `new_design` route"
        assert lines[key]["basis"] == "no fee set for the 全新开发 route"
    assert lines["certification"]["basis"] == "certification is usually not done at the sample or prototype stage; this reference price is not in the total. " + CERT_BASIS
    assert lines["tooling"]["basis"].startswith("estimate: The new-design amount is taken from")
    assert lines["branding"]["basis"] == ""


def test_manual_without_model():
    view = _view("generic_hardware", {"product_description": _a("智能手表"), "quantity": _a(500)},
                 [OptionSpec("A", None, {}, "需人工")])
    a = view["options"][0]
    assert (a["model"], a["model_name"]) == (None, None)
    assert a["scenarios"][0]["reference_unit_price"] is None


def test_open_splits_and_unresolved():
    answers = {"system_composition": _a("single_unit"), "base_route": _a("white_label"), "stage": _a("mass_production"),
               "quantity": _a(1000), "firmware_owner": _a("stock_firmware"), "software_owner": _a("stock_software")}
    a = _view("air_quality_monitor", answers, [OptionSpec("A", "NW-AQ10", {}, "")])["options"][0]
    split = next(s for s in a["open_splits"] if s["key"] == "sensor_calibration")
    assert [v["value"] for v in split["values"]] == ["licensed", "in_house"]
    b = _view("gps_tracker", {"base_route": _a("white_label")}, [OptionSpec("A", "NW-PT30", {}, "")])["options"][0]
    assert [u["key"] for u in b["unresolved"]] == ["connectivity"] and b["unresolved"][0]["reason"]


def test_multi_choice_label():
    answers = {**TRACKER_ANSWERS, "base_route": _a("white_label"), "quantity": _a(1000)}
    archetype = ARCHETYPES["gps_tracker"]
    quote = assemble_quote(archetype, {k: v for k, v in answers.items() if k != "target_markets"},
                           [OptionSpec("A", "NW-PT30", {}, "")], CATALOG, RULES, "zh")
    view = quote_view(quote, archetype, {k: v for k, v in answers.items() if k != "target_markets"}, CATALOG, RULES, "zh")
    markets = next(d for d in view["options"][0]["defaulted"] if d["key"] == "target_markets")
    labels = {o["value"]: o["label"] for o in next(f for f in archetype["required_fields"] if f["key"] == "target_markets")["options"]}
    assert markets["value"] == ["us"] and markets["value_label"] == labels["us"]


def test_reference_only():
    answers = {"connectivity": _a("bluetooth_only"), "quantity": _a(500), "stage": _a("mass_production")}
    new = _view("gps_tracker", {**answers, "base_route": _a("new_design")}, [OptionSpec("A", "CX216_MD", {}, "模组")])
    assert new["options"][0]["reference_only"] is True and new["options"][0]["manual_reason"]
    label = _view("gps_tracker", {**answers, "base_route": _a("white_label")}, [OptionSpec("A", "CX216_MD", {}, "模组")])
    assert label["options"][0]["reference_only"] is False
    none = _view("generic_hardware", {"product_description": _a("智能手表"), "quantity": _a(500)}, [OptionSpec("A", None, {}, "需人工")])
    assert none["options"][0]["reference_only"] is False


def test_bundle_view():
    def opt(key, slot, *totals):
        return {"key": key, "slot": slot, "scenarios": [
            {"quantity": q, "total": None if t is None else {"low": t, "high": t}} for q, t in totals]}
    options = [opt("A", 0, (100, "13900.00"), (200, None)), opt("B", 0, (100, "13500.00"), (200, None)),
               opt("C", 1, (100, "5800.00"), (200, "9000.00"))]
    assert bundle_view(options) == {
        "groups": [["A", "B"], ["C"]], "same_quantity": True,
        "scenarios": [{"quantities": [100, 100], "total": {"low": "19300.00", "high": "19700.00"}},
                      {"quantities": [200, 200], "total": None}],
    }
    options = [opt("A", 0, (100, "13900.00")), opt("C", 1, (50, "3000.00"))]
    assert bundle_view(options) == {"groups": [["A"], ["C"]], "same_quantity": False,
                                    "scenarios": [{"quantities": [100, 50], "total": {"low": "16900.00", "high": "16900.00"}}]}
    assert bundle_view([opt("A", None, (100, "1.00")), opt("B", None, (100, "1.00"))]) is None
    assert bundle_view([opt("A", 0, (100, "1.00")), opt("B", 0, (100, "1.00"))]) is None
