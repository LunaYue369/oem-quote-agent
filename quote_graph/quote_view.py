"""Turn a priced Quote into plain data for the page: quote card and option comparison.

Internal details such as margin checks stay out of this view.
"""

import re
from decimal import Decimal

from intake.answers import ANSWERED
from intake.defaults import fill_defaults
from pricing.apply import ChargeLine
from pricing.quote import Quote, QuoteOption, Scenario
from pricing.tiers import TierPrice
from i18n import lookup
from quote_graph import fixed_text, knowledge, names

MODEL_LANG = "zh"


def _money(amount: Decimal | None) -> str | None:
    """Two-decimal string, or None."""
    return None if amount is None else f"{amount:.2f}"


def _span(low: Decimal | None, high: Decimal | None) -> dict | None:
    """A low/high pair, or None when both are missing."""
    if low is None and high is None:
        return None
    return {"low": _money(low), "high": _money(high)}


def _value_label(field: dict, value) -> str:
    """Model-facing label of a field value."""
    labels = {o["value"]: o["label"] for o in field.get("options", [])}
    if isinstance(value, list):
        return ", ".join(labels.get(v, str(v)) for v in value)
    return labels.get(value, str(value))


PART_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{3,}")
NUMBER_WITH_UNIT = re.compile(r"\d+[A-Za-z]{1,3}")


def _unmatched_parts(field: dict, value, quote: str) -> list[str]:
    """Customer-specified parts that the chosen model's spec does not mention."""
    if not field.get("part_check") or not quote:
        return []
    squash = lambda text: re.sub(r"[^a-z0-9]", "", text.lower())  # noqa: E731
    spec = squash(quote)
    parts = []
    for token in PART_TOKEN.findall(str(value)):
        is_part = re.search(r"[A-Za-z]", token) and re.search(r"\d", token) and not NUMBER_WITH_UNIT.fullmatch(token)
        if is_part and squash(token) not in spec and token not in parts:
            parts.append(token)
    return parts


def _field_item(field: dict, value, language: str | None) -> dict:
    """A field and its value with labels and display names."""
    return {
        "key": field["key"],
        "label": field["label"],
        "name": names.field_name(field, language),
        "value": value,
        "value_label": _value_label(field, value),
        "value_name": names.value_name(field, value, language),
    }


def _terms(archetype: dict) -> dict[str, str]:
    """Internal codes mapped to display names."""
    terms = {}
    for f in archetype["required_fields"]:
        terms[f["key"]] = lookup.pick(f["display"], MODEL_LANG)
        for o in f.get("options", []):
            terms[o["value"]] = lookup.pick(o["display"], MODEL_LANG)
    return terms


def _named(text: str, terms: dict[str, str]) -> str:
    """Replace internal codes (written in backticks by the pricing code) with display names."""
    if not terms:
        return text
    return re.sub(r"`([A-Za-z0-9_]+)`", lambda m: terms.get(m.group(1), m.group(0)), text)


def _basis(ln: ChargeLine, rule: dict, terms: dict[str, str]) -> str:
    """Why a fee line has this amount, or why it has none."""
    note = _named(ln.note, terms)
    if ln.status not in ("priced", "reference"):
        return note
    if not ln.estimated:
        return note or "from the pricing rules"
    reasons = " ".join(b["reason"] for b in rule.get("basis", []) if b.get("source") == "estimate" and b.get("reason"))
    estimate = f"estimate: {reasons}" if reasons else "estimate"
    return f"{note.rstrip('。.')}. {estimate}" if note else estimate


def _line_view(
    ln: ChargeLine, low: Decimal | None, high: Decimal | None, rules: dict[str, dict], terms: dict[str, str], language: str | None
) -> dict:
    """One fee line for the page."""
    rule = rules[ln.key]
    status_key = "status_partial" if ln.partial else f"status_{ln.status}"
    return {
        "key": ln.key,
        "label": ln.label,
        "name": lookup.pick(rule["display"], language),
        "status": ln.status,
        "partial": ln.partial,
        "status_label": fixed_text.text(status_key, MODEL_LANG),
        "status_name": fixed_text.text(status_key, language),
        "one_time": _span(low, high),
        "unit_price_add": _money(ln.unit_price_add_usd),
        "unit_name": lookup.pick(rule["unit_display"], language) if ln.unit_price_add_usd is not None and "unit_display" in rule else None,
        "estimated": ln.estimated,
        "note": ln.note,
        "basis": _basis(ln, rule, terms),
    }


def _tier_view(base: TierPrice, tiers: dict[str, dict], source: dict, language: str | None) -> dict:
    """Which price list and tier a unit price came from."""
    keys = list(tiers)
    above = keys.index(base.reached_tier) + 1
    return {
        "reached": base.reached_tier,
        "priced": base.priced_tier,
        "reached_label": tiers[base.reached_tier]["label"],
        "priced_label": tiers[base.priced_tier]["label"] if base.priced_tier is not None else None,
        "next_label": tiers[keys[above]]["label"] if above < len(keys) else None,
        "priced_qty": (
            {"min": tiers[base.priced_tier]["min_qty"], "max": tiers[base.priced_tier]["max_qty"]}
            if base.priced_tier is not None else None
        ),
        "source_file": source["file"],
        "source_date": source["file_date"],
        "flags": list(base.flags),
        "notes": [fixed_text.text(f"tier_{f}", MODEL_LANG) for f in base.flags],
        "note_names": [fixed_text.text(f"tier_{f}", language) for f in base.flags],
    }


def _scenario_view(
    s: Scenario, rules: dict[str, dict], terms: dict[str, str], tiers: dict[str, dict], source: dict | None, language: str | None
) -> dict:
    """One quantity scenario for the page."""
    if s.pricing is None:
        return {
            "quantity": s.quantity,
            "manual": True,
            "unit_price": None,
            "list_unit_price": None,
            "tier": None,
            "lines": [_line_view(ln, ln.one_time_usd, ln.one_time_usd, rules, terms, language) for ln in s.manual_lines],
            "one_time": None,
            "total": None,
            "estimate_class": None,
            "range_estimated": False,
            "reference_unit_price": _money(s.reference.unit_price_usd) if s.reference else None,
            "reference_tier": _tier_view(s.reference, tiers, source, language) if s.reference else None,
        }

    lines = []
    for ln in s.pricing.lines:
        low, high = s.range.one_time_rule_ranges.get(ln.key, (ln.one_time_usd, ln.one_time_usd))
        lines.append(_line_view(ln, low, high, rules, terms, language))
    base = s.pricing.base
    return {
        "quantity": s.quantity,
        "manual": False,
        "unit_price": _span(s.range.unit_price_low_usd, s.range.unit_price_high_usd),
        "list_unit_price": _money(base.unit_price_usd),
        "tier": _tier_view(base, tiers, source, language),
        "lines": lines,
        "one_time": _span(s.range.one_time_low_usd, s.range.one_time_high_usd),
        "total": _span(s.total_low_usd, s.total_high_usd),
        "estimate_class": s.range.estimate_class,
        "range_estimated": s.range.widths_estimated,
        "reference_unit_price": None,
        "reference_tier": None,
    }


def _option_view(
    o: QuoteOption, archetype: dict, answers: dict, products: dict[str, dict], tiers: dict[str, dict],
    rules: dict[str, dict], language: str | None,
) -> dict:
    """One option for the page."""
    fields = {f["key"]: f for f in archetype["required_fields"]}

    merged = {**answers, **{k: {"status": ANSWERED, "value": v} for k, v in o.assumed.items()}}
    values = fill_defaults(archetype, merged).values

    product = products.get(o.model) if o.model else None
    source = product["price_source"] if product else None

    return {
        "key": o.key,
        "model": o.model,
        "model_name": product["name"] if product else None,
        "why": o.why,
        "manual_reason": o.manual_reason,
        "reference_only": bool(o.model and o.manual_reason),
        "slot": o.slot,
        "assumed": [_field_item(fields[k], v, language) for k, v in o.assumed.items()],
        "defaulted": [_field_item(fields[k], values[k], language) for k in o.defaulted],
        "unresolved": [
            {"key": k, "label": fields[k]["label"], "name": names.field_name(fields[k], language), "reason": r}
            for k, r in o.unresolved.items()
        ],
        "open_splits": [
            {
                "key": k,
                "label": fields[k]["label"],
                "name": names.field_name(fields[k], language),
                "values": [_field_item(fields[k], v, language) for v in vs],
            }
            for k, vs in o.open_splits.items()
        ],
        "scenarios": [_scenario_view(s, rules, _terms(archetype), tiers, source, language) for s in o.scenarios],
        "spec_checks": [
            {
                **_field_item(fields[k], merged[k]["value"], language),
                "quote": quote or None,
                "unconfirmed": "".join(quote.split()).lower() in knowledge.unconfirmed_supplement_lines(),
                "unmatched_parts": _unmatched_parts(fields[k], merged[k]["value"], quote),
            }
            for k, quote in o.spec_checks.items()
            if merged.get(k, {}).get("status") == ANSWERED
        ],
    }


def quote_view(quote: Quote, archetype: dict, answers: dict, catalog: dict, rules_file: dict, language: str | None) -> dict:
    """The whole quote as plain data."""
    products = {p["model"]: p for p in catalog["products"]}
    tiers = {t["key"]: t for t in catalog["tiers"]}
    rules = {r["key"]: r for r in rules_file["rules"]}

    fields = {f["key"]: f for f in archetype["required_fields"]}
    gaps = [
        {
            "key": g.key,
            "label": g.label,
            "name": names.field_name(fields[g.key], language),
            "why": fields[g.key].get("why"),
            "criticality": g.criticality,
            "state": g.state,
        }
        for g in quote.final_gaps.gaps
    ]

    options = [_option_view(o, archetype, answers, products, tiers, rules, language) for o in quote.options]
    return {
        "archetype": {"key": archetype["key"], "label": archetype["name"], "name": lookup.pick(archetype["display"], language)},
        "can_quote": quote.can_quote,
        "options": options,
        "bundle": bundle_view(options),
        "gaps": gaps,
    }


def bundle_view(options: list[dict]) -> dict | None:
    """Totals for a bundle, one option per group."""
    slots = sorted({o["slot"] for o in options if o["slot"] is not None})
    if len(slots) < 2:
        return None
    groups = [[o["key"] for o in options if o["slot"] == s] for s in slots]
    by_key = {o["key"]: o for o in options}
    if len({len(by_key[g[0]]["scenarios"]) for g in groups}) != 1:
        return None
    scenarios = []
    for i in range(len(by_key[groups[0][0]]["scenarios"])):
        quantities = [by_key[g[0]]["scenarios"][i]["quantity"] for g in groups]
        low, high = Decimal("0"), Decimal("0")
        for group in groups:
            totals = [by_key[k]["scenarios"][i]["total"] for k in group if by_key[k]["scenarios"][i]["total"]]
            if not totals:
                low = high = None
                break
            low += min(Decimal(t["low"]) for t in totals)
            high += max(Decimal(t["high"]) for t in totals)
        total = None if low is None else {"low": f"{low:.2f}", "high": f"{high:.2f}"}
        scenarios.append({"quantities": quantities, "total": total})
    same = all(len(set(s["quantities"])) == 1 for s in scenarios)
    return {"groups": groups, "same_quantity": same, "scenarios": scenarios}
