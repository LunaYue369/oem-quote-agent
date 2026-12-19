import pytest

from intake.answers import validate_answers
from intake.changes import compute_changes
from intake.gaps import compute_gaps
from quote_graph import knowledge, llm, model_spec, nodes, phrase, stance
from quote_graph.requirement_view import requirement_view
from tests.fake_llm import FakeClient, Reply

CONFIG = llm.load_config("model_spec")
TRACKER = knowledge.archetypes()["gps_tracker"]
AT01 = next(p for p in knowledge.catalog()["products"] if p["model"] == "NW-AT01")
READABLE = ["form_factor", "connectivity", "water_resistance", "positioning", "runtime", "enclosure"]
UNREAD = ["positioning_spec", "key_components"]

GOOD = {
    "form_factor": {"status": "written", "value": None, "evidence": "Form: magnetic box"},
    "connectivity": {
        "status": "written", "value": "lte_m",
        "evidence": "Connectivity: LTE-M / NB-IoT with 2G fallback；SIM: nano-SIM",
    },
    "water_resistance": {"status": "written", "value": "ip68", "evidence": "Water resistance: IP68"},
    "positioning": {
        "status": "written", "value": "gnss_wifi_lbs",
        "evidence": "Positioning: GNSS + Wi-Fi\n+ cell-tower (LBS)",
    },
    "runtime": {"status": "written", "value": None, "evidence": "Battery life: about 90 days at one fix per day"},
    "enclosure": {"status": "not_written", "value": None, "evidence": ""},
}


def _a(value):
    return {"status": "answered", "value": value}


def _from(value, quote):
    return {"status": "answered", "value": value, "from_model": {"model": "NW-AT01", "quote": quote}}


NOT_IN = {"status": "not_in_model", "model": "NW-AT01"}
READ = {
    "form_factor": _from("Form: magnetic box", "Form: magnetic box"),
    "connectivity": _from("lte_m", "Connectivity: LTE-M / NB-IoT with 2G fallback；SIM: nano-SIM"),
    "water_resistance": _from("ip68", "Water resistance: IP68"),
    "positioning": _from("gnss_wifi_lbs", "Positioning: GNSS + Wi-Fi + cell-tower (LBS)"),
    "positioning_spec": NOT_IN,
    "runtime": _from("Battery life: about 90 days at one fix per day", "Battery life: about 90 days at one fix per day"),
    "key_components": NOT_IN,
    "enclosure": NOT_IN,
}


def test_spec_keys():
    assert model_spec.spec_keys(TRACKER) == (READABLE, UNREAD)
    assert model_spec.spec_keys(knowledge.archetypes()["generic_hardware"]) == ([], [])


def test_prompt_and_schema():
    client = FakeClient(GOOD)
    model_spec.read_model_spec(client, TRACKER, AT01, CONFIG)
    system, user = client.calls[0]["messages"]
    assert system["content"] == model_spec.SYSTEM_PROMPT
    assert "Base model: NW-AT01 (Magnetic Asset Tracker)" in user["content"]
    assert "Water resistance: IP68" in user["content"] and "- water_resistance (How waterproof it has to be, single choice)" in user["content"]
    assert "key_components" not in user["content"]
    schema = client.calls[0]["response_format"]["json_schema"]
    assert schema["name"] == "read_model_spec" and schema["schema"]["required"] == READABLE
    water = schema["schema"]["properties"]["water_resistance"]["properties"]
    assert water["status"]["enum"] == ["written", "not_written"]
    assert water["value"]["enum"] == ["splash", "ip67", "ip68", None]


def test_reads_spec():
    client = FakeClient(GOOD)
    read = model_spec.read_model_spec(client, TRACKER, AT01, CONFIG)
    assert read == READ and list(read) == list(READ)
    assert validate_answers(TRACKER, read) == []
    assert len(client.calls) == 1


@pytest.mark.parametrize(
    "bad, problem",
    [
        ({"runtime": {"status": "written", "value": None, "evidence": "Battery life: about 95 days at one fix per day"}},
         "evidence for runtime 'Battery life: about 95 days at one fix per day' is not in the spec text of NW-AT01; copy it verbatim"),
        ({"runtime": {"status": "written", "value": None, "evidence": ""}}, "runtime is marked written, so evidence must not be empty"),
        ({"water_resistance": {"status": "written", "value": None, "evidence": "Water resistance: IP68"}},
         "water_resistance is marked written, so value must be one of the options; if none matches, mark it not_written"),
    ],
)
def test_retry_with_problems(bad, problem):
    client = FakeClient({**GOOD, **bad}, GOOD)
    assert model_spec.read_model_spec(client, TRACKER, AT01, CONFIG) == READ
    assert len(client.calls) == 2
    assert problem in client.calls[1]["messages"][-1]["content"]


def test_gives_up_quietly(capsys):
    bad = {**GOOD, "runtime": {"status": "written", "value": None, "evidence": "about 95 days"}}
    assert model_spec.read_model_spec(FakeClient(bad, bad), TRACKER, AT01, CONFIG) is None
    assert model_spec.read_model_spec(FakeClient(Reply({}, error=RuntimeError("断网"))), TRACKER, AT01, CONFIG) is None
    assert "[model_spec] could not read the spec of NW-AT01" in capsys.readouterr().out


def test_fallback_archetype_reads_nothing():
    client = FakeClient()
    assert model_spec.read_model_spec(client, knowledge.archetypes()["generic_hardware"], AT01, CONFIG) == {}
    assert client.calls == []


def test_answer_formats():
    assert validate_answers(TRACKER, {"water_resistance": _from("ip68", "Water resistance: IP68"), "enclosure": NOT_IN}) == []
    problems = validate_answers(TRACKER, {
        "water_resistance": {"status": "answered", "value": "ip68", "from_model": "NW-AT01"},
        "runtime": {"status": "unknown", "from_model": {"model": "NW-AT01", "quote": "x"}},
        "enclosure": {"status": "not_in_model"},
        "key_components": {"status": "not_in_model", "model": "NW-AT01", "value": "x"},
    })
    assert len(problems) == 4
    assert "from_model of water_resistance must be {model, quote}" in problems[0]
    assert "enclosure is not_in_model and must be {status, model}" in problems[2]


def test_answer_text_uses_the_spec_quote():
    fields = {f["key"]: f for f in TRACKER["required_fields"]}
    assert phrase.answer_text(fields["water_resistance"], READ["water_resistance"]) == "Water resistance: IP68 (not stated by the customer; this is the spec text of the named model NW-AT01)"
    assert phrase.answer_text(fields["enclosure"], NOT_IN) == "not part of the spec of the named model NW-AT01; not applicable"
    assert phrase.answer_text(fields["water_resistance"], _a("ip68")) == "IP68, stays under water"


def test_gaps_skip_what_the_model_lacks():
    answers = {"base_route": _a("white_label"), "quantity": _a(200), **READ}
    gaps = compute_gaps(TRACKER, answers)
    keys = [g.key for g in gaps.gaps]
    assert not set(keys) & {*READABLE, *UNREAD}
    assert {"positioning_spec", "key_components", "enclosure"} <= set(gaps.not_applicable)
    assert {"stage", "firmware_owner", "software_owner", "target_markets", "timeline"} <= set(keys)
    plain = [g.key for g in compute_gaps(TRACKER, {"base_route": _a("white_label"), "quantity": _a(200)}).gaps]
    assert {*READABLE, "key_components"} <= set(plain)


def test_changes_compare_values_only():
    old = {"base_route": _a("white_label"), **READ}
    assert compute_changes(TRACKER, old, TRACKER, old).changed == []
    assert compute_changes(TRACKER, old, TRACKER, {**old, "water_resistance": _a("ip68")}).changed == []
    assert compute_changes(TRACKER, old, TRACKER, {**old, "water_resistance": _a("ip67")}).changed == ["water_resistance"]
    assert compute_changes(TRACKER, old, TRACKER, {**old, "enclosure": _a("黑色塑料")}).changed == ["enclosure"]


def test_requirement_view_marks_source():
    state = {"archetype_key": "gps_tracker", "answers": {"base_route": _a("white_label"), **READ}, "ai_message": None}
    fields = {f["key"]: f for f in requirement_view(state, "zh")["fields"]}
    assert fields["water_resistance"]["status"] == "answered" and fields["water_resistance"]["value_name"] == "Water resistance: IP68"
    assert fields["water_resistance"]["from_model"] == {"model": "NW-AT01", "quote": "Water resistance: IP68"}
    assert fields["base_route"]["from_model"] is None
    assert not set(fields) & {"positioning_spec", "key_components", "enclosure"}


def _state(*messages):
    return {"messages": list(messages), "turn_text": messages[-1]}


@pytest.fixture
def stances(monkeypatch):
    calls, table = [], {}

    def read(client, messages, models, config):
        calls.append(models)
        return {m: table.get(m, stance.WANT) for m in models}

    monkeypatch.setattr(stance, "read_stances", read)
    return calls, table


def test_spec_model_needs_route_and_one_wanted_model(stances):
    calls, table = stances
    white = {"base_route": _a("white_label")}
    said = _state("Customer: 就要 AT01 贴牌，200 台")
    assert nodes._spec_model(None, said, TRACKER, white, None) == "NW-AT01"
    assert nodes._spec_model(None, said, TRACKER, {"base_route": _a("minor_change")}, None) == "NW-AT01"
    assert calls == [["NW-AT01"], ["NW-AT01"]]
    for answers in ({}, {"base_route": {"status": "unknown"}}, {"base_route": _a("as_is")}, {"base_route": _a("major_change")},
                    {"base_route": _a("new_design")}):
        assert nodes._spec_model(None, said, TRACKER, answers, None) is None
    assert nodes._spec_model(None, _state("Customer: 贴牌，像 NW-AQ10 那样"), TRACKER, white, None) is None
    assert nodes._spec_model(None, said, knowledge.archetypes()["generic_hardware"], white, None) is None
    assert len(calls) == 2
    assert nodes._spec_model(None, _state("Customer: AT01 和 AT03 都报一下，贴牌"), TRACKER, white, None) is None
    table["NW-AT01"] = stance.MENTION
    assert nodes._spec_model(None, _state("Customer: 贴牌，AT01 有 eSIM 吗"), TRACKER, white, None) is None


def test_spec_model_keeps_previous_until_a_model_is_named_again(stances):
    calls, table = stances
    white = {"base_route": _a("white_label")}
    quiet = _state("Customer: 就要 AT01 贴牌，200 台", "AI: 想先确认……", "Customer: 数量改成 500")
    assert nodes._spec_model(None, quiet, TRACKER, white, "NW-AT01") == "NW-AT01" and calls == []
    table["NW-AT01"] = stance.EXCLUDE
    changed = _state("Customer: 就要 AT01 贴牌，200 台", "AI: 想先确认……", "Customer: 不要 AT01 了，换 AT03")
    assert nodes._spec_model(None, changed, TRACKER, white, "NW-AT01") == "NW-AT03"
    assert calls == [["NW-AT01", "NW-AT03"]]


def test_fill_keeps_what_the_customer_said(monkeypatch):
    reads = []

    def read(client, archetype, product, config):
        reads.append(product["model"])
        return READ

    monkeypatch.setattr(model_spec, "read_model_spec", read)
    base = {"base_route": _a("white_label"), "quantity": _a(200)}
    assert nodes._fill_from_model(None, TRACKER, base, "NW-AT01", {}) == {**base, **READ}
    own = {**base, "water_resistance": _a("ip67"), "key_components": _a("要用 STM32L4"), "runtime": {"status": "unknown"}}
    filled = nodes._fill_from_model(None, TRACKER, own, "NW-AT01", {})
    assert filled["water_resistance"] == _a("ip67") and filled["key_components"] == _a("要用 STM32L4")
    assert filled["runtime"] == READ["runtime"] and filled["enclosure"] == NOT_IN
    assert reads == ["NW-AT01", "NW-AT01"]
    assert nodes._fill_from_model(None, TRACKER, base, "NW-AT01", READ) == {**base, **READ}
    assert len(reads) == 2
    monkeypatch.setattr(model_spec, "read_model_spec", lambda *args: None)
    assert nodes._fill_from_model(None, TRACKER, base, "NW-AT01", {}) == base
