import copy
from dataclasses import replace
from types import SimpleNamespace

import pytest

from pricing.quote import OptionSpec, assemble_quote
from quote_graph import knowledge, llm, options, stance
from quote_graph.options import OptionSpace, option_space
from tests.fake_llm import FakeClient, Reply

ROUTES = ["white_label", "minor_change", "major_change", "new_design"]

TRACKER_MODELS = ["NW-PT20B", "NW-PT30C", "NW-PT40A", "NW-PT40B", "NW-PT20", "NW-PT30", "NW-TAG01", "NW-TAG02",
                  "NW-AT01", "NW-AT02_PCBA", "NW-AT03", "NW-AT04", "NW-AT05", "CX216_MD", "CX216_DEV", "NW-KW01", "NW-KW02", "NW-KW03"]
MONITOR_MODELS = ["NW-AQ10", "NW-SN01", "NW-SN03"]


def _a(value):
    return {"status": "answered", "value": value}


UNKNOWN = {"status": "unknown"}


@pytest.mark.parametrize(
    "key, answers, expected",
    [
        ("gps_tracker", {}, OptionSpace(TRACKER_MODELS, {"base_route": ROUTES})),
        ("gps_tracker", {"connectivity": _a("lte_m")}, OptionSpace(TRACKER_MODELS, {"base_route": ROUTES})),
        ("gps_tracker", {"base_route": UNKNOWN}, OptionSpace(TRACKER_MODELS, {"base_route": ROUTES})),
        ("gps_tracker", {"base_route": _a("white_label")}, OptionSpace(TRACKER_MODELS, {})),
        ("gps_tracker", {"base_route": _a("as_is")}, OptionSpace(TRACKER_MODELS, {})),
        ("air_quality_monitor", {},
         OptionSpace(MONITOR_MODELS,
                     {"system_composition": ["single_unit", "hub_plus_nodes"], "base_route": ROUTES})),
        ("air_quality_monitor", {"system_composition": _a("single_unit")}, OptionSpace(MONITOR_MODELS, {"base_route": ROUTES})),
        ("air_quality_monitor", {"system_composition": _a("hub_plus_nodes")},
         OptionSpace(MONITOR_MODELS, {"base_route": ["new_design"]})),
        ("air_quality_monitor", {"base_route": _a("white_label")},
         OptionSpace(MONITOR_MODELS, {"system_composition": ["single_unit"]})),
        ("air_quality_monitor", {"base_route": _a("as_is")}, OptionSpace(MONITOR_MODELS, {})),
        ("air_quality_monitor", {"base_route": _a("new_design")},
         OptionSpace(MONITOR_MODELS, {"system_composition": ["single_unit", "hub_plus_nodes"]})),
        ("generic_hardware", {}, OptionSpace([], {"base_route": ROUTES})),
    ],
)
def test_option_space(key, answers, expected):
    assert option_space(knowledge.archetypes()[key], answers) == expected


@pytest.mark.parametrize("key", ["gps_tracker", "air_quality_monitor"])
def test_space_passes_assemble_quote_checks(key):
    archetype = knowledge.archetypes()[key]
    space = option_space(archetype, {})
    for model in space.models:
        assume = {k: v[0] for k, v in space.assume_choices.items()}
        quote = assemble_quote(archetype, {}, [OptionSpec("A", model, assume, "")], knowledge.catalog(), knowledge.rules_file(), "zh")
        assert quote.options[0].model == model
    for k, values in space.assume_choices.items():
        for v in values:
            assume = {kk: vv[0] for kk, vv in space.assume_choices.items()} | {k: v}
            assemble_quote(archetype, {}, [OptionSpec("A", space.models[0], assume, "")], knowledge.catalog(), knowledge.rules_file(), "zh")


CONFIG = llm.load_config("options")

TRACKER_ANSWERS = {"connectivity": _a("lte_m"), "quantity": _a(500), "base_route": UNKNOWN}
MESSAGES = ["Sales: 想做个定位器，要能自己联网上报位置", "AI: 想先确认这几项：...", "Sales: 先 500 台"]

NO_CHECK = {"connectivity": ""}


def _quotes(model, all_lines=False):
    specs = next(p["specs_raw"] for p in knowledge.catalog()["products"] if p["model"] == model)
    return specs.splitlines() if all_lines else [specs.splitlines()[0]]


GOOD = {
    "options": [
        {"model": "NW-PT30", "base_route": "white_label", "spec_quotes": ["Connectivity: LTE-M / NB-IoT + Bluetooth 5.0"],
         "spec_checks": NO_CHECK, "why": " 要自己联网上报位置，PT30 走 LTE-M、IP67 防水，公版直接贴牌出货最快 "},
        {"model": "NW-PT30C", "base_route": "minor_change", "spec_quotes": _quotes("NW-PT30C"),
         "spec_checks": NO_CHECK, "why": "PT30C 用 u-blox 定位模块，还带活动监测；在公版上小改外观"},
    ],
}


@pytest.fixture(autouse=True)
def stances(monkeypatch):
    fake = SimpleNamespace(table={}, calls=[], bundle=None, bundle_calls=[])

    def read(client, messages, models, config):
        fake.calls.append((messages, models))
        assert config == llm.load_config("stance")
        return {m: fake.table.get(m, stance.WANT) for m in models}

    def bundle(client, messages, models, config):
        fake.bundle_calls.append(models)
        return fake.bundle

    monkeypatch.setattr(stance, "read_stances", read)
    monkeypatch.setattr(stance, "read_bundle", bundle)
    return fake


def _draft(*replies, messages=MESSAGES, answers=TRACKER_ANSWERS, key="gps_tracker", revision=None, language=None):
    client = FakeClient(*replies)
    specs, is_fallback = options.draft_options(
        client, messages, messages[-1].removeprefix("Sales: "), knowledge.archetypes()[key], answers, knowledge.catalog(),
        revision, language, CONFIG,
    )
    return specs, is_fallback, client


def test_schema_follows_space():
    space = OptionSpace(["NW-AQ10", "NW-SN01"], {"system_composition": ["single_unit", "hub_plus_nodes"], "base_route": ROUTES})
    item = options.build_schema(space, ["connectivity"])["schema"]["properties"]["options"]["items"]
    assert item["required"] == ["model", "system_composition", "base_route", "spec_quotes", "spec_checks", "why"]
    assert (item["properties"]["spec_quotes"]["minItems"], item["properties"]["spec_quotes"]["maxItems"]) == (1, 3)
    assert item["properties"]["model"]["enum"] == ["NW-AQ10", "NW-SN01"]
    assert item["properties"]["base_route"]["enum"] == ROUTES
    assert options.build_schema(OptionSpace(["NW-PT30"], {}), [])["schema"]["properties"]["options"]["items"]["required"] == [
        "model", "spec_quotes", "why"
    ]


def test_prompt():
    answers = {**TRACKER_ANSWERS, "target_markets": _a(["us", "eu"]), "timeline": _a(7)}
    space = option_space(knowledge.archetypes()["gps_tracker"], answers)
    prompt = options.build_messages(
        MESSAGES, "先 500 台", knowledge.archetypes()["gps_tracker"], answers, space, [], [], knowledge.catalog(), None, "zh"
    )
    assert len(prompt) == 2
    text = prompt[1]["content"]
    assert "- How it reports its position: Cellular LTE-M / NB-IoT, reports on its own" in text
    assert "- Starting point: customer does not know" in text
    assert "- Countries or regions where it will be sold: United States, European Union" in text and "7 weeks" in text
    assert "## Pet trackers (PT series, cellular)" in text and "GNSS module: u-blox MAX-M10S" in text
    assert "prices" not in text and "33.00" not in text
    assert "white_label=White label" in text
    assert text.endswith("This turn from sales: 先 500 台\nWrite in this language: 中文 (language code zh)")
    assert "Do not write quantities or lead times" in options.build_messages(
        MESSAGES, "先 500 台", knowledge.archetypes()["gps_tracker"], answers, space, [], [], knowledge.catalog(), None, "zh"
    )[0]["content"]
    assert "do not just say 'supports Wi-Fi positioning'" in options.SYSTEM_PROMPT


def test_drafts_options():
    specs, is_fallback, client = _draft(GOOD)
    assert len(client.calls) == 1
    assert is_fallback is False
    assert specs == [
        OptionSpec("A", "NW-PT30", {"base_route": "white_label"}, "要自己联网上报位置，PT30 走 LTE-M、IP67 防水，公版直接贴牌出货最快", dict(NO_CHECK)),
        OptionSpec("B", "NW-PT30C", {"base_route": "minor_change"}, "PT30C 用 u-blox 定位模块，还带活动监测；在公版上小改外观", dict(NO_CHECK)),
    ]
    assemble_quote(knowledge.archetypes()["gps_tracker"], TRACKER_ANSWERS, specs, knowledge.catalog(), knowledge.rules_file(), "zh")


def test_named_model_narrows_schema():
    messages = ["Sales: 就用 pt30 做个定位器", "AI: 想先确认这几项：...", "Sales: 先 500 台"]
    good = {"options": [{"model": "NW-PT30", "base_route": "white_label", "spec_quotes": _quotes("NW-PT30"),
                                         "spec_checks": NO_CHECK, "why": "按客户点名的 PT30 贴牌"}]}
    specs, is_fallback, client = _draft(good, messages=messages)
    schema = client.calls[0]["response_format"]["json_schema"]["schema"]
    assert schema["properties"]["options"]["items"]["properties"]["model"]["enum"] == ["NW-PT30"]
    assert "the customer named NW-PT30" in client.calls[0]["messages"][1]["content"]
    assert [s.model for s in specs] == ["NW-PT30"]


def _opt(model="NW-PT30", route="white_label", why="PT30 走 LTE-M", quotes=None, checks=NO_CHECK):
    opt = {"model": model, "base_route": route, "spec_quotes": quotes if quotes is not None else _quotes(model), "spec_checks": checks, "why": why}
    return opt if checks is not None else {k: v for k, v in opt.items() if k != "spec_checks"}


@pytest.mark.parametrize(
    "bad, problem",
    [
        ({"options": []}, "expected 1 to 3 options, got 0"),
        ({"options": [_opt(), _opt(route="minor_change"), _opt(route="major_change"), _opt(route="new_design")]},
         "expected 1 to 3 options, got 4"),
        ({"options": [_opt(model="NW-AQ10")]}, "model NW-AQ10 of option 1 is not allowed"),
        ({"options": [_opt(route="minor-change")]}, "base_route of option 1 must be one of"),
        ({"options": [_opt(), _opt()]}, "option 2 is identical to option 1"),
        ({"options": [_opt(why="  ")]}, "why of option 1 is empty"),
        ({"options": [_opt(why="每台只要 $59")]}, "why of option 1 must not contain a price"),
        ({"options": [_opt("NW-PT20", quotes=["Dual-band GNSS with dead reckoning"])]},
         "a spec quote of option 1 is not in the spec text of NW-PT20: Dual-band GNSS with dead reckoning"),
        ({"options": [_opt(quotes=[" "])]}, "a spec quote of option 1 is not in the spec text of NW-PT30"),
        ({"options": [_opt(quotes=["；".join(_quotes("NW-PT30", all_lines=True))])]},
         "a spec quote of option 1 is too long"),
    ],
)
def test_bad_then_fixed(bad, problem):
    specs, is_fallback, client = _draft(bad, GOOD)
    assert len(client.calls) == 2
    retry = client.calls[1]["messages"]
    assert retry[-2]["role"] == "assistant" and retry[-1]["role"] == "user" and problem in retry[-1]["content"]
    assert is_fallback is False
    assert [s.model for s in specs] == ["NW-PT30", "NW-PT30C"]


@pytest.mark.parametrize(
    "answers, messages, model",
    [
        (TRACKER_ANSWERS, MESSAGES, "NW-PT20B"),
        ({"quantity": _a(500)}, ["Sales: 想做个定位器，先 500 台"], "NW-PT20B"),
        (TRACKER_ANSWERS, ["Sales: 想用 pt40b 做定位器，先 500 台"], "NW-PT40B"),
    ],
)
def test_bad_twice_falls_back(answers, messages, model, capsys):
    bad = {"options": []}
    specs, is_fallback, client = _draft(bad, bad, messages=messages, answers=answers)
    assert len(client.calls) == 2
    assert is_fallback is True
    assert [(s.key, s.model, s.assume) for s in specs] == [("A", model, {"base_route": "white_label"})]
    assert specs[0].why.startswith("按") and model in specs[0].why and "公版贴牌" in specs[0].why
    assert "[options] falling back to fixed rules" in capsys.readouterr().out
    assemble_quote(knowledge.archetypes()["gps_tracker"], answers, specs, knowledge.catalog(), knowledge.rules_file(), "zh")


@pytest.mark.parametrize(
    "language, why",
    [
        ("zh", "按宠物定位器（PT 系列）里的 NW-PT20B、公版贴牌拟的参考方案"),
        (None, "按宠物定位器（PT 系列）里的 NW-PT20B、公版贴牌拟的参考方案"),
        ("en", "Reference option based on the NW-PT20B from Pet trackers (PT series), White label"),
        ("es", "Reference option based on the NW-PT20B from Pet trackers (PT series), White label"),
    ],
)
def test_fallback_why_follows_language(language, why):
    bad = {"options": []}
    specs, is_fallback, _ = _draft(bad, bad, language=language)
    assert is_fallback is True and specs[0].why == why


def test_fallback_why_monitor_two_assumptions():
    bad = {"options": []}
    specs, _, _ = _draft(bad, bad, messages=["Sales: I want an air quality monitor"], answers={}, key="air_quality_monitor", language="en")
    assert specs[0].why == "Reference option based on the NW-AQ10 from Standalone monitors, Standalone monitor, White label"


def test_call_failed_falls_back(capsys):
    specs, is_fallback, client = _draft(Reply(error=RuntimeError("网络断了")))
    assert len(client.calls) == 1
    assert is_fallback is True
    assert [s.model for s in specs] == ["NW-PT20B"]
    assert "request failed" in capsys.readouterr().out


def test_monitor_fallback_assumes_split():
    bad = {"options": []}
    specs, is_fallback, _ = _draft(bad, bad, messages=["Sales: 想做个空气检测仪"], answers={}, key="air_quality_monitor")
    assert specs[0].assume == {"system_composition": "single_unit", "base_route": "white_label"}
    assemble_quote(knowledge.archetypes()["air_quality_monitor"], {}, specs, knowledge.catalog(), knowledge.rules_file(), "zh")


MANUAL = "按客户描述的产品记下需求，交给工程师评估"
SPK = ["Sales: 你们那个 NW-CAM03_WIFI 能卖吗"]


@pytest.mark.parametrize(
    "messages, route, spec, priced",
    [
        (["Sales: 想做个智能手表"], None, OptionSpec("A", None, {}, MANUAL), False),
        (["Sales: 想做个智能手表"], "as_is",
         OptionSpec("A", None, {}, MANUAL + "；客户要原样购买的话，要问清是价目表上的哪一款"), False),
        (["Sales: 想做个智能手表", "AI: 报价：A 方案 NW-PT30，..."], None, OptionSpec("A", None, {}, MANUAL), False),
        (SPK, "as_is", OptionSpec("A", "NW-CAM03_WIFI", {}, "按价目表上的 NW-CAM03_WIFI 原样购买报价"), True),
        (SPK, "white_label", OptionSpec("A", "NW-CAM03_WIFI", {}, "按价目表上的 NW-CAM03_WIFI 公版贴牌报价"), True),
        (SPK, "minor_change",
         OptionSpec("A", "NW-CAM03_WIFI", {}, "在价目表上的 NW-CAM03_WIFI 基础上改动，附上它的价目表单价，仅供参考"), False),
        (SPK, None,
         OptionSpec("A", "NW-CAM03_WIFI", {"base_route": "white_label"},
                    "按价目表上的 NW-CAM03_WIFI 公版贴牌报价；客户如果只要原样购买、不贴牌，改成原样购买"), True),
    ],
)
def test_fallback_archetype_not_drafted(messages, route, spec, priced):
    archetype = knowledge.archetypes()["generic_hardware"]
    answers = {"quantity": _a(500), **({"base_route": _a(route)} if route else {})}
    client = FakeClient()
    specs, is_fallback = options.draft_options(
        client, messages, messages[-1].removeprefix("Sales: "), archetype, answers, knowledge.catalog(), None, None, CONFIG,
    )
    assert client.calls == [] and is_fallback is False
    assert specs == [spec]
    option = assemble_quote(archetype, answers, specs, knowledge.catalog(), knowledge.rules_file(), "zh").options[0]
    assert (option.manual_reason is None) is priced
    assert (option.scenarios[0].total_low_usd is not None) is priced


@pytest.mark.parametrize(
    "messages, route, why",
    [
        (["Sales: I want a smart watch"], None,
         "Requirements recorded from the customer's description and passed to an engineer for evaluation"),
        (["Sales: I want a smart watch"], "as_is",
         "Requirements recorded from the customer's description and passed to an engineer for evaluation; "
         "if the customer wants to buy a product as is, ask which model on our price list"),
        (SPK, "as_is", "Quoted from our price list: NW-CAM03_WIFI, bought as is"),
        (SPK, "white_label", "Quoted from our price list: NW-CAM03_WIFI, white-labeled with the customer's branding"),
        (SPK, "minor_change", "Changes based on the NW-CAM03_WIFI from our price list; its list unit price is attached for reference only"),
        (SPK, None, "Quoted from our price list: NW-CAM03_WIFI, white-labeled with the customer's branding; "
                    "if the customer only wants to buy it as is without branding, switch to as-is"),
    ],
)
def test_fallback_archetype_why_in_english(messages, route, why):
    archetype = knowledge.archetypes()["generic_hardware"]
    answers = {"quantity": _a(500), **({"base_route": _a(route)} if route else {})}
    specs, _ = options.draft_options(
        FakeClient(), messages, messages[-1].removeprefix("Sales: "), archetype, answers, knowledge.catalog(), None, "en", CONFIG,
    )
    assert specs[0].why == why
    option = assemble_quote(archetype, answers, specs, knowledge.catalog(), knowledge.rules_file(), "en").options[0]
    assert option.manual_reason in (None, archetype["manual_quote"]["en"])


def _monitor(model="NW-AQ10", comp="single_unit", route="white_label", why="单机空气检测仪，公版直接贴牌"):
    return {"model": model, "system_composition": comp, "base_route": route, "spec_quotes": _quotes(model), "why": why}


def test_requires_in_prompt():
    good = {"options": [_monitor()]}
    _, _, client = _draft(good, messages=["Sales: 想做个空气检测仪"], answers={}, key="air_quality_monitor")
    assert "- Constraint: when system_composition is hub_plus_nodes, base_route must be new_design. Reason: There is no stock hub." in (
        client.calls[0]["messages"][1]["content"]
    )


def test_requires_violation_then_fixed():
    bad = {"options": [_monitor(), _monitor("NW-SN03", "hub_plus_nodes", "white_label", "传感节点方案")]}
    good = {"options": [_monitor(), _monitor("NW-SN03", "hub_plus_nodes", "new_design", "传感节点方案")]}
    specs, is_fallback, client = _draft(bad, good, messages=["Sales: 想做个空气检测仪"], answers={}, key="air_quality_monitor")
    assert len(client.calls) == 2
    assert "option 2 is invalid: when system_composition is hub_plus_nodes, base_route must be one of ['new_design']" in (
        client.calls[1]["messages"][-1]["content"]
    )
    assert specs[1].assume == {"system_composition": "hub_plus_nodes", "base_route": "new_design"}


def test_requires_fallback():
    bad = {"options": []}
    answers = {"system_composition": _a("hub_plus_nodes")}
    specs, is_fallback, _ = _draft(bad, bad, messages=["Sales: 想做主机加传感节点的空气检测方案"], answers=answers, key="air_quality_monitor")
    assert specs[0].assume == {"base_route": "new_design"}


def test_fallback_skips_violating_value():
    archetype = copy.deepcopy(knowledge.archetypes()["air_quality_monitor"])
    comp = next(f for f in archetype["required_fields"] if f["key"] == "system_composition")
    comp["default"]["values"] = ["hub_plus_nodes", "single_unit"]
    bad = {"options": []}
    specs, _ = options.draft_options(
        FakeClient(bad, bad), ["Sales: 想做个空气检测仪"], "想做个空气检测仪", archetype, {}, knowledge.catalog(), None, None, CONFIG
    )
    assert specs[0].assume == {"system_composition": "hub_plus_nodes", "base_route": "new_design"}


def test_named_models_each_used():
    messages = ["Sales: 想做个定位器，pt20 和 pt40b 都看看", "AI: 想先确认这几项：...", "Sales: 先 500 台"]
    only_one = {"options": [_opt("NW-PT20"), _opt("NW-PT20", "minor_change")]}
    both = {"options": [_opt("NW-PT20"), _opt("NW-PT40B")]}
    specs, is_fallback, client = _draft(only_one, both, messages=messages)
    schema = client.calls[0]["response_format"]["json_schema"]["schema"]
    assert schema["properties"]["options"]["items"]["properties"]["model"]["enum"] == ["NW-PT40B", "NW-PT20"]
    assert "(the customer named NW-PT40B, NW-PT20; choose only among these, and use each of NW-PT40B, NW-PT20 in at least one option)" in (
        client.calls[0]["messages"][1]["content"]
    )
    assert "the customer named NW-PT40B; at least one option must use it" in client.calls[1]["messages"][-1]["content"]
    assert [s.model for s in specs] == ["NW-PT20", "NW-PT40B"] and is_fallback is False


def test_named_models_more_than_three():
    messages = ["Sales: tag01、tag02、pt20、pt30 都报一下"]
    good = {"options": [_opt("NW-PT20", checks=None), _opt("NW-PT30", checks=None), _opt("NW-TAG01", checks=None)]}
    specs, is_fallback, client = _draft(good, messages=messages, answers={})
    assert len(client.calls) == 1 and is_fallback is False
    assert "use each of NW-PT20, NW-PT30, NW-TAG01 in at least one option" in client.calls[0]["messages"][1]["content"]


def test_spec_quote_across_line_break():
    good = {"options": [_opt("NW-AT01", quotes=["Connectivity: LTE-M / NB-IoT with 2G fallback；Positioning: GNSS + Wi-Fi + cell-tower (LBS)"])]}
    specs, is_fallback, client = _draft(good)
    assert [s.model for s in specs] == ["NW-AT01"] and is_fallback is False and len(client.calls) == 1


PREVIOUS = [
    OptionSpec("A", "NW-PT30", {"base_route": "white_label"}, "要自己联网上报位置，PT30 走 LTE-M、IP67 防水"),
    OptionSpec("B", "NW-PT30C", {"base_route": "minor_change"}, "PT30C 用 u-blox 定位模块"),
]


def test_revision_message():
    revision = {"text": "数量改成 800 台，认证费怎么这么贵", "questions": ["认证费怎么这么贵"], "previous": PREVIOUS,
                "req_changes": ["Quantity: 500 → 800"]}
    _, _, client = _draft(GOOD, revision=revision)
    prompt = client.calls[0]["messages"]
    assert len(prompt) == 3 and prompt[2]["role"] == "user"
    text = prompt[2]["content"]
    assert "- A: NW-PT30, assumptions: base_route=white_label (White label (stock model with the customer's logo, colour and packaging only)), why: 要自己联网上报位置" in text
    assert "- B: NW-PT30C, assumptions: base_route=minor_change (" in text
    assert "The customer's requirements changed in these items:\n- Quantity: 500 → 800" in text
    assert "What the customer said after seeing the quote (verbatim): 数量改成 800 台，认证费怎么这么贵" in text
    assert "Of this, '认证费怎么这么贵' is a question and has already been answered" in text
    assert "copy the model and assumptions from the previous version" in text and "options the customer asked to add: append them at the end" in text


def test_revision_switched_archetype():
    revision = {"text": "其实要空气检测仪", "questions": [], "previous": [], "req_changes": []}
    _, _, client = _draft(GOOD, revision=revision)
    text = client.calls[0]["messages"][2]["content"]
    assert "They were for a different archetype" in text and "copy the model" not in text and "already been answered" not in text
    assert "requirements changed in" not in text


def test_revision_keeps_previous_models_when_naming_new():
    messages = [*MESSAGES, "AI: 报价：...", "Sales: PT20 也报一个"]
    revision = {"text": "PT20 也报一个", "questions": [], "previous": PREVIOUS, "req_changes": []}
    kept = {"options": [
        *GOOD["options"],
        {"model": "NW-PT20", "base_route": "white_label", "spec_quotes": _quotes("NW-PT20"), "spec_checks": NO_CHECK, "why": "PT20 是另一款走 LTE-M 的"},
    ]}
    specs, is_fallback, client = _draft(kept, messages=messages, revision=revision)
    assert not is_fallback and [s.model for s in specs] == ["NW-PT30", "NW-PT30C", "NW-PT20"]
    item = client.calls[0]["response_format"]["json_schema"]["schema"]["properties"]["options"]["items"]
    assert item["properties"]["model"]["enum"] == ["NW-PT20", "NW-PT30", "NW-PT30C"]
    _, _, client = _draft(GOOD, messages=messages)
    item = client.calls[0]["response_format"]["json_schema"]["schema"]["properties"]["options"]["items"]
    assert item["properties"]["model"]["enum"] == ["NW-PT20"]


@pytest.mark.parametrize(
    "old, new, expect",
    [
        ({"quantity": _a(500)}, {"quantity": _a(800)}, ["Quantity: 500 → 800"]),
        ({"target_markets": _a(["us"])}, {"target_markets": _a(["us", "eu"])},
         ["Countries or regions where it will be sold: United States → United States, European Union"]),
        ({}, {"connectivity": _a("lte_m")}, ["How it reports its position: not stated → Cellular LTE-M / NB-IoT, reports on its own"]),
        ({"base_route": _a("white_label")}, {"base_route": {"status": "unknown"}}, ["Starting point: White label (stock model with the customer's logo, colour and packaging only) → customer does not know"]),
        ({"quantity": _a(500)}, {"quantity": _a(500)}, []),
    ],
)
def test_req_revision_changes(old, new, expect):
    assert options.req_revision_changes(knowledge.archetypes()["gps_tracker"], old, new) == expect


def test_spec_checks_follow_answers():
    _, _, client = _draft(GOOD)
    checks = client.calls[0]["response_format"]["json_schema"]["schema"]["properties"]["options"]["items"]["properties"]["spec_checks"]
    assert checks["required"] == ["connectivity"] and checks["additionalProperties"] is False
    assert "Specs to check for every model (keys of spec_checks):\n- connectivity (How it reports its position): Cellular LTE-M / NB-IoT, reports on its own" in client.calls[0]["messages"][1]["content"]
    answers = {**TRACKER_ANSWERS, "positioning": UNKNOWN}
    assert options._spec_check_keys(knowledge.archetypes()["gps_tracker"], answers) == ["connectivity"]
    answers = {**TRACKER_ANSWERS, "positioning": _a("specific_part"), "positioning_spec": _a("2× u-blox MAX-M10S")}
    assert options._spec_check_keys(knowledge.archetypes()["gps_tracker"], answers) == ["connectivity", "positioning_spec"]
    answers = {**TRACKER_ANSWERS, "positioning": _a("gnss_wifi_lbs")}
    assert options._spec_check_keys(knowledge.archetypes()["gps_tracker"], answers) == ["connectivity", "positioning"]
    answers = {"quantity": _a(500)}
    _, _, client = _draft({"options": [_opt(checks=None)]}, answers=answers)
    item = client.calls[0]["response_format"]["json_schema"]["schema"]["properties"]["options"]["items"]
    assert "spec_checks" not in item["properties"] and "Specs to check for every model" not in client.calls[0]["messages"][1]["content"]


@pytest.mark.parametrize(
    "checks, problem",
    [
        ({}, "spec_checks of option 1 must have exactly these keys ['connectivity', 'positioning'], got ['connectivity']"),
        ({"positioning": "GNSS + Wi-Fi + cell-tower"}, "the spec quote for positioning of option 1 is not in the spec text of NW-TAG02"),
        ({"positioning": "x" * 101}, "the spec quote for positioning of option 1 is too long"),
    ],
)
def test_spec_checks_bad(checks, problem):
    answers = {**TRACKER_ANSWERS, "connectivity": _a("bluetooth_only"), "positioning": _a("gnss_wifi_lbs")}
    base = {"connectivity": "Connectivity: Bluetooth 5.2 LE, found through the phone app"}
    opt = {**_opt("NW-TAG02", why="TAG02 蓝牙版，规格里没写定位方式，需要确认"), "spec_checks": {**base, **checks}}
    good = {"options": [{**opt, "spec_checks": {**base, "positioning": ""}}]}
    specs, is_fallback, client = _draft({"options": [opt]}, good, answers=answers)
    assert not is_fallback and len(client.calls) == 2 and [s.model for s in specs] == ["NW-TAG02"]
    assert problem in client.calls[1]["messages"][-1]["content"]


def test_spec_checks_quote_ok():
    answers = {**TRACKER_ANSWERS, "connectivity": _a("lte_m"), "positioning": _a("gnss_wifi_lbs")}
    checks = {"connectivity": "Connectivity: LTE-M / NB-IoT + Bluetooth 5.0",
              "positioning": "Positioning: GNSS only by default; Wi-Fi and cell-tower assist optional."}
    good = {"options": [{**_opt("NW-PT20B", why="PT20B 默认只有卫星定位，Wi-Fi 和基站辅助是可选的"), "spec_checks": checks}]}
    specs, is_fallback, client = _draft(good, answers=answers)
    assert not is_fallback and len(client.calls) == 1


def test_why_wrong_language_rewritten():
    english = {"options": [{**GOOD["options"][0], "why": "PT30 uses LTE-M and is IP67."}]}
    specs, is_fallback, client = _draft(english, GOOD, language="zh")
    assert not is_fallback and len(client.calls) == 2 and specs[0].why.startswith("要自己联网")
    assert "the required language is zh, but the text has no Chinese characters" in client.calls[1]["messages"][-1]["content"]
    english_ok = {"options": [{**GOOD["options"][0], "why": "PT30 uses LTE-M and is IP67."}]}
    specs, _, client = _draft(GOOD, english_ok, language="en")
    assert len(client.calls) == 2 and specs[0].why.startswith("PT30 uses")
    assert "the required language is en; the text must not contain Chinese" in client.calls[1]["messages"][-1]["content"]


def _enum(client, call=0):
    item = client.calls[call]["response_format"]["json_schema"]["schema"]["properties"]["options"]["items"]
    return item["properties"]["model"]["enum"]


def test_excluded_model_removed(stances):
    stances.table = {"NW-PT30": "exclude"}
    messages = [*MESSAGES, "Sales: PT30 就别推了"]
    good = {"options": [_opt("NW-PT20"), _opt("NW-PT40A")]}
    specs, is_fallback, client = _draft(good, messages=messages)
    assert _enum(client) == [m for m in TRACKER_MODELS if m != "NW-PT30"]
    text = client.calls[0]["messages"][1]["content"]
    assert "(the conversation rules out NW-PT30; removed from the base models to choose from)" in text and "the customer named" not in text
    assert [s.model for s in specs] == ["NW-PT20", "NW-PT40A"] and is_fallback is False
    assert stances.calls == [(messages, ["NW-PT30"])]


def test_mentioned_model_not_restricted(stances):
    stances.table = {"NW-PT30": "mention"}
    messages = [*MESSAGES, "Sales: PT30 支持 LTE-M 吗"]
    _, _, client = _draft(GOOD, messages=messages)
    assert _enum(client) == TRACKER_MODELS
    text = client.calls[0]["messages"][1]["content"]
    assert "rules out" not in text and "the customer named" not in text


def test_changed_mind(stances):
    stances.table = {"NW-PT30": "exclude"}
    messages = ["Sales: 就用 pt30 做个定位器", "AI: 想先确认这几项：...", "Sales: 不要 pt30 了，换 pt20"]
    good = {"options": [_opt("NW-PT20")]}
    specs, _, client = _draft(good, messages=messages)
    assert stances.calls == [(messages, ["NW-PT20", "NW-PT30"])]
    assert _enum(client) == ["NW-PT20"]
    text = client.calls[0]["messages"][1]["content"]
    assert "(the conversation rules out NW-PT30; removed from the base models to choose from)" in text and "(the customer named NW-PT20; only it may be used)" in text
    assert [s.model for s in specs] == ["NW-PT20"]


def test_all_excluded_ignored(stances, capsys):
    stances.table = {m: "exclude" for m in MONITOR_MODELS}
    messages = ["Sales: 想做个空气检测仪，AQ10、SN01、SN03 都不要"]
    _, _, client = _draft({"options": [_monitor()]}, messages=messages, answers={}, key="air_quality_monitor")
    assert _enum(client) == MONITOR_MODELS
    assert "rules out" not in client.calls[0]["messages"][1]["content"]
    assert "[options] the excluded NW-AQ10, NW-SN01, NW-SN03 are all the base models available; drafting as if nothing was excluded" in capsys.readouterr().out


def test_excluded_not_in_fallback(stances, capsys):
    stances.table = {"NW-PT20": "exclude"}
    bad = {"options": []}
    specs, is_fallback, _ = _draft(bad, bad, messages=[*MESSAGES, "Sales: PT20 不考虑"])
    assert is_fallback is True and specs[0].model != "NW-PT20"


def test_revision_drops_excluded_previous(stances):
    stances.table = {"NW-PT30": "exclude"}
    messages = [*MESSAGES, "AI: 报价：...", "Sales: 不要 PT30 了，PT20 也报一个"]
    revision = {"text": "不要 PT30 了，PT20 也报一个", "questions": [], "previous": PREVIOUS, "req_changes": []}
    good = {"options": [_opt("NW-PT30C", "minor_change"), _opt("NW-PT20")]}
    specs, _, client = _draft(good, messages=messages, revision=revision)
    assert _enum(client) == ["NW-PT20", "NW-PT30C"]
    assert [s.model for s in specs] == ["NW-PT30C", "NW-PT20"]


def test_no_named_model_reads_nothing(stances):
    _, _, client = _draft(GOOD)
    assert stances.calls == [(MESSAGES, [])]
    assert _enum(client) == TRACKER_MODELS


@pytest.mark.parametrize(
    "messages, table, model",
    [
        (SPK, {"NW-CAM03_WIFI": "mention"}, "NW-CAM03_WIFI"),
        (["Sales: CAM03_WIFI 和 PLG02 比，就要 PLG02"], {"NW-CAM03_WIFI": "mention", "NW-PLG02": "want"}, "NW-PLG02"),
        (["Sales: CAM03_WIFI 不要，PLG02 能贴牌吗"], {"NW-CAM03_WIFI": "exclude", "NW-PLG02": "mention"}, "NW-PLG02"),
        (["Sales: CAM03_WIFI 不要了，想做个智能手表"], {"NW-CAM03_WIFI": "exclude"}, None),
    ],
)
def test_generic_option_follows_stances(stances, messages, table, model):
    stances.table = table
    archetype = knowledge.archetypes()["generic_hardware"]
    answers = {"quantity": _a(500), "base_route": _a("white_label")}
    client = FakeClient()
    specs, _ = options.draft_options(
        client, messages, messages[-1].removeprefix("Sales: "), archetype, answers, knowledge.catalog(), None, None, CONFIG,
    )
    assert client.calls == [] and specs[0].model == model
    assert stances.calls == [(messages, list(table))]


CHIP_LINE = "Main chipset (inferred from the model name, not on the price list, pending supplier confirmation): Qualcomm QCX216"
CHIP_SENTENCE = "主控平台：高通 QCX216（推断的，还没跟供应商确认），客户要的是 STM32U5，两边对不对得上需要确认。"
CHIP_ANSWERS = {**TRACKER_ANSWERS, "connectivity": _a("bluetooth_only"), "key_components": _a("STM32U5")}
BT = "Connectivity: LTE Cat-1 bis + Bluetooth 5.0"


def _module(chip, why="一款定位模组。主控芯片规格里没有写，需要确认。"):
    return _opt("CX216_MD", why=why, checks={"connectivity": BT, "key_components": chip})


OTHER = _opt("NW-TAG01", why="一款蓝牙防丢器。主控芯片规格里没有写，需要确认。", checks={"connectivity": "Connectivity: Bluetooth 5.2 LE, found through the phone app", "key_components": ""})
MISSED_WHY = "一款定位模组。主控芯片规格里没有写，需要确认。"


def test_supplement_copied_by_model():
    fixed = {"options": [OTHER, _module(CHIP_LINE, why="一款定位模组。")]}
    specs, is_fallback, client = _draft({"options": [OTHER, _module(CHIP_LINE)]}, fixed, answers=CHIP_ANSWERS)
    assert not is_fallback and len(client.calls) == 2
    assert "do not say the spec does not cover this item" in client.calls[1]["messages"][-1]["content"]
    a, b = specs
    assert a.spec_checks["key_components"] == "" and a.why == "一款蓝牙防丢器。主控芯片规格里没有写，需要确认。"
    assert b.spec_checks == {"connectivity": BT, "key_components": CHIP_LINE}
    assert b.why == "一款定位模组。" + CHIP_SENTENCE


def test_supplement_missed_then_recopied():
    fixed = {"options": [OTHER, _module(CHIP_LINE, why="一款定位模组。")]}
    specs, is_fallback, client = _draft({"options": [OTHER, _module("")]}, fixed, answers=CHIP_ANSWERS)
    assert not is_fallback and len(client.calls) == 2
    ask = client.calls[1]["messages"][-1]["content"]
    assert "Do not change the models or assumptions" in ask and "key_components of option 2 (CX216_MD)" in ask and f"'{CHIP_LINE}'" in ask
    assert specs[1].spec_checks["key_components"] == CHIP_LINE and specs[1].why == "一款定位模组。" + CHIP_SENTENCE


@pytest.mark.parametrize(
    "second",
    [
        Reply(error=RuntimeError("网络断了")),
        {"options": [OTHER, _opt("NW-TAG02", why="一款蓝牙防丢器。", checks={"connectivity": "Connectivity: Bluetooth 5.2 LE, found through the phone app", "key_components": ""})]},
        {"options": [OTHER, _module("", why="一款定位模组。")]},
        {"options": [OTHER, _module(CHIP_LINE, why="一款定位模组，每台只要 $59")]},
    ],
)
def test_supplement_recopy_not_usable_keeps_first(second):
    specs, is_fallback, client = _draft({"options": [OTHER, _module("")]}, second, answers=CHIP_ANSWERS)
    assert not is_fallback and len(client.calls) == 2 and [s.model for s in specs] == ["NW-TAG01", "CX216_MD"]
    assert specs[1].spec_checks["key_components"] == CHIP_LINE and specs[1].why == MISSED_WHY + CHIP_SENTENCE


def test_supplement_not_applied_without_the_answer():
    answers = {**TRACKER_ANSWERS, "connectivity": _a("bluetooth_only")}
    specs, _, _ = _draft({"options": [_opt("CX216_MD", why="一款定位模组", checks={"connectivity": BT})]}, answers=answers)
    assert specs[0].spec_checks == {"connectivity": BT} and specs[0].why == "一款定位模组"


def test_supplement_sentence_not_repeated():
    why = "一款定位模组。" + CHIP_SENTENCE
    specs, _, _ = _draft({"options": [_module(CHIP_LINE, why=why)]}, answers=CHIP_ANSWERS)
    assert specs[0].why == why and specs[0].spec_checks["key_components"] == CHIP_LINE


def test_supplement_confirmed_and_english(monkeypatch):
    item = {**knowledge.supplements_by_model()["CX216_MD"][0], "confirmed": True}
    monkeypatch.setattr(knowledge, "supplements_by_model", lambda: {"CX216_MD": [item]})
    archetype = knowledge.archetypes()["gps_tracker"]
    spec = OptionSpec("A", "CX216_MD", {}, "一款定位模组。", {"key_components": ""})
    (zh,) = options._apply_supplements([spec], archetype, CHIP_ANSWERS, "zh")
    assert zh.why == "一款定位模组。主控平台：高通 QCX216，客户要的是 STM32U5，两边对不对得上需要确认。"
    (en,) = options._apply_supplements([replace(spec, why="A tracker core module.")], archetype, CHIP_ANSWERS, "en")
    assert en.why == ("A tracker core module. Main chipset: Qualcomm QCX216. "
                      "The customer asked for STM32U5; whether the two match needs to be confirmed.")


NEW_DESIGN = {**TRACKER_ANSWERS, "connectivity": _a("bluetooth_only"), "base_route": _a("new_design")}


def test_route_models():
    archetype = knowledge.archetypes()["gps_tracker"]
    assert options._route_models(archetype, NEW_DESIGN, TRACKER_MODELS) == ["CX216_MD", "CX216_DEV", "NW-KW01", "NW-KW02", "NW-KW03"]
    for route in (_a("white_label"), _a("major_change"), UNKNOWN):
        assert options._route_models(archetype, {**NEW_DESIGN, "base_route": route}, TRACKER_MODELS) == TRACKER_MODELS
    assert options._route_models(archetype, {"quantity": _a(500)}, TRACKER_MODELS) == TRACKER_MODELS
    left = [m for m in TRACKER_MODELS if not m.startswith(("CX216", "NW-KW"))]
    assert options._route_models(archetype, NEW_DESIGN, left) == left
    assert options._route_models(knowledge.archetypes()["air_quality_monitor"], {"base_route": _a("new_design")}, MONITOR_MODELS) == MONITOR_MODELS


def test_new_design_only_offers_modules(stances):
    good = {"options": [_opt("CX216_MD", route=None, why="一款定位模组", checks={"connectivity": BT})]}
    good["options"][0].pop("base_route")
    specs, is_fallback, client = _draft(good, answers=NEW_DESIGN)
    assert not is_fallback and _enum(client) == ["CX216_MD", "CX216_DEV", "NW-KW01", "NW-KW02", "NW-KW03"]
    user = client.calls[0]["messages"][1]["content"]
    assert "## Tracker modules and development kits (the customer builds the enclosure and the finished device)" in user and "- NW-TAG01" not in user
    stances.table = {"NW-PT30": stance.WANT}
    messages = ["Sales: 全新开发，就照 pt30 的样子做"]
    named = {"options": [_opt("NW-PT30", route=None, why="一款定位设备", checks={"connectivity": ""})]}
    named["options"][0].pop("base_route")
    specs, is_fallback, client = _draft(named, messages=messages, answers=NEW_DESIGN)
    assert not is_fallback and _enum(client) == ["NW-PT30"]


def test_bundle_slots(stances):
    messages = ["Sales: 想做个定位器，pt20 和 pt40b 都看看", "AI: 想先确认这几项：...", "Sales: 先 500 台"]
    both = {"options": [_opt("NW-PT20"), _opt("NW-PT40B")]}
    specs, _, _ = _draft(both, messages=messages)
    assert [(s.slot, s.quantity) for s in specs] == [(None, None), (None, None)]
    assert stances.bundle_calls == [["NW-PT40B", "NW-PT20"]]
    stances.bundle = stance.Bundle([["NW-PT40B"], ["NW-PT20"]], [None, None])
    specs, _, _ = _draft(both, messages=messages)
    assert [(s.model, s.slot, s.quantity) for s in specs] == [("NW-PT20", 1, None), ("NW-PT40B", 0, None)]
    stances.bundle = stance.Bundle([["NW-PT40B"], ["NW-PT20"]], [100, 50])
    specs, _, _ = _draft(both, messages=messages)
    assert [(s.model, s.quantity) for s in specs] == [("NW-PT20", 50), ("NW-PT40B", 100)]
    stances.bundle = stance.Bundle([["NW-PT40B"], ["NW-PT20"]], [100, None])
    specs, _, _ = _draft(both, messages=messages)
    assert [(s.model, s.quantity) for s in specs] == [("NW-PT20", None), ("NW-PT40B", 100)]
    no_qty = {k: v for k, v in TRACKER_ANSWERS.items() if k != "quantity"}
    specs, _, _ = _draft(both, messages=messages, answers=no_qty)
    assert [s.quantity for s in specs] == [None, None]
    stances.bundle = stance.Bundle([["NW-PT40B"], ["NW-PT20"], ["NW-PT30"]], [None, None, None])
    specs, _, _ = _draft(both, messages=messages)
    assert [s.slot for s in specs] == [None, None]
