"""Turn graph state into the requirement card: product type and the status of every required field."""

from i18n import lookup
from intake.answers import ANSWERED, UNKNOWN, answer_state
from intake.defaults import fill_defaults
from intake.gaps import applies
from quote_graph import knowledge, names
from quote_graph.state import QuoteState


def requirement_view(state: QuoteState, language: str | None) -> dict:
    """Build the requirement card data."""
    if state["archetype_key"] is None:
        return {"product": None, "fields": []}
    archetype = knowledge.archetypes()[state["archetype_key"]]
    answers = state["answers"]

    ai_message = state["ai_message"]
    asking = ai_message["keys"] if ai_message and ai_message["kind"] == "gap_ask" else []

    req = fill_defaults(archetype, answers)

    fields = []
    for f in archetype["required_fields"]:
        key = f["key"]
        if not applies(f, answers):
            continue
        if f.get("record_only") and answer_state(answers, key) != ANSWERED:
            continue
        if answer_state(answers, key) == ANSWERED and "from_model" in answers[key]:
            status, value_name = "answered", answers[key]["from_model"]["quote"]
        elif answer_state(answers, key) == ANSWERED:
            status, value_name = "answered", names.value_name(f, answers[key]["value"], language)
        elif key in asking:
            status, value_name = "asking", None
        elif key in req.defaulted:
            status, value_name = "defaulted", names.value_name(f, req.values[key], language)
        elif key in req.ranges:
            low, high = req.ranges[key]
            status, value_name = "defaulted", names.value_name(f, {"min": low, "max": high}, language)
        elif key in req.splits:
            status, value_name = "defaulted", names.split_name(f, req.splits[key], language)
        else:
            status, value_name = "open", None
        fields.append(
            {
                "key": key,
                "name": names.field_name(f, language),
                "criticality": f["criticality"],
                "status": status,
                "value_name": value_name,
                "unconfirmed": answer_state(answers, key) == UNKNOWN,
                "from_model": answers.get(key, {}).get("from_model"),
            }
        )

    return {"product": {"key": archetype["key"], "name": lookup.pick(archetype["display"], language)}, "fields": fields}
