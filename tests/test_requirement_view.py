import json

import pytest

from quote_graph.requirement_view import requirement_view


def _a(value):
    return {"status": "answered", "value": value}


def _state(key, answers, ai_message=None):
    return {"archetype_key": key, "answers": answers, "ai_message": ai_message}


def _rows(view):
    return {f["key"]: (f["status"], f["value_name"]) for f in view["fields"]}


ASKING = {"kind": "gap_ask", "keys": ["stage", "firmware_owner", "form_factor"], "text": "...", "example": None}


def test_no_product_yet():
    assert requirement_view(_state(None, {}, {"kind": "product_ask", "text": "...", "example": None}), "zh") == {
        "product": None, "fields": []
    }


def test_four_statuses():
    view = requirement_view(_state("gps_tracker", {"base_route": _a("white_label"), "quantity": _a(500)}, ASKING), "zh")
    assert view["product"] == {"key": "gps_tracker", "name": "GPS 定位器"}
    rows = _rows(view)
    assert rows["base_route"] == ("answered", "公版贴牌") and rows["quantity"] == ("answered", "500 台")
    assert rows["stage"] == ("asking", None) and rows["form_factor"] == ("asking", None)
    assert rows["water_resistance"] == ("defaulted", "IP67")
    assert rows["target_markets"] == ("defaulted", "美国")
    assert rows["certification_owner"] == ("defaulted", "Acme 办") and "certifications" not in rows
    assert rows["runtime"] == ("open", None) and rows["timeline"] == ("open", None)
    first = view["fields"][0]
    assert first == {"key": "base_route", "name": "开发方式", "criticality": "blocking", "status": "answered", "value_name": "公版贴牌",
                     "unconfirmed": False, "from_model": None}
    json.dumps(view)


def test_unconfirmed_marks_asked_but_unknown():
    answers = {"base_route": _a("white_label"), "quantity": {"status": "unknown"}, "runtime": {"status": "unknown"}}
    fields = {f["key"]: f for f in requirement_view(_state("gps_tracker", answers), "zh")["fields"]}
    assert (fields["quantity"]["status"], fields["quantity"]["value_name"], fields["quantity"]["unconfirmed"]) == ("defaulted", "500 ~ 5,000 台", True)
    assert (fields["runtime"]["status"], fields["runtime"]["unconfirmed"]) == ("open", True)
    assert fields["base_route"]["unconfirmed"] is False and fields["water_resistance"]["unconfirmed"] is False


def test_english_names():
    view = requirement_view(_state("gps_tracker", {"base_route": _a("white_label"), "quantity": _a(500)}, ASKING), "en")
    assert view["product"]["name"] == "GPS Tracker"
    rows = _rows(view)
    assert rows["base_route"] == ("answered", "White label") and rows["quantity"] == ("answered", "500 units")
    assert rows["water_resistance"] == ("defaulted", "IP67")
    assert view["fields"][0]["name"] == "Development type"


def test_ranges_splits_and_values():
    rows = _rows(requirement_view(_state("air_quality_monitor", {}), "zh"))
    assert rows["quantity"] == ("defaulted", "500 ~ 5,000 台")
    assert rows["system_composition"] == ("defaulted", "单机检测仪 / 主机加无线传感节点")
    assert rows["base_route"] == ("open", None)
    answers = {"quantity": _a({"min": 500, "max": 1000}), "timeline": _a(8), "target_markets": _a(["us", "eu"]),
               "runtime": _a("每天用 8 小时")}
    rows = _rows(requirement_view(_state("gps_tracker", answers), "en"))
    assert rows["quantity"] == ("answered", "500 ~ 1,000 units")
    tiers = {"quantity": _a([100, 500, 2000, 10000])}
    assert _rows(requirement_view(_state("gps_tracker", tiers), "zh"))["quantity"] == ("answered", "100 / 500 / 2,000 / 10,000 台")
    assert _rows(requirement_view(_state("gps_tracker", tiers), "en"))["quantity"] == ("answered", "100 / 500 / 2,000 / 10,000 units")
    assert rows["timeline"] == ("answered", "8 weeks")
    assert rows["target_markets"] == ("answered", "United States, European Union")
    assert rows["runtime"] == ("answered", "每天用 8 小时")


def test_not_applicable_left_out():
    view = requirement_view(_state("gps_tracker", {"base_route": _a("as_is")}), "zh")
    assert [f["key"] for f in view["fields"]] == ["base_route", "quantity", "timeline"]
    keys = [f["key"] for f in requirement_view(_state("air_quality_monitor", {"system_composition": _a("single_unit")}), "zh")["fields"]]
    assert "room_sensors" not in keys
    keys = [f["key"] for f in requirement_view(_state("air_quality_monitor", {"system_composition": _a("hub_plus_nodes")}), "zh")["fields"]]
    assert "room_sensors" in keys


@pytest.mark.parametrize(
    "ai_message",
    [
        {"kind": "product_ask", "text": "...", "example": None},
        None,
    ],
)
def test_asking_only_when_asking_fields(ai_message):
    rows = _rows(requirement_view(_state("gps_tracker", {"base_route": _a("white_label")}, ai_message), "zh"))
    assert "asking" not in {s for s, _ in rows.values()}
    assert rows["stage"] == ("defaulted", "量产")


def test_unknown_goes_by_default():
    answers = {"water_resistance": {"status": "unknown"}, "runtime": {"status": "unknown"}}
    rows = _rows(requirement_view(_state("gps_tracker", answers), "zh"))
    assert rows["water_resistance"] == ("defaulted", "IP67") and rows["runtime"] == ("open", None)


def test_fallback_product_name():
    view = requirement_view(_state("generic_hardware", {"product_description": _a("儿童智能手表")}), "en")
    assert view["product"] == {"key": "generic_hardware", "name": "Other hardware"}
    assert _rows(view)["product_description"] == ("answered", "儿童智能手表")
