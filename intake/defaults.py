"""Fill unanswered fields with the archetype's defaults so pricing can read plain values.

A default that cannot be resolved stays unresolved and the affected price line is left for manual quoting.
"""

from dataclasses import dataclass, field

from intake.answers import ANSWERED, answer_state
from intake.gaps import _applies_ask_when, _skipped


@dataclass
class Requirements:
    """Requirements with defaults applied, ready for pricing."""
    values: dict
    defaulted: list[str] = field(default_factory=list)
    ranges: dict[str, tuple[int, ...]] = field(default_factory=dict)
    splits: dict[str, list[str]] = field(default_factory=dict)
    unresolved: dict[str, str] = field(default_factory=dict)


def _by_field(f: dict, req: Requirements) -> tuple[object, str | None]:
    """Resolve a default that depends on the value of another field."""
    dep = f["default"]["field"]
    table = f["default"]["values"]
    dep_value = req.values.get(dep)

    if dep_value is None:
        if dep in req.splits:
            pairs = ", ".join(f"{k} -> {'no single value' if v is None else v}" for k, v in table.items())
            return None, f"split into options by {dep}: {pairs}"
        return None, f"{dep} has no value, so this cannot be derived"

    mapped = table[dep_value]
    if mapped is None:
        return None, f"no single value when {dep} is {dep_value}"

    return mapped, None


def fill_defaults(archetype: dict, answers: dict) -> Requirements:
    """Apply defaults to the customer's answers."""
    req = Requirements(values={})

    for f in archetype["required_fields"]:
        key = f["key"]

        if not _applies_ask_when(f, answers):
            req.values[key] = None
            continue

        if _skipped(f, answers):
            req.values[key] = f.get("skip_value")
            continue

        if answer_state(answers, key) == ANSWERED:
            v = answers[key]["value"]
            if f["value_type"] == "integer_or_range" and isinstance(v, dict):
                req.values[key] = None
                req.ranges[key] = (v["min"], v["max"])
            elif f["value_type"] == "integer_or_range" and isinstance(v, list):
                req.values[key] = None
                req.ranges[key] = tuple(v)
            else:
                req.values[key] = v
            continue

        req.values[key] = None
        d = f.get("default")
        if d is None:
            continue
        kind = d["kind"]

        if kind == "value":
            v = d["value"]
            req.values[key] = list(v) if isinstance(v, list) else v
            req.defaulted.append(key)

        elif kind == "by_field":
            v, reason = _by_field(f, req)
            if reason is None:
                req.values[key] = v
                req.defaulted.append(key)
            else:
                req.unresolved[key] = reason

        elif kind == "range":
            req.ranges[key] = (d["min"], d["max"])

        elif kind == "split":
            req.splits[key] = list(d["values"])

        elif kind == "unresolved":
            req.unresolved[key] = d["reason"]


    return req
