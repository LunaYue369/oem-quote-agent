"""Find price-list model numbers mentioned in the conversation and map them to archetypes."""

import re

from quote_graph import knowledge
from quote_graph.state import SAID_PREFIXES


def named_models(messages: list[str], models: list[str]) -> list[str]:
    """Models mentioned by the customer or the salesperson (AI lines are ignored)."""
    prefixes = tuple(SAID_PREFIXES.values())
    said = "\n".join(m.removeprefix(p) for m in messages for p in prefixes if m.startswith(p))

    found = [model for model in models if _said(model, said)]

    for stem, members in version_stems(models).items():
        if not any(m in found for m in members) and _said(stem, said):
            found.extend(members)
    return [m for m in models if m in found]


NOT_A_MODEL_STEM = ("NW-LORA",)


def _said(model: str, said: str) -> bool:
    """Whether a model (or its stem) is mentioned, tolerant of spacing, case and the brand prefix."""
    parts = re.findall(r"[a-z]+|[0-9]+", model.lower())
    if parts[0] == "nw" and len(parts) > 1:
        body = r"(?:nw[\s_-]*)?" + r"[\s_-]*".join(parts[1:])
    else:
        body = r"[\s_-]*".join(parts)
    return re.search(rf"(?<![a-z0-9]){body}(?![a-z0-9])", said, re.IGNORECASE) is not None


def version_stems(models: list[str]) -> dict[str, list[str]]:
    """Model stems shared by several versions (colour, connectivity, module vs kit)."""
    stems: dict[str, list[str]] = {}
    for model in models:
        m = re.fullmatch(r"(.+)[-_ ]([A-Za-z0-9]+)", model)
        if m is None or m.group(1).upper() == "NW":
            continue
        stems.setdefault(m.group(1), []).append(model)
    return {s: ms for s, ms in stems.items() if s not in models and s not in NOT_A_MODEL_STEM}


def versions_named(message: str) -> list[tuple[str, list[str]]]:
    """Stems mentioned without a version when several versions exist."""
    models = [p["model"] for p in knowledge.catalog()["products"]]
    prefixes = tuple(SAID_PREFIXES.values())
    said = "\n".join(m.removeprefix(p) for m in message.split("\n") for p in prefixes if m.startswith(p))
    return [
        (stem, members)
        for stem, members in version_stems(models).items()
        if len(members) > 1 and _said(stem, said) and not any(_said(m, said) for m in members)
    ]


def model_owners() -> dict[str, str | None]:
    """Archetype that each price-list model belongs to."""
    owner = {m: key for key, a in knowledge.archetypes().items() for g in a["base_products"] for m in g["models"]}
    return {p["model"]: owner.get(p["model"]) for p in knowledge.catalog()["products"]}


def mentions(message: str) -> list[tuple[str, str, str | None]]:
    """Models mentioned in this message with their names and owning archetypes."""
    owners = model_owners()
    names = {p["model"]: p["name"] for p in knowledge.catalog()["products"]}
    found = named_models(message.split("\n"), list(owners))
    return [(m, names[m], owners[m]) for m in found]
