"""Assemble a full quote: several options (A/B/C), each with unit price, one-time fees,
ranges and totals per quantity.
"""

from dataclasses import dataclass, field, replace
from decimal import Decimal

from i18n import lookup
from intake.answers import ANSWERED, _check_value, answer_state, validate_answers
from intake.defaults import Requirements, fill_defaults
from intake.gaps import Gaps, compute_gaps
from pricing.apply import ChargeLine, PricingResult, apply_pricing, fee_lines
from pricing.ranges import OFF_THE_SHELF_ROUTES, QuoteRange, quote_range
from pricing.tiers import TierPrice, lookup_unit_price


@dataclass
class OptionSpec:
    """An option proposed by the model: which base model, what is assumed for unanswered fields, and why."""
    key: str
    model: str | None
    assume: dict
    why: str
    spec_checks: dict[str, str] = field(default_factory=dict)
    slot: int | None = None
    quantity: int | None = None


@dataclass
class Scenario:
    """The price of one option at one quantity."""
    quantity: int
    pricing: PricingResult | None
    range: QuoteRange | None
    total_low_usd: Decimal | None
    total_high_usd: Decimal | None
    reference: TierPrice | None
    manual_lines: list[ChargeLine] = field(default_factory=list)


@dataclass
class QuoteOption:
    """One fully priced option."""
    key: str
    model: str | None
    why: str
    manual_reason: str | None
    assumed: dict
    defaulted: list[str]
    unresolved: dict[str, str]
    open_splits: dict[str, list[str]]
    scenarios: list[Scenario]
    spec_checks: dict[str, str] = field(default_factory=dict)
    slot: int | None = None


@dataclass
class Quote:
    """A complete quote."""
    archetype: str
    can_quote: bool
    final_gaps: Gaps
    options: list[QuoteOption]


def _check_assume(archetype: dict, final_answers: dict, spec: OptionSpec) -> None:
    """Validate an option's assumptions against the archetype and the customer's answers."""
    fields = {f["key"]: f for f in archetype["required_fields"]}

    for k, v in spec.assume.items():
        if k not in fields:
            raise ValueError(f"option {spec.key} assumes {k}, which is not a required field of {archetype['key']}")

        if answer_state(final_answers, k) == ANSWERED:
            raise ValueError(f"option {spec.key} must not change {k}, which the customer already answered")

        problem = _check_value(fields[k], v)
        if problem:
            raise ValueError(f"invalid assumption in option {spec.key}: {problem}")


def _explain_lines(result: PricingResult, req: Requirements, rules_file: dict) -> PricingResult:
    """Replace the note on lines that cannot be priced with the real reason."""
    reads = {r["key"]: r["reads"] for r in rules_file["rules"]}

    lines = []
    for ln in result.lines:
        if ln.status == "needs_input":
            stuck = [k for k in reads[ln.key] if k in req.unresolved]
            if stuck:
                ln = replace(ln, note="; ".join(f"no value for {k}: {req.unresolved[k]}" for k in stuck))
        lines.append(ln)

    return replace(result, lines=lines)


def _total(unit: Decimal | None, qty: int, one_time: Decimal) -> Decimal | None:
    """Total for a quantity: unit price times quantity plus one-time fees."""
    return None if unit is None else unit * qty + one_time


def _price_option(
    archetype: dict, final_answers: dict, spec: OptionSpec, final_gaps: Gaps, catalog: dict, rules_file: dict, language: str | None
) -> QuoteOption:
    """Price one option into a QuoteOption."""
    _check_assume(archetype, final_answers, spec)

    archetype_models = [m for group in archetype["base_products"] for m in group["models"]]
    if spec.model is None:
        if archetype_models:
            raise ValueError(f"option {spec.key} has no model; options of {archetype['key']} must pick a base model")
        product = None
    else:
        product = next((p for p in catalog["products"] if p["model"] == spec.model), None)
        if product is None:
            raise ValueError(f"model {spec.model} of option {spec.key} is not on the price list")
        if archetype_models and spec.model not in archetype_models:
            raise ValueError(f"model {spec.model} of option {spec.key} is not a base model of {archetype['key']}")

    merged = {**final_answers, **{k: {"status": ANSWERED, "value": v} for k, v in spec.assume.items()}}
    if spec.quantity is not None:
        merged["quantity"] = {"status": ANSWERED, "value": spec.quantity}
    req = fill_defaults(archetype, merged)

    fields = {f["key"]: f for f in archetype["required_fields"]}
    blocking_splits = [k for k in req.splits if fields[k]["criticality"] == "blocking"]
    if blocking_splits:
        raise ValueError(f"option {spec.key} must assume {', '.join(blocking_splits)} first; blocking fields cannot be left to split options")
    open_splits = dict(req.splits)

    off_the_shelf = product is not None and req.values.get("base_route") in OFF_THE_SHELF_ROUTES
    manual_reason = lookup.pick(archetype["manual_quote"], language) if not archetype_models and not off_the_shelf else None
    for f in archetype["required_fields"]:
        for o in f.get("options", []):
            if manual_reason is None and o.get("manual_quote") and req.values.get(f["key"]) == o["value"]:
                manual_reason = lookup.pick(o["manual_quote"], language)

    if "quantity" in req.ranges:
        quantities = list(req.ranges["quantity"])
    else:
        quantities = [req.values["quantity"]]

    scenarios = []
    for qty in quantities:
        if manual_reason is not None:
            reference = lookup_unit_price(product, catalog["tiers"], qty) if product is not None else None
            r = replace(req, values={**req.values, "quantity": qty})
            base = reference or TierPrice(spec.model or "", qty, None, "", None)
            lines = _explain_lines(
                PricingResult(base, fee_lines(r.values, base, rules_file, r.defaulted), None, Decimal("0"), False, []), r, rules_file
            ).lines
            scenarios.append(Scenario(qty, None, None, None, None, reference, lines))
            continue

        r = replace(req, values={**req.values, "quantity": qty})

        result = _explain_lines(apply_pricing(r.values, product, catalog["tiers"], rules_file, None, r.defaulted), r, rules_file)

        qr = quote_range(result, final_gaps, r, archetype, rules_file)

        scenarios.append(Scenario(qty, result, qr,
                                  _total(qr.unit_price_low_usd, qty, qr.one_time_low_usd),
                                  _total(qr.unit_price_high_usd, qty, qr.one_time_high_usd),
                                  None))

    return QuoteOption(spec.key, spec.model, spec.why, manual_reason, dict(spec.assume), list(req.defaulted),
                       dict(req.unresolved), open_splits, scenarios, dict(spec.spec_checks), spec.slot)


def _check_same_shape(options: list[QuoteOption]) -> None:
    """Options must be comparable: same quantities, totals present or absent together."""
    shapes = {
        o.key: [(s.quantity, None if o.manual_reason else s.total_low_usd is None) for s in o.scenarios] for o in options
    }

    slot_of = {o.key: o.slot for o in options}
    for slot in dict.fromkeys(slot_of.values()):
        group = {k: sh for k, sh in shapes.items() if slot_of[k] == slot}
        first = next(iter(group.values()))
        priced = [sh for sh in group.values() if all(t is not None for _, t in sh)]
        for k, sh in group.items():
            if [q for q, _ in sh] != [q for q, _ in first]:
                raise ValueError(f"option {k} does not line up with the others and cannot be compared: {sh} vs {first}")
            if priced and all(t is not None for _, t in sh) and sh != priced[0]:
                raise ValueError(f"option {k} does not line up with the others and cannot be compared: {sh} vs {priced[0]}")


def assemble_quote(
    archetype: dict, final_answers: dict, specs: list[OptionSpec], catalog: dict, rules_file: dict, language: str | None
) -> Quote:
    """Assemble the complete quote for this inquiry."""
    problems = validate_answers(archetype, final_answers)
    if problems:
        raise ValueError("malformed answers: " + "; ".join(problems))

    if len({s.key for s in specs}) != len(specs):
        raise ValueError("duplicate option keys")

    final_gaps = compute_gaps(archetype, final_answers)

    options = [_price_option(archetype, final_answers, s, final_gaps, catalog, rules_file, language) for s in specs]

    _check_same_shape(options)

    return Quote(archetype["key"], final_gaps.can_quote, final_gaps, options)
