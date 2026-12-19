import pytest

from intake.answers import validate_answers
from intake.gaps import compute_gaps
from quote_graph import analyze, knowledge, llm, names, nodes, phrase
from quote_graph.requirement_view import requirement_view
from quote_graph.state import initial_state

ARCHETYPES = ["gps_tracker", "air_quality_monitor", "generic_hardware"]


def _a(value):
    return {"status": "answered", "value": value}


@pytest.mark.parametrize("name", ARCHETYPES)
def test_zero_is_allowed_only_here(name):
    archetype = knowledge.archetypes()[name]
    assert validate_answers(archetype, {"sample_quantity": _a(0)}) == []
    assert validate_answers(archetype, {"sample_quantity": _a(5)}) == []
    assert "must be a positive integer" in validate_answers(archetype, {"sample_quantity": _a(-1)})[0]
    assert "must be a positive integer" in validate_answers(archetype, {"sample_quantity": _a(False)})[0]
    assert "must be a positive integer" in validate_answers(archetype, {"timeline": _a(0)})[0]


@pytest.mark.parametrize("name", ARCHETYPES)
def test_never_a_gap(name):
    archetype = knowledge.archetypes()[name]
    for answers in ({}, {"base_route": _a("white_label")}, {"base_route": _a("white_label"), "stage": _a("mass_production")}):
        gaps = compute_gaps(archetype, answers)
        assert "sample_quantity" not in [g.key for g in gaps.gaps]
        assert "sample_quantity" not in gaps.next_questions
    for answers in ({"base_route": _a("white_label"), "stage": _a("samples")}, {"base_route": _a("as_is")}):
        assert "sample_quantity" in compute_gaps(archetype, answers).not_applicable
    assert "sample_quantity" not in compute_gaps(archetype, {"base_route": _a("white_label"), "stage": _a("prototype")}).not_applicable


def test_shown_as_no_samples():
    def card(answers):
        state = {"archetype_key": "gps_tracker", "answers": answers, "ai_message": None}
        return {f["key"]: f["value_name"] for f in requirement_view(state, "zh")["fields"]}

    base = {"base_route": _a("white_label"), "stage": _a("mass_production")}
    assert "sample_quantity" not in card(base)
    assert card({**base, "sample_quantity": _a(0)})["sample_quantity"] == "不做样品"
    assert card({**base, "sample_quantity": _a(5)})["sample_quantity"] == "5 台"
    assert "sample_quantity" not in card({**base, "stage": _a("samples"), "sample_quantity": _a(5)})
    field = next(f for f in knowledge.archetypes()["gps_tracker"]["required_fields"] if f["key"] == "sample_quantity")
    assert names.value_name(field, 0, "en") == "No samples"
    assert phrase.answer_text(field, _a(0)) == "0 (customer explicitly wants no samples)"
    assert phrase.answer_text(field, _a(5)) == "5"


@pytest.mark.parametrize(
    "read, expect",
    [
        ({"stage": _a("samples"), "sample_quantity": _a(20)}, {"stage": _a("samples"), "quantity": _a(20)}),
        ({"stage": _a("samples"), "quantity": _a(50), "sample_quantity": _a(5)},
         {"stage": _a("samples"), "quantity": _a(50), "sample_quantity": _a(5)}),
        ({"stage": _a("mass_production"), "sample_quantity": _a(5)}, {"stage": _a("mass_production"), "sample_quantity": _a(5)}),
        ({"stage": _a("samples"), "sample_quantity": _a(0)}, {"stage": _a("samples"), "sample_quantity": _a(0)}),
    ],
)
def test_sample_count_moves_to_quantity_when_the_stage_is_samples(monkeypatch, read, expect):
    monkeypatch.setattr(llm, "build_llm_client", lambda: None)
    monkeypatch.setattr(analyze, "read_answers", lambda *args: read)
    state = initial_state({"customer": "先做 20 台小样试试", "user": ""})
    state.update(archetype_key="gps_tracker")
    assert nodes.extract_answers(state)["answers"] == expect
