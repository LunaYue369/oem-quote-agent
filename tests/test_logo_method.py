import pytest

from intake.answers import validate_answers
from intake.changes import compute_changes
from intake.gaps import compute_gaps
from quote_graph import knowledge
from quote_graph.requirement_view import requirement_view

ARCHETYPES = ["gps_tracker", "air_quality_monitor", "generic_hardware"]


def _a(value):
    return {"status": "answered", "value": value}


@pytest.mark.parametrize("name", ARCHETYPES)
def test_record_only_and_does_not_touch_the_quote(name):
    archetype = knowledge.archetypes()[name]
    field = next(f for f in archetype["required_fields"] if f["key"] == "logo_method")
    keys = [f["key"] for f in archetype["required_fields"]]
    assert keys.index("logo_method") + 1 == keys.index("packaging")
    assert field["record_only"] is True and field["criticality"] == "optional" and field["affects"] == []
    white = {"base_route": _a("white_label")}
    assert "logo_method" not in [g.key for g in compute_gaps(archetype, white).gaps]
    assert validate_answers(archetype, {"logo_method": _a("laser-engraved")}) == []
    assert "logo_method" in compute_gaps(archetype, {"base_route": _a("as_is")}).not_applicable
    changes = compute_changes(archetype, white, archetype, {**white, "logo_method": _a("laser-engraved")})
    assert changes.changed == ["logo_method"] and changes.affects == [] and changes.needs_regenerate is False


def test_shown_on_the_card_only_when_said():
    def card(answers):
        state = {"archetype_key": "gps_tracker", "answers": answers, "ai_message": None}
        return {f["key"]: (f["name"], f["value_name"]) for f in requirement_view(state, "zh")["fields"]}

    white = {"base_route": _a("white_label")}
    assert "logo_method" not in card(white)
    assert card({**white, "logo_method": _a("laser-engraved")})["logo_method"] == ("logo 做法", "laser-engraved")
