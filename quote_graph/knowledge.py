"""Knowledge data used by the graph: product archetypes, price lists, pricing rules.

Loaded from YAML on first use and cached; callers must not mutate the returned dicts.
"""

from functools import cache
from pathlib import Path

import yaml

KNOWLEDGE = Path(__file__).resolve().parent.parent / "knowledge"


def _read(path: Path) -> dict:
    """Read one YAML file."""
    return yaml.safe_load(path.read_text(encoding="utf-8"))


@cache
def archetypes() -> dict[str, dict]:
    """All archetypes by key."""
    out = {}
    for f in sorted((KNOWLEDGE / "archetypes").glob("*.yaml")):
        data = _read(f)
        out[data["key"]] = data
    return out


@cache
def fallback_key() -> str:
    """Key of the catch-all archetype."""
    return next(k for k, a in archetypes().items() if a.get("fallback"))


def _mark_price_source(one: dict) -> None:
    """Tag each product with the price list file and date its prices came from."""
    source = {"file": Path(one["source"]["file"]).name, "file_date": one["source"]["file_date"]}
    for product in one["products"]:
        product["price_source"] = dict(source)


@cache
def catalog() -> dict:
    """The merged price list."""
    files = sorted((KNOWLEDGE / "products").glob("*.yaml"))
    data = _read(files[0])
    _mark_price_source(data)
    for f in files[1:]:
        more = _read(f)
        _mark_price_source(more)
        if more["tiers"] != data["tiers"]:
            raise ValueError(f"quantity tiers of {f.name} differ from {files[0].name}; they cannot be merged into one price list")
        same = ("supplier", "price_type", "price_basis", "currency")
        if [more["source"][k] for k in same] != [data["source"][k] for k in same]:
            raise ValueError(f"supplier, price terms or currency of {f.name} differ from {files[0].name}; they cannot be merged into one price list")
        data["products"].extend(more["products"])
    models = [p["model"] for p in data["products"]]
    if len(models) != len(set(models)):
        raise ValueError(f"the same model appears in two price lists: {sorted(m for m in set(models) if models.count(m) > 1)}")
    extra = _supplement_lines({p["model"] for p in data["products"]})
    for product in data["products"]:
        if product["model"] in extra:
            product["specs_raw"] = "\n".join([product["specs_raw"], *extra[product["model"]]])
    return data


SUPPLEMENT_KEYS = ("model", "field", "label", "value", "zh", "caveat", "confirmed", "basis", "noted_on")


def _supplement_lines(models: set[str]) -> dict[str, list[str]]:
    """Supplementary facts per model, rendered as lines appended to the spec text."""
    lines: dict[str, list[str]] = {}
    for item in _read(KNOWLEDGE / "supplements" / "northwind.yaml")["supplements"]:
        if set(item) != set(SUPPLEMENT_KEYS):
            raise ValueError(f"keys of this entry in supplements/northwind.yaml must be exactly {list(SUPPLEMENT_KEYS)}: {item}")
        if item["model"] not in models:
            raise ValueError(f"model in supplements/northwind.yaml is not on the price list: {item['model']}")
        if not all(str(item[k]).strip() for k in ("field", "label", "value", "caveat", "basis")) or not isinstance(item["confirmed"], bool):
            raise ValueError(f"this entry in supplements/northwind.yaml has an empty field, or confirmed is not true / false: {item}")
        zh = item["zh"]
        if not isinstance(zh, dict) or set(zh) != {"label", "value"} or not all(str(v).strip() for v in zh.values()):
            raise ValueError(f"zh of this entry in supplements/northwind.yaml must have exactly label and value, both non-empty: {item}")
        lines.setdefault(item["model"], []).append(_supplement_line(item))
    return lines


def _supplement_line(item: dict) -> str:
    """Render one supplementary fact, including where it comes from."""
    return f"{item['label'].strip()} ({item['caveat'].strip()}): {item['value'].strip()}"


@cache
def supplements_by_model() -> dict[str, list[dict]]:
    """Supplementary facts grouped by model."""
    catalog()
    by_model: dict[str, list[dict]] = {}
    for item in _read(KNOWLEDGE / "supplements" / "northwind.yaml")["supplements"]:
        by_model.setdefault(item["model"], []).append({**item, "line": _supplement_line(item)})
    return by_model


@cache
def unconfirmed_supplement_lines() -> frozenset[str]:
    """Normalised lines of supplements not yet confirmed by the supplier."""
    items = _read(KNOWLEDGE / "supplements" / "northwind.yaml")["supplements"]
    return frozenset("".join(_supplement_line(item).split()).lower() for item in items if not item["confirmed"])


@cache
def rules_file() -> dict:
    """The pricing rules."""
    return _read(KNOWLEDGE / "pricing" / "pricing_rules.yaml")
