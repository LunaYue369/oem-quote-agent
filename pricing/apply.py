"""Apply the pricing rules to one set of requirements: unit price and one-time fees.

The code only computes from parameters written in knowledge/pricing/pricing_rules.yaml. A rule
whose parameter is null is not computed and is marked for manual quoting.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from pricing.tiers import TierPrice, lookup_unit_price

CENT = Decimal("0.01")

NO_CERTIFICATION_FEE = {"none": "the customer adds no certification", "customer": "the customer handles certification"}

OPTIONAL_READS = ("timeline", "certification_owner", "certifications", "industrial_design_owner")

PRICED_PARTIAL = "priced_partial"

RuleOutcome = tuple[str, Decimal | None, Decimal | None, str]


@dataclass
class ChargeLine:
    """One fee line on a quote."""
    key: str
    label: str
    status: str
    one_time_usd: Decimal | None = None
    unit_price_add_usd: Decimal | None = None
    note: str = ""
    estimated: bool = False
    partial: bool = False


@dataclass
class PricingResult:
    """Pricing result for one set of requirements."""
    base: TierPrice
    lines: list[ChargeLine]
    unit_price_usd: Decimal | None
    one_time_usd: Decimal
    complete: bool
    flags: list[str] = field(default_factory=list)


def _codes(values: list[str]) -> str:
    """Internal codes in backticks, so the page can swap them for display names."""
    return ", ".join(f"`{v}`" for v in values)


def _money(v: str | None) -> Decimal | None:
    """Round to cents."""
    return None if v is None else Decimal(v)


def _is_estimated(section: dict) -> bool:
    """Whether a rule section relies on estimated parameters."""
    return any(b["source"] == "estimate" for b in section["basis"])


def _per_market_fixed(params: dict, req: dict, base: TierPrice) -> RuleOutcome:
    """One one-time fee per target market."""
    owner = req.get("certification_owner")
    if owner in NO_CERTIFICATION_FEE:
        return "not_applicable", None, None, NO_CERTIFICATION_FEE[owner]

    fees = params["usd_by_market"]
    named = req.get("certifications")
    if named:
        by_item = params["market_by_certification"]
        markets = list(dict.fromkeys(by_item[c] for c in named if by_item[c] is not None))
        unpriced = [c for c in named if by_item[c] is None]
    else:
        markets, unpriced = req["target_markets"], []
    head = ["computed from the certification items the customer named"] if named else []

    known = [m for m in markets if fees[m] is not None]
    missing = [m for m in markets if fees[m] is None]
    if not known:
        why = ([f"no certification fee set for these markets: {_codes(missing)}"] if missing else []) + (
            [f"these certification items have no separate price: {_codes(unpriced)}"] if unpriced else [])
        return "needs_manual", None, None, "; ".join(head + why)

    total = sum((Decimal(fees[m]) for m in known), Decimal("0"))
    left_out = ([f"markets left out: {_codes(missing)}; no basis for a certification fee, to be confirmed"] if missing else []) + (
        [f"certification items left out: {_codes(unpriced)}; no separate price, to be confirmed"] if unpriced else [])
    return (PRICED_PARTIAL if left_out else "priced"), total, None, "; ".join(head + left_out)


def _setup_plus_unit_price_add(params: dict, req: dict, base: TierPrice) -> RuleOutcome:
    """A setup fee plus an amount added to every unit."""
    setup, unit_add = _money(params["setup_usd"]), _money(params["unit_price_add_usd"])

    if setup is None or unit_add is None:
        return "needs_manual", None, None, "white-label setup fee or per-unit fee is not set"

    return "priced", setup, unit_add, ""


def _fixed_by_route(params: dict, req: dict, base: TierPrice) -> RuleOutcome:
    """A one-time fee chosen by development route."""
    route = req["base_route"]
    fee = _money(params["usd_by_route"][route])

    if fee is None:
        return "needs_manual", None, None, f"no fee set for the `{route}` route"

    return "priced", fee, None, ""


def _surcharge_pct(params: dict, req: dict, base: TierPrice) -> RuleOutcome:
    """Percentage surcharge on the unit price when the requested lead time is shorter than normal."""
    weeks = req.get("timeline")
    if weeks is None:
        return "not_applicable", None, None, "no lead time stated; quoted at the normal lead time"

    normal = params["normal_weeks_by_stage"][req["stage"]]
    if normal is None:
        return "needs_manual", None, None, f"normal weeks for the `{req['stage']}` stage are not set, so a rush cannot be determined"

    if weeks >= Decimal(normal):
        return "not_applicable", None, None, ""

    pct = _money(params["surcharge_pct"])
    if pct is None:
        return "needs_manual", None, None, f"customer wants {weeks} weeks, shorter than the normal {normal} weeks; the rush surcharge is not set"

    if base.unit_price_usd is None:
        return "needs_manual", None, None, "no list unit price found, so a percentage surcharge cannot be applied"

    add = (base.unit_price_usd * pct / 100).quantize(CENT, rounding=ROUND_HALF_UP)

    return "priced", None, add, f"customer wants {weeks} weeks, shorter than the normal {normal} weeks"


METHODS: dict[str, Callable[[dict, dict, TierPrice], RuleOutcome]] = {
    "per_market_fixed": _per_market_fixed,
    "setup_plus_unit_price_add": _setup_plus_unit_price_add,
    "fixed_by_route": _fixed_by_route,
    "surcharge_pct": _surcharge_pct,
}


def _reference_note(rule: dict, req: dict, defaulted: list[str]) -> str | None:
    """Note text when a computed line is shown for reference only, else None."""
    for cond in rule.get("reference_when", []):
        if "defaulted" in cond and cond["defaulted"] in defaulted:
            return cond["note"]
        if "field" in cond and req.get(cond["field"]) in cond["values"]:
            return cond["note"]
    return None


def _apply_rule(rule: dict, req: dict, base: TierPrice, defaulted: list[str]) -> ChargeLine:
    """Compute one rule into one ChargeLine."""
    for f, allowed in rule.get("applies_when", {}).items():
        if req.get(f) is not None and req[f] not in allowed:
            return ChargeLine(rule["key"], rule["label"], "not_applicable")

    for f, reasons in rule.get("not_charged_when", {}).items():
        if req.get(f) in reasons:
            return ChargeLine(rule["key"], rule["label"], "not_applicable", note=reasons[req[f]])

    unanswered = [f for f in rule["reads"] if f not in OPTIONAL_READS and req.get(f) is None]
    if unanswered:
        return ChargeLine(rule["key"], rule["label"], "needs_input", note=f"not answered yet: {_codes(unanswered)}")

    status, one_time, unit_add, note = METHODS[rule["method"]](rule["params"], req, base)

    partial = status == PRICED_PARTIAL
    if partial:
        status = "priced"

    estimated = status == "priced" and _is_estimated(rule)

    ref = _reference_note(rule, req, defaulted) if status == "priced" else None
    if ref is not None:
        status, note = "reference", "; ".join(x for x in (ref, note) if x)

    return ChargeLine(rule["key"], rule["label"], status, one_time, unit_add, note, estimated, partial)


def _check_margin_floor(unit_price: Decimal | None, unit_cost: Decimal | None, min_margin_pct: Decimal | None) -> list[str]:
    """Flag a unit price whose margin falls below the floor."""
    if unit_price is None or unit_cost is None or min_margin_pct is None:
        return ["margin_unchecked"]
    margin_pct = (unit_price - unit_cost) / unit_price * 100
    if margin_pct < min_margin_pct:
        return ["below_margin_floor"]
    return []


def fee_lines(requirements: dict, base: TierPrice, rules_file: dict, defaulted: list[str]) -> list[ChargeLine]:
    """Compute one fee line per rule, in rule-file order, without totals."""
    return [_apply_rule(r, requirements, base, defaulted) for r in rules_file["rules"]]


def apply_pricing(
    requirements: dict, product: dict, tiers: list[dict], rules_file: dict, unit_cost_usd: Decimal | None, defaulted: list[str]
) -> PricingResult:
    """Apply all pricing rules to one set of requirements."""
    base = lookup_unit_price(product, tiers, requirements["quantity"])

    lines = fee_lines(requirements, base, rules_file, defaulted)

    priced = [ln for ln in lines if ln.status == "priced"]

    one_time = sum((ln.one_time_usd for ln in priced if ln.one_time_usd is not None), Decimal("0"))

    unit = None
    if base.unit_price_usd is not None:
        unit = base.unit_price_usd + sum((ln.unit_price_add_usd for ln in priced if ln.unit_price_add_usd is not None), Decimal("0"))

    complete = unit is not None and all(ln.status in ("priced", "not_applicable", "reference") and not ln.partial for ln in lines)

    cost, cost_estimated = unit_cost_usd, False
    pct = _money(rules_file["unit_cost"]["pct_of_list_price"])
    if cost is None and pct is not None and base.unit_price_usd is not None:
        cost = (base.unit_price_usd * pct / 100).quantize(CENT, rounding=ROUND_HALF_UP)
        cost_estimated = _is_estimated(rules_file["unit_cost"])

    floor = _money(rules_file["margin_floor"]["min_margin_pct"])
    flags = _check_margin_floor(unit, cost, floor)

    if flags != ["margin_unchecked"]:
        if cost_estimated:
            flags.append("unit_cost_estimated")
        if _is_estimated(rules_file["margin_floor"]):
            flags.append("margin_floor_estimated")

    return PricingResult(base, lines, unit, one_time, complete, flags)
