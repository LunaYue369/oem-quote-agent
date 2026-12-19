"""Compare two versions of the answers and decide what has to be re-quoted."""

from dataclasses import dataclass

from intake.answers import ANSWERED

AFFECTS = ("unit_price", "nre", "tooling", "certification", "lead_time")


@dataclass
class Changes:
    """What differs between two versions of the answers."""
    archetype_changed: bool
    changed: list[str]
    affects: list[str]
    needs_regenerate: bool


def _same_answer(field: dict, old: dict | None, new: dict | None) -> bool:
    """Whether two answers to the same field count as equal."""
    if old is None or new is None:
        return old is None and new is None

    if old["status"] != new["status"]:
        return False

    if old["status"] != ANSWERED:
        return True

    if field["value_type"] == "multi_choice":
        return set(old["value"]) == set(new["value"])
    return old["value"] == new["value"]


def compute_changes(old_archetype: dict, old_answers: dict, new_archetype: dict, new_answers: dict) -> Changes:
    """Diff the answers before and after a customer change and list the affected price components."""
    if old_archetype["key"] != new_archetype["key"]:
        return Changes(True, [], list(AFFECTS), True)

    changed = [
        f["key"] for f in new_archetype["required_fields"]
        if not _same_answer(f, old_answers.get(f["key"]), new_answers.get(f["key"]))
    ]

    by_key = {f["key"]: f for f in new_archetype["required_fields"]}
    touched = {a for k in changed for a in by_key[k]["affects"]}
    affects = [a for a in AFFECTS if a in touched]

    return Changes(False, changed, affects, bool(affects))
