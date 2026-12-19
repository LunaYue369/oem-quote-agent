"""Convert state values (dataclasses, Decimals, tuples) into JSON-storable values."""

import dataclasses
from decimal import Decimal

from pricing.apply import CENT


def to_jsonable(value):
    """Recursively convert a value into something that fits in a jsonb column."""
    if value is None or isinstance(value, (bool, int, str)):
        return value

    if isinstance(value, Decimal):
        return money(value)

    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: to_jsonable(getattr(value, f.name)) for f in dataclasses.fields(value)}

    if isinstance(value, dict):
        bad = [k for k in value if not isinstance(k, str)]
        if bad:
            raise TypeError(f"dict keys must be strings, got {bad!r}")
        return {k: to_jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_jsonable(v) for v in value]

    raise TypeError(f"cannot store in jsonb: {type(value).__name__} {value!r}")


def money(amount: Decimal) -> str:
    """Format an amount as a two-decimal string."""
    if amount != amount.quantize(CENT):
        raise ValueError(f"amount has more than two decimal places: {amount}")
    return f"{amount:.2f}"
