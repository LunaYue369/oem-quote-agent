import datetime as dt

import pytest

from quote_graph import analyze, knowledge, llm
from tests.fake_llm import FakeClient, Reply

CONFIG = llm.load_config("analyze")
TODAY = dt.date(2026, 10, 5)
TRACKER = knowledge.archetypes()["gps_tracker"]

NOT_MENTIONED = {"status": "not_mentioned", "value": None, "evidence": ""}


def _payload(**items):
    return {f["key"]: items.get(f["key"], NOT_MENTIONED) for f in TRACKER["required_fields"]}


def _said(value, evidence, status="answered"):
    return {"status": status, "value": value, "evidence": evidence}


def _time(kind, amount=None, unit=None, year=None, month=None, day=None, part=None):
    return {"kind": kind, "amount": amount, "unit": unit, "year": year, "month": month, "day": day, "part": part}


def _read(message, *payloads, asked=(), answers=None, messages=None, questions=()):
    client = FakeClient(*payloads)
    got = analyze.read_answers(
        client, messages or [f"Sales: {message}"], message, False, TRACKER, answers or {}, list(asked), list(questions), TODAY, CONFIG
    )
    return got, client


def _strict_ok(node, path="$"):
    if isinstance(node, dict):
        types = node.get("type")
        if types == "object" or (isinstance(types, list) and "object" in types):
            assert node.get("additionalProperties") is False, path
            assert sorted(node["required"]) == sorted(node["properties"]), path
        for k, v in node.items():
            _strict_ok(v, f"{path}.{k}")
    elif isinstance(node, list):
        for i, v in enumerate(node):
            _strict_ok(v, f"{path}[{i}]")


@pytest.mark.parametrize("key", list(knowledge.archetypes()))
def test_schema_is_strict(key):
    schema = analyze.build_schema(knowledge.archetypes()[key])
    assert schema["strict"] is True
    assert list(schema["schema"]["properties"]) == [f["key"] for f in knowledge.archetypes()[key]["required_fields"]]
    _strict_ok(schema["schema"])


def test_schema_value_types():
    props = analyze.build_schema(TRACKER)["schema"]["properties"]
    assert props["base_route"]["properties"]["value"]["enum"] == ["as_is", "white_label", "minor_change", "major_change", "new_design", None]
    assert props["target_markets"]["properties"]["value"]["items"]["enum"] == ["us", "eu", "other"]
    assert props["certification_owner"]["properties"]["value"]["enum"] == ["acme", "customer", "none", None]
    assert props["certifications"]["properties"]["value"]["items"]["enum"] == [
        "fcc", "ce_red", "rohs_reach", "bqb", "un38_3", "other_certification"]
    assert props["quantity"]["properties"]["value"]["required"] == ["exact", "min", "max", "tiers"]
    assert props["timeline"]["properties"]["value"]["properties"]["unit"]["enum"] == ["day", "week", "month", None]
    assert props["runtime"]["properties"]["value"]["type"] == ["string", "null"]


def test_prompt_contents():
    lines = ["Sales: 我要做个定位手表", "AI: 想先确认这几项：Starting point、这次要做到哪一步、数量", "Sales: 第一个"]
    _, client = _read("第一个", _payload(base_route=_said("white_label", "第一个")),
                      asked=["base_route", "stage", "quantity"], messages=lines)
    text = client.calls[0]["messages"][1]["content"]
    assert "- base_route (Starting point, single choice) options: as_is=Off-the-shelf (no logo, no changes, the stock model as it is; a customer who only wants a few stock units to try" in text
    assert "- quantity (Quantity, quantity)" in text
    assert "Existing answers: {}" in text
    assert "Asked last round: base_route (Starting point), stage (How far this round goes), quantity (Quantity)" in text
    assert "\n".join(lines) in text and text.endswith("The turn to analyse: 第一个\n\nWhat the customer asks us in this message: none")
    assert "Base models named in this message: none" in text


def test_prompt_named_model():
    _, client = _read("Customer: 就要 pt30，500 台", _payload(quantity=_said({"exact": 500, "min": None, "max": None, "tiers": None}, "500 台")))
    system, user = client.calls[0]["messages"]
    assert '6. "Base models named in this message" are complete devices on our price list' in system["content"]
    assert "Base models named in this message: NW-PT30 (Pet GPS Tracker)" in user["content"]


def test_prompt_question():
    message = "500 台，认证要多久"
    _, client = _read(message, _payload(quantity=_said({"exact": 500, "min": None, "max": None, "tiers": None}, "500 台")), questions=["认证要多久"])
    system, user = client.calls[0]["messages"]
    assert "7. Questions to us are not answers" in system["content"]
    assert user["content"].endswith("The turn to analyse: 500 台，认证要多久\n\nWhat the customer asks us in this message: 认证要多久")


@pytest.mark.parametrize(
    "message, questions, item, expect",
    [
        ("PT30 支持 LTE-M 吗", ["PT30 支持 LTE-M 吗"], ("connectivity", _said("lte_m", "LTE-M")), {}),
        ("LTE-M 版和蓝牙版哪个好", ["LTE-M 版和蓝牙版哪个好"], ("connectivity", _said(None, "LTE-M 版和蓝牙版哪个好", status="unknown")), {}),
        ("要 LTE-M 的，LTE-M 版贵多少", ["LTE-M 版贵多少"], ("connectivity", _said("lte_m", "LTE-M")),
         {"connectivity": {"status": "answered", "value": "lte_m"}}),
        ("500 台，认证要多久", ["认证要多久"], ("quantity", _said({"exact": 500, "min": None, "max": None, "tiers": None}, "500 台")),
         {"quantity": {"status": "answered", "value": 500}}),
        ("我想要走 LTE-M 的", [], ("connectivity", _said("lte_m", "LTE-M")),
         {"connectivity": {"status": "answered", "value": "lte_m"}}),
        ("能做 1000 台吗", ["能做 1000 台吗"], ("quantity", _said({"exact": 1000, "min": None, "max": None, "tiers": None}, "1000 台")), {}),
        ("Customer: PT30 支持 LTE-M 吗\nSales: 要不定成 100 台吧？", ["PT30 支持 LTE-M 吗", "要不定成 100 台吧？"],
         ("quantity", _said({"exact": 100, "min": None, "max": None, "tiers": None}, "100 台")), {}),
    ],
)
def test_evidence_in_question_not_recorded(message, questions, item, expect):
    key, said = item
    got, client = _read(message, _payload(**{key: said}), questions=questions)
    assert got == expect
    assert len(client.calls) == 1


def test_answers_by_type():
    message = "白牌就行，固件我们自己的，卖美国和欧洲，先做 500 到 1000 台，每天用 8 小时，年底前要，防水等级还没想好"
    got, client = _read(message, _payload(
        base_route=_said("white_label", "白牌就行"),
        firmware_owner=_said("customer_firmware", "固件我们自己的"),
        target_markets=_said(["us", "eu"], "卖美国和欧洲"),
        quantity=_said({"exact": None, "min": 500, "max": 1000, "tiers": None}, "500 到 1000 台"),
        runtime=_said("每天用 8 小时", "每天用 8 小时"),
        timeline=_said(_time("date", month=12, part="end"), "年底前要"),
        water_resistance=_said(None, "防水等级还没想好", status="unknown"),
    ))
    assert got == {
        "base_route": {"status": "answered", "value": "white_label"},
        "firmware_owner": {"status": "answered", "value": "customer_firmware"},
        "target_markets": {"status": "answered", "value": ["us", "eu"]},
        "quantity": {"status": "answered", "value": {"min": 500, "max": 1000}},
        "water_resistance": {"status": "unknown"},
        "runtime": {"status": "answered", "value": "每天用 8 小时"},
        "timeline": {"status": "answered", "value": 13},
    }
    assert len(client.calls) == 1


@pytest.mark.parametrize(
    "quantity, expect",
    [
        ({"exact": 500, "min": None, "max": None, "tiers": None}, 500),
        ({"exact": None, "min": 500, "max": 1000, "tiers": None}, {"min": 500, "max": 1000}),
        ({"exact": None, "min": 800, "max": 800, "tiers": None}, 800),
        ({"exact": None, "min": None, "max": None, "tiers": [100, 500, 2000, 10000, 50000]}, [100, 500, 2000, 10000, 50000]),
        ({"exact": None, "min": None, "max": None, "tiers": [2000, 100, 500, 100]}, [100, 500, 2000]),
        ({"exact": None, "min": None, "max": None, "tiers": [500, 500]}, 500),
        ({"exact": 500, "min": None, "max": None, "tiers": []}, 500),
    ],
)
def test_quantity_shapes(quantity, expect):
    got, _ = _read("先做这么多台", _payload(quantity=_said(quantity, "这么多台")))
    assert got == {"quantity": {"status": "answered", "value": expect}}


@pytest.mark.parametrize(
    "message, evidence, expect",
    [
        ("Customer: The PRD gives no fixed target price or delivery date.\nSales: 先出个草稿", "no fixed target price",
         {"status": "unknown", "said_by": "customer"}),
        ("Customer: 想做个定位器\nSales: 目标价客户没提", "目标价客户没提", {"status": "unknown"}),
        ("Customer: 目标价还没定\nSales: 目标价客户没提", "目标价客户没提", {"status": "unknown"}),
        ("Customer: 目标价还没定\nSales: 他们预算没批", "目标价还没定；预算没批", {"status": "unknown", "said_by": "customer"}),
        ("Sales: 目标价不知道", "目标价不知道", {"status": "unknown"}),
        ("目标价还没定", "目标价还没定", {"status": "unknown"}),
    ],
)
def test_unknown_remembers_when_the_customer_said_it(message, evidence, expect):
    said = {"status": "unknown", "value": None, "evidence": evidence}
    got, client = _read(message, _payload(target_unit_price=said), _also())
    assert got == {"target_unit_price": expect}
    assert len(client.calls) == (2 if "said_by" in expect else 1)


def _also(**items):
    return {f["key"]: {"stance": "undecided" if f["key"] in items else "not_mentioned", "evidence": items.get(f["key"], "")} for f in TRACKER["required_fields"]}


def test_looks_again_for_other_things_the_customer_said_they_do_not_have():
    message = "Customer: The PRD gives no fixed target price or delivery date. Is 500 units ok, or what packaging do you offer?\nSales: 防水客户没提"
    first = _payload(
        target_unit_price={"status": "unknown", "value": None, "evidence": "no fixed target price"},
        water_resistance={"status": "unknown", "value": None, "evidence": "防水客户没提"},
    )
    declined = {"status": "unknown", "said_by": "customer"}
    got, client = _read(message, first, _also(timeline="delivery date"))
    assert got == {"target_unit_price": declined, "water_resistance": {"status": "unknown"}, "timeline": declined}
    asked = client.calls[1]["messages"][1]["content"]
    assert "- timeline (" in asked and "- target_unit_price (Target unit price), based on 'no fixed target price'" in asked
    assert asked.endswith("The customer's words:\nThe PRD gives no fixed target price or delivery date. Is 500 units ok, or what packaging do you offer?")
    assert list(client.calls[1]["response_format"]["json_schema"]["schema"]["properties"]).count("target_unit_price") == 0
    got, _ = _read(message, first, _also(water_resistance="防水客户没提", runtime="no battery target"))
    assert got == {"target_unit_price": declined, "water_resistance": {"status": "unknown"}}
    got, _ = _read(message, first, _also(packaging="what packaging do you offer"), questions=["what packaging do you offer?"])
    assert got == {"target_unit_price": declined, "water_resistance": {"status": "unknown"}}
    got, client = _read(message, first, _also(timeline="delivery date"), answers={"timeline": {"status": "answered", "value": 8}})
    assert "timeline" not in got and "- timeline (" not in client.calls[1]["messages"][1]["content"]
    got, client = _read("Customer: 500 台\nSales: 防水客户没提", _payload(water_resistance={"status": "unknown", "value": None, "evidence": "防水客户没提"}))
    assert len(client.calls) == 1
    got, _ = _read(message, first, Reply({}, error=RuntimeError("boom")))
    assert got == {"target_unit_price": declined, "water_resistance": {"status": "unknown"}}
    hint = {"status": "not_mentioned", "value": None, "evidence": "no fixed target price or delivery date"}
    got, client = _read(message, _payload(target_unit_price=hint), _also(target_unit_price="no fixed target price", timeline="delivery date"))
    assert got == {"target_unit_price": declined, "timeline": declined}
    assert "Already recorded (customer said none, undecided or unknown):\nnone\n" in client.calls[1]["messages"][1]["content"]
    got, client = _read(message, _payload(water_resistance={"status": "not_mentioned", "value": None, "evidence": "防水客户没提"}))
    assert got == {} and len(client.calls) == 1
    decided = _also(timeline="delivery date")
    decided["water_resistance"] = {"stance": "decided", "evidence": "防水客户没提"}
    decided["runtime"] = {"stance": "decided", "evidence": "no fixed target price"}
    got, _ = _read(message, first, decided)
    assert got == {"target_unit_price": declined, "water_resistance": {"status": "unknown"}, "timeline": declined}
    got, client = _read(message, first, _also(timeline="delivery date", stage="no fixed target price", quantity="delivery date"))
    assert got == {"target_unit_price": declined, "water_resistance": {"status": "unknown"}, "timeline": declined}
    looked = client.calls[1]["response_format"]["json_schema"]["schema"]["properties"]
    assert not {"base_route", "stage", "quantity", "firmware_owner", "software_owner"} & set(looked) and "timeline" in looked
    later = "Customer: No target unit price is given."
    history = ["Customer: The PRD gives no fixed delivery date.", "AI: ok", later]
    price = _payload(target_unit_price={"status": "unknown", "value": None, "evidence": "No target unit price is given"})
    got, client = _read(later, price, _also(timeline="no fixed delivery date"), messages=history)
    assert got == {"target_unit_price": declined, "timeline": declined}
    assert client.calls[1]["messages"][1]["content"].endswith("The PRD gives no fixed delivery date.\nNo target unit price is given.")


def test_time_that_cannot_convert_is_unknown():
    got, client = _read("9 月底要", _payload(timeline=_said(_time("date", year=2026, month=9, part="end"), "9 月底要")))
    assert got == {"timeline": {"status": "unknown"}} and len(client.calls) == 1


def test_evidence_in_several_parts():
    message = "MCU: STM32U5 with BLE 6.0\nPMIC: BG95-M3\nIMU: LSM6DS3TR-C\n先做 500 台"
    value = "STM32U5; BG95-M3; LSM6DS3TR-C"
    got, client = _read(message, _payload(key_components=_said(value, "STM32U5 with BLE 6.0; BG95-M3; LSM6DS3TR-C")))
    assert got == {"key_components": {"status": "answered", "value": value}} and len(client.calls) == 1
    for evidence in ("STM32U5；BG95-M3", "STM32U5 ... LSM6DS3TR-C", "BG95-M3\nIMU: LSM6DS3TR-C", "BG95-M3…LSM6DS3TR-C"):
        got, _ = _read(message, _payload(key_components=_said(value, evidence)))
        assert "key_components" in got, evidence
    got, _ = _read("认证要 FCC; CE，先做 500 台", _payload(runtime=_said("FCC; CE", "FCC; CE")))
    assert "runtime" in got


def test_evidence_part_not_in_message_dropped(capsys):
    message = "MCU: STM32U5\n先做 500 台"
    bad = _payload(key_components=_said("STM32U5; BG95-M3", "STM32U5; BG95-M3 电源芯片"))
    got, client = _read(message, bad, bad)
    assert got == {} and len(client.calls) == 2
    assert "the span 'BG95-M3 电源芯片' in the evidence for key_components is not in this message; copy every span verbatim" in client.calls[1]["messages"][-1]["content"]
    assert "dropped: key_components" in capsys.readouterr().out


def test_evidence_parts_and_questions():
    message = "主控用 STM32U5，电源芯片能用 BG95-M3 吗"
    item = _said("STM32U5; BG95-M3", "STM32U5；BG95-M3")
    got, _ = _read(message, _payload(key_components=item), questions=["电源芯片能用 BG95-M3 吗"])
    assert "key_components" in got
    got, _ = _read(message, _payload(key_components=item), questions=["主控用 STM32U5，电源芯片能用 BG95-M3 吗"])
    assert got == {}


def test_duration():
    got, _ = _read("三个月内要", _payload(timeline=_said(_time("duration", amount=3, unit="month"), "三个月内")))
    assert got == {"timeline": {"status": "answered", "value": 13}}


@pytest.mark.parametrize(
    "item, problem",
    [
        (_said("white_label", "白牌"), "is not in this message"),
        (_said("white_label", ""), "evidence is empty"),
        (_said(None, "贴牌"), "must be one of these options"),
    ],
)
def test_bad_item_retried_then_dropped(item, problem, capsys):
    message = "贴牌，先做 500 台"
    bad = _payload(base_route=item, quantity=_said({"exact": 500, "min": None, "max": None, "tiers": None}, "先做 500 台"))
    got, client = _read(message, bad, bad)
    assert got == {"quantity": {"status": "answered", "value": 500}}
    assert len(client.calls) == 2
    retry = client.calls[1]["messages"]
    assert retry[-2]["role"] == "assistant" and retry[-1]["role"] == "user"
    assert problem in retry[-1]["content"] and "base_route" in retry[-1]["content"]
    assert "dropped: base_route" in capsys.readouterr().out


def test_retry_fixes_it():
    message = "先做 500 台"
    first = _payload(quantity=_said({"exact": 500, "min": 500, "max": 1000, "tiers": None}, "先做 500 台"))
    second = _payload(quantity=_said({"exact": 500, "min": None, "max": None, "tiers": None}, "先做 500 台"))
    got, client = _read(message, first, second)
    assert got == {"quantity": {"status": "answered", "value": 500}}
    assert "fill exactly one form" in client.calls[1]["messages"][-1]["content"]


def test_bad_range_order():
    message = "1000 到 500 台"
    bad = _payload(quantity=_said({"exact": None, "min": 1000, "max": 500, "tiers": None}, "1000 到 500 台"))
    got, client = _read(message, bad, bad)
    assert got == {} and len(client.calls) == 2


def test_nothing_mentioned():
    got, client = _read("我要做个定位手表", _payload())
    assert got == {} and len(client.calls) == 1


def test_uses_analyze_config():
    _, client = _read("我要做个定位手表", _payload())
    assert client.calls[0]["model"] == CONFIG.model and client.calls[0]["max_tokens"] == CONFIG.max_tokens


def test_prompt_whole_note():
    said = "Customer: 室内也要能找到，先做 500 台\nCustomer: 我要做个定位手表"
    _, plain = analyze.build_messages([], said, False, TRACKER, {}, [], [])
    _, whole = analyze.build_messages([], said, True, TRACKER, {}, [], [])
    assert f"The turn to analyse: {said}" in plain["content"] and analyze.WHOLE_NOTE not in plain["content"]
    assert f"The turn to analyse: {analyze.WHOLE_NOTE}\n{said}" in whole["content"]
    assert "the later statement wins" in analyze.WHOLE_NOTE


def test_prompt_has_why():
    _, user = analyze.build_messages(["Sales: 我要做个定位手表"], "我要做个定位手表", False, TRACKER, {}, [], "")
    for f in TRACKER["required_fields"]:
        if f.get("why"):
            assert f"  Why we ask: {f['why']}" in user["content"], f["key"]
    keys = {f["key"] for f in TRACKER["required_fields"] if f.get("why")}
    assert {"enclosure", "sample_quantity"} <= keys
