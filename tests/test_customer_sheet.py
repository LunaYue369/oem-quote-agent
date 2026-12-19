import pytest

from fake_llm import FakeClient, Reply
from pricing.quote import OptionSpec, assemble_quote
from quote_graph import customer_sheet, knowledge, llm
from quote_graph.quote_view import quote_view

ARCHETYPES = knowledge.archetypes()
CATALOG = knowledge.catalog()
RULES = knowledge.rules_file()
CONFIG = llm.LLMConfig(model="gpt-4.1", max_tokens=3000, temperature=0, request_timeout_seconds=60)


def _a(value):
    return {"status": "answered", "value": value}


TRACKER_ANSWERS = {
    "base_route": {"status": "unknown"},
    "stage": _a("mass_production"),
    "quantity": {"status": "unknown"},
    "firmware_owner": _a("customer_firmware"), "software_owner": _a("customer_software"),
    "target_markets": _a(["us"]),
    "connectivity": _a("lte_m"),
    "timeline": _a(7),
}
TRACKER_SPECS = [
    OptionSpec("A", "NW-PT30", {"base_route": "white_label"}, "要自己联网上报位置，PT30 走 LTE-M、IP67 防水，公版直接贴牌出货最快"),
    OptionSpec("B", "NW-PT30C", {"base_route": "minor_change"}, "PT30C 用 u-blox 定位模块，还带活动监测，在公版上小改外观"),
]
MANUAL_ANSWERS = {"product_description": _a("NW-CAM03_WIFI"), "base_route": _a("minor_change"), "quantity": _a(500)}
MANUAL_SPECS = [OptionSpec("A", "NW-CAM03_WIFI", {}, "按客户描述的产品记下需求，交给工程师评估")]


def _state(key, answers, specs):
    quote = assemble_quote(ARCHETYPES[key], answers, specs, CATALOG, RULES, "zh")
    return {"quote": quote, "quoted_archetype_key": key, "quoted_answers": answers}


def _views(state):
    archetype = ARCHETYPES[state["quoted_archetype_key"]]
    return [quote_view(state["quote"], archetype, state["quoted_answers"], CATALOG, RULES, lang) for lang in ("zh", "en")]


def _rewrite(*options, names=None):
    out = {"options": [{"key": k, "why": w, "manual_reason": m} for k, w, m in options]}
    if names is not None:
        out["names"] = names
    return out


GOOD_EN = _rewrite(
    ("A", "You want it to report on its own; PT30 uses LTE-M and is IP67, and white label ships fastest.", ""),
    ("B", "PT30C uses a u-blox positioning module and adds activity monitoring, with a minor change to the exterior.", ""),
)
JA_OPTIONS = (
    ("A", "単体で位置を送信したいので、PT30 のホワイトラベルが一番早いです。", ""),
    ("B", "PT30C は無指向性マイクで録音がよりクリアです。", ""),
)


def _ja_names(state):
    zh, en = _views(state)
    return {f"n{i}": f"{e} の訳" for i, (_, e) in enumerate(customer_sheet._name_pairs(zh, en))}


def _money(view):
    return [(s["quantity"], s["unit_price"], s["one_time"], s["total"]) for o in view["options"] for s in o["scenarios"]]


def test_chinese_no_model():
    state = _state("gps_tracker", TRACKER_ANSWERS, TRACKER_SPECS)
    client = FakeClient()
    for language in ("zh", "zh-Hant"):
        view = customer_sheet.customer_sheet(client, state, language, CONFIG)
        assert view["archetype"]["name"] == "GPS 定位器" and view["options"][0]["why"] == TRACKER_SPECS[0].why
    assert client.calls == []


def test_english_rewrites_why_keeps_names_and_money():
    state = _state("gps_tracker", TRACKER_ANSWERS, TRACKER_SPECS)
    client = FakeClient(GOOD_EN)
    view = customer_sheet.customer_sheet(client, state, "en", CONFIG)
    assert len(client.calls) == 1
    assert view["archetype"]["name"] == "GPS Tracker"
    assert view["options"][0]["assumed"][0]["value_name"] == "White label"
    assert [o["why"] for o in view["options"]] == [o["why"] for o in GOOD_EN["options"]]
    assert [o["manual_reason"] for o in view["options"]] == [None, None]
    assert _money(view) == _money(customer_sheet.customer_sheet(FakeClient(), state, "zh", CONFIG))
    user = client.calls[0]["messages"][1]["content"]
    assert "Why this option: 要自己联网上报位置" in user and "Reason for manual quote: none" in user
    assert "Names on the sheet" not in user and user.endswith("Write in this language: English (language code en)")
    assert client.calls[0]["response_format"]["json_schema"]["schema"]["required"] == ["options"]


def test_other_language_rewrites_names_too():
    state = _state("gps_tracker", TRACKER_ANSWERS, TRACKER_SPECS)
    names = _ja_names(state)
    client = FakeClient(_rewrite(*JA_OPTIONS, names=names))
    view = customer_sheet.customer_sheet(client, state, "ja", CONFIG)
    assert view["archetype"]["name"] == "GPS Tracker の訳"
    assert view["options"][0]["assumed"][0]["name"] == "Development type の訳"
    assert view["options"][0]["assumed"][0]["value_name"] == "White label の訳"
    assert next(g for g in view["gaps"] if g["key"] == "base_route")["name"] == "Development type の訳"
    line = view["options"][0]["scenarios"][0]["lines"][0]
    assert (line["name"], line["status_name"]) == ("Certification の訳", "Included の訳")
    assert view["options"][1]["why"] == JA_OPTIONS[1][1]
    assert _money(view) == _money(customer_sheet.customer_sheet(FakeClient(), state, "zh", CONFIG))
    assert (line["status"], view["options"][0]["model"]) == ("priced", "NW-PT30")
    user = client.calls[0]["messages"][1]["content"]
    assert "Names on the sheet:\nn0 | Chinese: GPS 定位器 | English: GPS Tracker\nn1 | Chinese: 开发方式 | English: Development type" in user
    assert user.endswith("Write in this language: 日本語 (language code ja)")
    schema = client.calls[0]["response_format"]["json_schema"]["schema"]
    assert schema["required"] == ["options", "names"] and schema["properties"]["names"]["required"] == list(names)


def test_manual_reason_rewritten():
    state = _state("generic_hardware", MANUAL_ANSWERS, MANUAL_SPECS)
    client = FakeClient(_rewrite(("A", "We noted your requirements for engineering review.", "This needs an engineer to review before quoting.")))
    view = customer_sheet.customer_sheet(client, state, "en", CONFIG)
    assert view["options"][0]["manual_reason"] == "This needs an engineer to review before quoting."
    assert "Reason for manual quote: " + ARCHETYPES["generic_hardware"]["manual_quote"]["zh"] in client.calls[0]["messages"][1]["content"]


def test_retry_then_ok():
    bad = _rewrite(("A", "公版贴牌 ships fastest.", ""), GOOD_EN["options"][1].values())
    client = FakeClient(bad, GOOD_EN)
    view = customer_sheet.customer_sheet(client, _state("gps_tracker", TRACKER_ANSWERS, TRACKER_SPECS), "en", CONFIG)
    assert len(client.calls) == 2 and view["options"][0]["why"] == GOOD_EN["options"][0]["why"]
    assert "the required language is en; the text must not contain Chinese, Japanese or Korean" in client.calls[1]["messages"][-1]["content"]


def test_fails_twice_returns_none():
    state = _state("gps_tracker", TRACKER_ANSWERS, TRACKER_SPECS)
    bad = _rewrite(*[tuple(o.values()) for o in GOOD_EN["options"]], names={k: "name" for k in _ja_names(state)})
    client = FakeClient(bad, bad)
    assert customer_sheet.customer_sheet(client, state, "ja", CONFIG) is None and len(client.calls) == 2


def test_llm_error_returns_none():
    client = FakeClient(Reply(error=RuntimeError("timeout")))
    assert customer_sheet.customer_sheet(client, _state("gps_tracker", TRACKER_ANSWERS, TRACKER_SPECS), "en", CONFIG) is None


def test_check_rewrite_problems():
    zh, en = _views(_state("gps_tracker", TRACKER_ANSWERS, TRACKER_SPECS))
    check = customer_sheet._check_rewrite
    assert check(GOOD_EN, zh, [], "en") == []
    assert check(_rewrite(GOOD_EN["options"][0].values()), zh, [], "en") == ["option keys must be exactly ['A', 'B'] in this order, got ['A']"]
    assert check(_rewrite(("A", " ", ""), ("B", "Clearer.", "Needs review.")), zh, [], "en") == [
        "why of A is empty", "B does not need a manual quote, so manual_reason must be an empty string"
    ]
    assert check(_rewrite(("A", "About $76 each.", ""), ("B", "PT30C ships in 41 days.", "")), zh, [], "en") == [
        "a price or currency appears; prices are shown elsewhere on the sheet and must not be mentioned here", "numbers that are not in the source: ['41', '76']"
    ]
    pairs = [("开发方式", "Development type"), ("1,000 台", "1,000 units")]
    ja = _rewrite(*JA_OPTIONS, names={"n0": " ", "n1": "1,000 台"})
    assert check(ja, zh, pairs, "ja") == ["n0 is empty"]


def test_check_rewrite_manual_missing():
    zh, _ = _views(_state("generic_hardware", MANUAL_ANSWERS, MANUAL_SPECS))
    assert customer_sheet._check_rewrite(_rewrite(("A", "Needs review.", "")), zh, [], "en") == ["A needs a manual quote, so manual_reason must not be empty"]


def test_raises_without_quote():
    with pytest.raises(ValueError, match="no quote has been issued yet"):
        customer_sheet.customer_sheet(FakeClient(), {"quote": None}, "en", CONFIG)
