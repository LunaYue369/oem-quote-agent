"""Customer-facing names of required fields and their values."""

from i18n import lookup
from quote_graph import fixed_text


def field_name(field: dict, language: str | None) -> str:
    """Display name of a required field."""
    return lookup.pick(field["display"], language)


def _number(n: int) -> str:
    """Integer with thousands separators."""
    return f"{n:,}"


def value_name(field: dict, value, language: str | None) -> str:
    """Display form of a field value."""
    vt = field["value_type"]
    names = {o["value"]: lookup.pick(o["display"], language) for o in field.get("options", [])}
    if vt == "single_choice":
        return names.get(value, str(value))
    if vt == "multi_choice":
        return fixed_text.join([names.get(v, str(v)) for v in value], language)
    if vt == "integer_or_range" and isinstance(value, dict):
        return fixed_text.text("value_units_range", language, low=_number(value["min"]), high=_number(value["max"]))
    if vt == "integer_or_range" and isinstance(value, list):
        return fixed_text.text("value_units", language, n=fixed_text.SPLIT_JOINER.join(_number(v) for v in value))
    if vt == "integer" and value == 0 and field.get("allow_zero"):
        return fixed_text.text("value_no_samples", language)
    if vt in ("integer_or_range", "integer"):
        return fixed_text.text("value_units", language, n=_number(value))
    if vt == "weeks":
        return fixed_text.text("value_weeks", language, n=value)
    return str(value)


def split_name(field: dict, values: list, language: str | None) -> str:
    """Display form of values that are quoted separately."""
    return fixed_text.SPLIT_JOINER.join(value_name(field, v, language) for v in values)
