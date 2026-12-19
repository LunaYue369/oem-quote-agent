"""Look up a base model's unit price by quantity.

Lookup only, no interpolation: the result is always a value printed in the price list, or None.
"""

from dataclasses import dataclass, field
from decimal import Decimal


@dataclass
class TierPrice:
    """Result of a price lookup."""
    model: str
    quantity: int
    unit_price_usd: Decimal | None
    reached_tier: str
    priced_tier: str | None
    flags: list[str] = field(default_factory=list)


def lookup_unit_price(product: dict, tiers: list[dict], quantity: int) -> TierPrice:
    """Unit price of a product at a quantity, with the tier it came from."""
    if quantity < 1:
        raise ValueError(f"quantity must be at least 1, got {quantity}")

    reached_index = max(i for i, t in enumerate(tiers) if t["min_qty"] <= quantity)
    reached = tiers[reached_index]

    flags = []
    if reached_index == len(tiers) - 1 and quantity > reached["max_qty"]:
        flags.append("above_max_tier")
    elif quantity > reached["max_qty"]:
        flags.append("between_tiers")

    priced_index = next(
        (i for i in range(reached_index, -1, -1) if product["prices_usd"][tiers[i]["key"]] is not None),
        None,
    )
    if priced_index != reached_index:
        flags.append("tier_price_missing")

    if priced_index is None:
        return TierPrice(product["model"], quantity, None, reached["key"], None, flags)

    if reached_index == 0 and quantity > reached["max_qty"]:
        flags.append("beyond_sample_range")

    priced_key = tiers[priced_index]["key"]
    return TierPrice(
        model=product["model"],
        quantity=quantity,
        unit_price_usd=Decimal(product["prices_usd"][priced_key]),
        reached_tier=reached["key"],
        priced_tier=priced_key,
        flags=flags,
    )
