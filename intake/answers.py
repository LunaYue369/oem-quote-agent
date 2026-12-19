"""Shape of the customer's requirements.

`answers` maps each required field of the product archetype to the customer's answer, which is
in one of three states: answered, unknown (asked, customer does not know) or not asked yet.
"""

from typing import Literal

from typing_extensions import NotRequired, TypedDict

ANSWERED = "answered"
UNKNOWN = "unknown"
NOT_ASKED = "not_asked"
NOT_IN_MODEL = "not_in_model"
SAID_BY_CUSTOMER = "customer"


class QuantityRange(TypedDict):
    """A quantity given as a range, e.g. {"min": 500, "max": 1000}."""
    min: int
    max: int


class Answer(TypedDict):
    """The customer's answer to one required field."""
    status: Literal["answered", "unknown", "not_in_model"]
    value: NotRequired[str | list[str] | int | QuantityRange]
    said_by: NotRequired[Literal["customer"]]
    from_model: NotRequired[dict[str, str]]
    model: NotRequired[str]

VALUE_TYPES = {"single_choice", "multi_choice", "integer", "integer_or_range", "weeks", "text"}


def answer_state(answers: dict, key: str) -> str:
    """Which of the three states a required field is in."""
    if key not in answers:
        return NOT_ASKED

    return answers[key]["status"]


def customer_said_unknown(answers: dict, key: str) -> bool:
    """True when the customer explicitly said they do not know this item, so it is not asked again."""
    answer = answers.get(key, {})
    return answer.get("status") == UNKNOWN and answer.get("said_by") == SAID_BY_CUSTOMER


def _positive_int(value: object) -> bool:
    """True for a positive integer (booleans excluded)."""
    return not isinstance(value, bool) and isinstance(value, int) and value > 0


def _check_value(field: dict, value: object) -> str | None:
    """Check one answer value against the field's value_type."""
    key = field["key"]
    vt = field["value_type"]
    options = [o["value"] for o in field.get("options", [])]


    if vt == "single_choice":
        if not isinstance(value, str) or value not in options:
            return f"{key} must be one of these options: {options}, got {value!r}"

    elif vt == "multi_choice":
        if not isinstance(value, list) or not value:
            return f"{key} must be a non-empty list, got {value!r}"

        bad = [v for v in value if v not in options]
        if bad:
            return f"{key} has values outside the options: {bad}; the options are {options}"

        if len(value) != len(set(value)):
            return f"{key} has duplicate options: {value}"

    elif vt in ("integer", "weeks"):
        if value == 0 and not isinstance(value, bool) and isinstance(value, int) and field.get("allow_zero"):
            return None
        if not _positive_int(value):
            return f"{key} must be a positive integer, got {value!r}"

    elif vt == "integer_or_range":
        is_range = (
            isinstance(value, dict)
            and set(value) == {"min", "max"}
            and _positive_int(value["min"])
            and _positive_int(value["max"])
            and value["min"] < value["max"]
        )
        is_tiers = (
            isinstance(value, list)
            and len(value) >= 2
            and all(_positive_int(v) for v in value)
            and all(a < b for a, b in zip(value, value[1:]))
        )
        if not _positive_int(value) and not is_range and not is_tiers:
            return f'{key} must be a positive integer, a range {{"min": low, "max": high}}, or ascending tiers [low, ..., high], got {value!r}'

    elif vt == "text":
        if not isinstance(value, str) or not value.strip():
            return f"{key} must be non-empty text, got {value!r}"

    return None


def validate_answers(archetype: dict, answers: dict) -> list[str]:
    """Validate a whole answers dict against the archetype."""
    fields = {f["key"]: f for f in archetype["required_fields"]}
    problems = []

    for key, ans in answers.items():
        if key not in fields:
            problems.append(f"{key} is not a required field of {archetype['key']}")
            continue

        if not isinstance(ans, dict) or ans.get("status") not in (ANSWERED, UNKNOWN, NOT_IN_MODEL):
            problems.append(f"status of {key} must be answered or unknown, got {ans!r}")
            continue

        if ans["status"] == NOT_IN_MODEL:
            if set(ans) != {"status", "model"} or not isinstance(ans["model"], str) or not ans["model"]:
                problems.append(f"{key} is not_in_model and must be {{status, model}} with model a model number, got {ans!r}")
            continue

        expected = {"status"} if ans["status"] == UNKNOWN else {"status", "value"}
        if ans["status"] == UNKNOWN and "said_by" in ans:
            if ans["said_by"] != SAID_BY_CUSTOMER:
                problems.append(f"said_by of {key} must be {SAID_BY_CUSTOMER!r}, got {ans['said_by']!r}")
                continue
            expected = {"status", "said_by"}
        if ans["status"] == ANSWERED and "from_model" in ans:
            source = ans["from_model"]
            if (
                not isinstance(source, dict)
                or set(source) != {"model", "quote"}
                or not all(isinstance(v, str) and v for v in source.values())
            ):
                problems.append(f"from_model of {key} must be {{model, quote}}, both non-empty text, got {source!r}")
                continue
            expected = {"status", "value", "from_model"}
        if set(ans) != expected:
            problems.append(f"{key} is {ans['status']} and may only have the keys {sorted(expected)}, got {sorted(ans)}")
            continue

        if ans["status"] == ANSWERED:
            problem = _check_value(fields[key], ans["value"])
            if problem:
                problems.append(problem)

    return problems
