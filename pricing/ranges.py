"""Widen prices into ranges: the more information is missing, the wider the range."""

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from intake.changes import AFFECTS
from intake.gaps import Gaps
from intake.defaults import Requirements
from pricing.apply import CENT, PricingResult

ONE_TIME_AFFECTS = {"nre", "tooling", "certification"}

NEVER_WIDENED = {"branding"}

OFF_THE_SHELF_ROUTES = ("as_is", "white_label")


@dataclass
class QuoteRange:
    """Low/high range of a quote."""
    estimate_class: str | None
    widened: list[str]
    unit_price_low_usd: Decimal | None
    unit_price_high_usd: Decimal | None
    one_time_rule_ranges: dict[str, tuple[Decimal, Decimal]] = field(default_factory=dict)
    one_time_low_usd: Decimal = Decimal("0")
    one_time_high_usd: Decimal = Decimal("0")
    widths_estimated: bool = False


def _estimate_class(gaps: Gaps, req: Requirements) -> str | None:
    """Estimate class of this inquiry, from its gaps and unresolved defaults."""
    has_blocking = any(g.criticality == "blocking" for g in gaps.gaps)
    has_important = any(g.criticality == "important" for g in gaps.gaps)

    if has_blocking or req.unresolved:
        return "class_5"

    if has_important:
        return "class_4"

    if req.values.get("base_route") in OFF_THE_SHELF_ROUTES:
        return None
    return "class_3"


def _widened_affects(archetype: dict, gaps: Gaps, req: Requirements) -> list[str]:
    """Which price components are widened."""
    touched = set()
    for g in gaps.gaps:
        if g.criticality == "optional" or g.key in req.ranges or g.key in req.splits:
            continue
        touched |= set(g.affects)

    route = req.values.get("base_route")
    if route is not None and route not in OFF_THE_SHELF_ROUTES:
        base_route = next(f for f in archetype["required_fields"] if f["key"] == "base_route")
        touched |= set(base_route["affects"])

    if route in OFF_THE_SHELF_ROUTES:
        touched.discard("unit_price")

    return [a for a in AFFECTS if a in touched]


def _widen(amount: Decimal, low_pct: Decimal, high_pct: Decimal) -> tuple[Decimal, Decimal]:
    """Widen an amount by low/high percentages, rounded to cents."""
    low = (amount * (100 - low_pct) / 100).quantize(CENT, rounding=ROUND_HALF_UP)
    high = (amount * (100 + high_pct) / 100).quantize(CENT, rounding=ROUND_HALF_UP)
    return low, high


def quote_range(
    result: PricingResult, gaps: Gaps, req: Requirements, archetype: dict, rules_file: dict
) -> QuoteRange:
    """Attach ranges to a priced result."""
    cls = _estimate_class(gaps, req)

    if cls is None:
        exact = {ln.key: (ln.one_time_usd, ln.one_time_usd)
                 for ln in result.lines if ln.status == "priced" and ln.one_time_usd is not None}
        return QuoteRange(None, [], result.unit_price_usd, result.unit_price_usd, exact,
                          result.one_time_usd, result.one_time_usd, False)

    width = rules_file["estimate_classes"][cls]
    low_pct, high_pct = Decimal(width["low_pct"]), Decimal(width["high_pct"])
    widened = _widened_affects(archetype, gaps, req)

    unit_low = unit_high = result.unit_price_usd
    if unit_low is not None and "unit_price" in widened:
        unit_low, unit_high = _widen(unit_low, low_pct, high_pct)

    rule_affects = {r["key"]: r["affects"] for r in rules_file["rules"]}
    one_time_rule_ranges = {}
    for ln in result.lines:
        if ln.status != "priced" or ln.one_time_usd is None:
            continue
        hit = set(rule_affects[ln.key]) & ONE_TIME_AFFECTS & set(widened) if ln.key not in NEVER_WIDENED else set()
        one_time_rule_ranges[ln.key] = _widen(ln.one_time_usd, low_pct, high_pct) if hit else (ln.one_time_usd, ln.one_time_usd)

    one_time_low = sum((lo for lo, _ in one_time_rule_ranges.values()), Decimal("0"))
    one_time_high = sum((hi for _, hi in one_time_rule_ranges.values()), Decimal("0"))

    widths_estimated = any(b["source"] == "estimate" for b in rules_file["estimate_classes"]["basis"])

    return QuoteRange(cls, widened, unit_low, unit_high, one_time_rule_ranges, one_time_low, one_time_high, widths_estimated)
