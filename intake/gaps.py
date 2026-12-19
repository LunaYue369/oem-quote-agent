"""Work out which required fields are still missing, whether a quote can be issued anyway,
and which fields to ask about next.
"""

from dataclasses import dataclass

from intake.answers import ANSWERED, NOT_ASKED, NOT_IN_MODEL, answer_state

MAX_GAPS_PER_ASK = 3

MAX_ASKS_PER_FIELD = 2

MAX_ASKS_WITH_STATED_DEFAULT = 1

ASK_ORDER = ("blocking", "important")


@dataclass
class Gap:
    """One required field the customer has not answered."""
    key: str
    label: str
    criticality: str
    state: str
    affects: list[str]


@dataclass
class Gaps:
    """All missing fields plus whether a quote is possible and what to ask next."""
    gaps: list[Gap]
    can_quote: bool
    next_questions: list[str]
    not_applicable: list[str]


def stated_default(field: dict):
    """The value or range assumed when this field stays unanswered, if one can be stated."""
    default = field.get("default", {})
    if default.get("kind") == "value":
        return default["value"]
    if default.get("kind") == "range":
        return {"min": default["min"], "max": default["max"]}
    return None


def max_asks(field: dict) -> int:
    """How many times this field may be asked before it is recorded as unknown."""
    return MAX_ASKS_WITH_STATED_DEFAULT if stated_default(field) is not None else MAX_ASKS_PER_FIELD


def _applies_ask_when(field: dict, answers: dict) -> bool:
    """Whether the field's ask_when condition holds for these answers."""
    for cond_key, allowed in field.get("ask_when", {}).items():
        if answer_state(answers, cond_key) != ANSWERED:
            return False

        if answers[cond_key]["value"] not in allowed:
            return False

    return True


def _skipped(field: dict, answers: dict) -> bool:
    """Whether the field's skip_when condition makes it irrelevant."""
    if answer_state(answers, field["key"]) == NOT_IN_MODEL:
        return True
    for cond_key, skip in field.get("skip_when", {}).items():
        if answer_state(answers, cond_key) == ANSWERED and answers[cond_key]["value"] in skip:
            return True
    return False


def _waits_for_skip(field: dict, answers: dict) -> bool:
    """True while the field that skip_when depends on has not been asked yet."""
    return any(answer_state(answers, cond_key) == NOT_ASKED for cond_key in field.get("skip_when", {}))


def applies(field: dict, answers: dict) -> bool:
    """Whether a field counts at all for this inquiry (ask_when holds, skip_when does not)."""
    return _applies_ask_when(field, answers) and not _skipped(field, answers)


def compute_gaps(archetype: dict, answers: dict) -> Gaps:
    """Compute the missing required fields for this inquiry."""
    gaps, not_applicable, waiting = [], [], []

    for f in archetype["required_fields"]:
        if not _applies_ask_when(f, answers):
            not_applicable.append(f["key"])
            continue

        if _skipped(f, answers):
            not_applicable.append(f["key"])
            continue

        if _waits_for_skip(f, answers):
            waiting.append(f["key"])

        if f.get("record_only") and answer_state(answers, f["key"]) != ANSWERED:
            continue

        state = answer_state(answers, f["key"])
        if state != ANSWERED:
            gaps.append(Gap(f["key"], f["label"], f["criticality"], state, list(f["affects"])))


    must_ask = {
        f["key"]
        for f in archetype["required_fields"]
        if f.get("ask_before_quote") and all(answer_state(answers, k) == ANSWERED for k in f.get("skip_when", {}))
    }
    can_quote = not any((g.criticality == "blocking" or g.key in must_ask) and g.state == NOT_ASKED for g in gaps)

    askable = [
        g
        for level in ASK_ORDER
        for g in gaps
        if g.criticality == level and g.state == NOT_ASKED and g.key not in waiting
    ]
    askable.sort(key=lambda g: (g.criticality != "blocking", g.key not in must_ask))
    next_questions = [g.key for g in askable][:MAX_GAPS_PER_ASK]

    return Gaps(gaps, can_quote, next_questions, not_applicable)
