"""Draft quote options. Code first lists what an option may be built from (option_space);
the model then picks from that list (draft_options) and its picks are validated.
"""

import json
import re
from dataclasses import dataclass, replace
from typing import TypedDict

from i18n import lookup
from intake.answers import ANSWERED, NOT_IN_MODEL, answer_state
from intake.changes import compute_changes
from intake.gaps import applies
from pricing.quote import OptionSpec
from quote_graph import fixed_text, knowledge, llm, named, phrase, stance
from quote_graph.prompt_parts import SPEAKERS_NOTE


@dataclass
class OptionSpace:
    """What the model may choose from: one model number and one value per assumable field."""
    models: list[str]
    assume_choices: dict[str, list[str]]


def option_space(archetype: dict, answers: dict) -> OptionSpace:
    """List the selectable models and the fields to assume for the current answers."""
    models = [m for group in archetype["base_products"] for m in group["models"]]

    assume_choices = {}
    for f in archetype["required_fields"]:
        if answer_state(answers, f["key"]) == ANSWERED:
            continue
        if not applies(f, answers):
            continue
        if f["key"] == "base_route":
            assume_choices[f["key"]] = [o["value"] for o in f["options"] if o["value"] != "as_is"]
        elif f["criticality"] == "blocking" and f.get("default", {}).get("kind") == "split":
            assume_choices[f["key"]] = list(f["default"]["values"])

    answered = _answered_values(answers)
    for k, v, rk, allowed, _ in _requires(archetype):
        if answered.get(k) == v and rk in assume_choices:
            assume_choices[rk] = [x for x in assume_choices[rk] if x in allowed]
        if rk in answered and answered[rk] not in allowed and k in assume_choices:
            assume_choices[k] = [x for x in assume_choices[k] if x != v]

    return OptionSpace(models=models, assume_choices=assume_choices)


def _route_models(archetype: dict, answers: dict, models: list[str]) -> list[str]:
    """Narrow the models to the group designated for the customer's development route."""
    route = _answered_values(answers).get("base_route")
    wanted = [m for g in archetype["base_products"] if route in g.get("reference_for", []) for m in g["models"]]
    left = [m for m in models if m in wanted]
    return left or models


def _answered_values(answers: dict) -> dict:
    """Plain values of the answered fields."""
    return {k: a["value"] for k, a in answers.items() if a["status"] == ANSWERED}


def _requires(archetype: dict) -> list[tuple[str, str, str, list[str], str]]:
    """Flatten the 'requires' constraints declared on options in the archetype."""
    return [
        (f["key"], o["value"], r["field"], list(r["values"]), r["reason"])
        for f in archetype["required_fields"]
        for o in f.get("options", [])
        for r in o.get("requires", [])
    ]


def _violations(archetype: dict, values: dict) -> list[str]:
    """Constraints violated by a combination of values."""
    return [
        f"when {k} is {v}, {rk} must be one of {allowed}, got {values[rk]!r} ({reason})"
        for k, v, rk, allowed, reason in _requires(archetype)
        if values.get(k) == v and rk in values and values[rk] not in allowed
    ]


MAX_OPTIONS = 3

MAX_SPEC_QUOTES = 3

MAX_QUOTE_CHARS = 100


def _squash(text: str) -> str:
    """Normalise text for checking quoted spec lines."""
    return re.sub(r"[\s；]+", "", text).lower()

SYSTEM_PROMPT = """You are drafting quote options for a customer of a company that builds AI hardware on an ODM/OEM basis.
An option is: one base model + assumptions made for the customer on items they left open + why this option is proposed.
Prices are computed by code and are not your concern.
""" + SPEAKERS_NOTE + """
Suggestions about options from "Sales: " (e.g. 'lead with white label', 'do not push PT30') are followed just like the
customer's requirements.

Rules:
1. Draft 1 to 3 options. They must differ in a way the customer can choose between: a different base model, a different
   development route or a different system composition. Never draft two identical options.
   When the requirements are clear and only one approach is reasonable, draft one.
2. Models come only from "Base models to choose from". Read each model's spec text and pick the ones that match what the
   customer has stated (connectivity, water resistance, positioning, battery life, form factor...). If the spec text contradicts
   what the customer wants, do not pick it.
3. Every option picks one value for each of the "Items to assume for the customer". Follow any preference in the
   customer's words (e.g. 'just a simple rebrand first' -> white label).
4. If this turn asks for a different kind of option ('can we also get one without a SIM', 'is there a cheaper way'),
   draft what the customer asks for.
5. For each option first write spec_quotes: 1 to 3 spans copied verbatim from the model's spec text that support
   "this model matches the customer's requirements". Change nothing.
   Each span covers only one or two of the items the spec separates with "；" (e.g. "Water resistance: IP67"), never the
   whole spec.
   Then write spec_checks (present only when the user message has "Specs to check for every model"): fill in every item
   listed there. If the spec text covers the item, copy the sentence about it verbatim (e.g. the customer wants
   Wi-Fi positioning and PT20B says "GNSS only by default; Wi-Fi and cell-tower assist optional."); if no sentence covers it,
   use "". The sentence must really be about that item.
   why is one or two sentences for the customer: how this option meets their requirements and how it differs from the others.
   Start by saying what kind of device it is, with an explicit subject ('A collar-clip pet tracker that ...'); do not open
   with 'this model' or 'this option'. The model number is already shown before why, so do not repeat it.
   Features and parameters mentioned in why must be in the spec text: never say it 'supports' or 'meets' something the
   spec does not state. The reverse holds too: do not say the model lacks a feature the spec states. When the customer
   wants only one of several, say which one this option uses, not that the model only has that one (spec lists LTE-M and
   Bluetooth, customer wants Bluetooth: write 'this option is found through the phone over Bluetooth', not 'Bluetooth only').
   When the spec states a default and an option (GNSS only by default; Wi-Fi and cell-tower assist optional), say both in why;
   do not just say 'supports Wi-Fi positioning', or the customer will assume it is the default.
   For every item whose spec_checks value is "", why must say the spec does not state it and it needs confirming;
   for items that are not "", why must not contain such wording.
   Text in parentheses inside a customer answer describes the option chosen and is not an extra requirement
   ('satellite plus Wi-Fi and cell-tower positioning (works indoors)' means those three positioning methods); do not flag it as missing.
   why is for the customer: do not mention the checking process ('the spec states', 'verified').
   Specs the customer never answered about (e.g. no word on positioning) are not mentioned at all: do not list spec
   parameters the customer never raised (water rating, SIM type, battery capacity) to introduce the device.
   No spec text contains certifications: do not say a model meets any market or certification; that fee is quoted separately.
   Keep why to one or two sentences and do not explain why other models were not chosen.
   The last line of the user message gives the language; write why mainly in it. Model numbers, proper nouns, industry
   terms and foreign wording quoted from the customer may stay as they are.
   No prices, amounts or currencies; no option codes (such as white_label), though model numbers are fine.
   Do not write quantities or lead times or other numbers the customer may change later ('good for a 500-unit trial'):
   when only the quantity changes, the options and their why are reused.

Reply with one JSON object whose only key is options (each option has model, the assumed items, spec_quotes, spec_checks
if present, and why). Do not echo the input."""


def _spec_check_keys(archetype: dict, answers: dict) -> list[str]:
    """Answered fields that every option must check against the model's spec."""
    keys = []
    for f in archetype["required_fields"]:
        if not f.get("spec_check") or answer_state(answers, f["key"]) != ANSWERED:
            continue
        skipped = {o["value"] for o in f.get("options", []) if o.get("no_spec_check")}
        if f["value_type"] == "single_choice" and answers[f["key"]]["value"] in skipped:
            continue
        keys.append(f["key"])
    return keys


def build_schema(space: OptionSpace, spec_keys: list[str]) -> dict:
    """JSON schema: models and assumptions may only come from the option space."""
    properties = {"model": {"type": "string", "enum": list(space.models)}}
    for k, values in space.assume_choices.items():
        properties[k] = {"type": "string", "enum": list(values)}
    properties["spec_quotes"] = {"type": "array", "minItems": 1, "maxItems": MAX_SPEC_QUOTES, "items": {"type": "string"}}
    if spec_keys:
        properties["spec_checks"] = {
            "type": "object",
            "additionalProperties": False,
            "required": list(spec_keys),
            "properties": {k: {"type": "string"} for k in spec_keys},
        }
    properties["why"] = {"type": "string"}
    return {
        "name": "draft_options",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["options"],
            "properties": {
                "options": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": MAX_OPTIONS,
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": list(properties),
                        "properties": properties,
                    },
                },
            },
        },
    }


class Revision(TypedDict):
    """What the model sees when redrafting after feedback."""
    text: str
    questions: list[str]
    previous: list[OptionSpec]
    req_changes: list[str]


def req_revision_changes(archetype: dict, old: dict, new: dict) -> list[str]:
    """Describe each field that changed since the previous quote."""
    fields = {f["key"]: f for f in archetype["required_fields"]}
    changed = compute_changes(archetype, old, archetype, new).changed
    lines = []
    for k in changed:
        before = phrase.answer_text(fields[k], old[k]) if k in old else "not stated"
        after = phrase.answer_text(fields[k], new[k]) if k in new else "not stated"
        lines.append(f"{fields[k]['label']}: {before} → {after}")
    return lines


def _revision_text(revision: Revision, archetype: dict) -> str:
    """Extra prompt message used when redrafting."""
    fields = {f["key"]: f for f in archetype["required_fields"]}
    lines = []
    if revision["previous"]:
        lines.append("This turn revises the previous options. The customer has seen the previous quote; its options were:")
        for spec in revision["previous"]:
            labels = {k: {o["value"]: o["label"] for o in fields[k].get("options", [])} for k in spec.assume if k in fields}
            assume = ", ".join(f"{k}={v} ({labels.get(k, {}).get(v, v)})" for k, v in spec.assume.items()) or "none"
            lines.append(f"- {spec.key}: {spec.model}, assumptions: {assume}, why: {spec.why}")
    else:
        lines.append("This turn revises the previous options. They were for a different archetype with different base models; draft afresh for the current archetype.")
    if revision["req_changes"]:
        lines += ["", "The customer's requirements changed in these items:", *(f"- {c}" for c in revision["req_changes"])]
    lines += ["", f"What the customer said after seeing the quote (verbatim): {revision['text']}"]
    if revision["questions"]:
        asked = ", ".join(f"'{q}'" for q in revision["questions"])
        lines.append(f"Of this, {asked} is a question and has already been answered; ignore it when drafting options.")
    if revision["previous"]:
        lines += [
            "",
            "Revise the previous version and return the complete set of options (not only the changed ones):",
            "- options the customer asked to replace or change: change them as asked",
            "- options the customer did not mention that still fit the current requirements: copy the model and assumptions from the previous version, why may be copied too; spec_quotes are still copied from the spec text",
            "- options the customer rejected: leave them out",
            "- options the customer asked to add: append them at the end",
            "- a previous option that no longer fits the changed requirements (e.g. the spec does not match): replace it",
            "- a previous assumption the customer has now answered: no longer filled in, and absent from the reply schema",
            f"- at most {MAX_OPTIONS} options in total; if adding exceeds {MAX_OPTIONS}, keep the ones the customer named first",
            "The program re-letters the options A, B, C in the order returned.",
        ]
    return "\n".join(lines)


def build_messages(
    messages: list[str],
    message: str,
    archetype: dict,
    answers: dict,
    space: OptionSpace,
    picked: list[str],
    excluded: list[str],
    catalog: dict,
    revision: Revision | None,
    language: str | None,
) -> list[dict]:
    """Build the system and user messages."""
    fields = {f["key"]: f for f in archetype["required_fields"]}
    specs = {p["model"]: p["specs_raw"] for p in catalog["products"]}
    lines = [f"Archetype: {archetype['name']}", "", "The customer's answers:"]

    for k, f in fields.items():
        if k in answers and answers[k]["status"] != NOT_IN_MODEL:
            lines.append(f"- {f['label']}: {phrase.answer_text(f, answers[k])}")

    checks = _spec_check_keys(archetype, answers)
    if checks:
        lines += ["", "Specs to check for every model (keys of spec_checks):"]
        lines += [f"- {k} ({fields[k]['label']}): {phrase.answer_text(fields[k], answers[k])}" for k in checks]

    lines += ["", "Base models to choose from:"]
    if excluded:
        lines.append(f"(the conversation rules out {', '.join(excluded)}; removed from the base models to choose from)")
    if len(picked) == 1:
        lines.append(f"(the customer named {picked[0]}; only it may be used)")
    elif picked:
        must = picked[:MAX_OPTIONS]
        lines.append(f"(the customer named {', '.join(picked)}; choose only among these, and use each of {', '.join(must)} in at least one option)")
    for group in archetype["base_products"]:
        in_space = [m for m in group["models"] if m in space.models]
        if in_space:
            lines.append(f"## {group['group']}")
            for m in in_space:
                lines += [f"- {m}", "  Spec: " + "；".join(x.strip() for x in specs[m].splitlines() if x.strip())]

    lines += ["", "Items to assume for the customer:"]
    if not space.assume_choices:
        lines.append("(none: the customer answered everything, options differ only by model)")
    for k, values in space.assume_choices.items():
        labels = {o["value"]: o["label"] for o in fields[k].get("options", [])}
        lines.append(f"- {k} ({fields[k]['label']}): " + "; ".join(f"{v}={labels.get(v, v)}" for v in values))
    for k, v, rk, allowed, reason in _requires(archetype):
        if k in space.assume_choices and rk in space.assume_choices:
            lines.append(f"- Constraint: when {k} is {v}, {rk} must be {', '.join(allowed)}. Reason: {reason}")

    lines += ["", "Conversation:", *messages, "", f"This turn from sales: {message}", phrase.language_line(language)]
    prompt = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": "\n".join(lines)}]
    if revision is not None:
        prompt.append({"role": "user", "content": _revision_text(revision, archetype)})
    return prompt


def _check(
    payload: dict, space: OptionSpace, archetype: dict, answers: dict, picked: list[str], specs: dict[str, str]
) -> list[str]:
    """Validate drafted options; returns a list of problems."""
    problems = []
    opts = payload["options"]
    if not 1 <= len(opts) <= MAX_OPTIONS:
        problems.append(f"expected 1 to {MAX_OPTIONS} options, got {len(opts)}")
    spec_keys = _spec_check_keys(archetype, answers)
    seen = {}
    for i, o in enumerate(opts, 1):
        if o["model"] not in space.models:
            problems.append(f"model {o['model']} of option {i} is not allowed; choose from: {space.models}")
        for k, values in space.assume_choices.items():
            if o.get(k) not in values:
                problems.append(f"{k} of option {i} must be one of {values}, got {o.get(k)!r}")
        same = (o["model"], tuple(o.get(k) for k in space.assume_choices))
        if same in seen:
            problems.append(f"option {i} is identical to option {seen[same]}")
        seen.setdefault(same, i)
        assumed = {k: o.get(k) for k in space.assume_choices}
        for v in _violations(archetype, {**_answered_values(answers), **assumed}):
            problems.append(f"option {i} is invalid: {v}")
        source = _squash(specs.get(o["model"], ""))
        for quote in o["spec_quotes"]:
            if o["model"] not in space.models:
                continue
            if len(_squash(quote)) > MAX_QUOTE_CHARS:
                problems.append(f"a spec quote of option {i} is too long: quote one or two items, not the whole spec")
            elif not quote.strip() or _squash(quote) not in source:
                problems.append(f"a spec quote of option {i} is not in the spec text of {o['model']}: {quote}")
        checks = o.get("spec_checks", {})
        if sorted(checks) != sorted(spec_keys):
            problems.append(f"spec_checks of option {i} must have exactly these keys {spec_keys}, got {list(checks)}")
        for k, quote in checks.items():
            if not quote.strip() or o["model"] not in space.models:
                continue
            if len(_squash(quote)) > MAX_QUOTE_CHARS:
                problems.append(f"the spec quote for {k} of option {i} is too long: quote only the sentence about this item")
            elif _squash(quote) not in source:
                problems.append(f"the spec quote for {k} of option {i} is not in the spec text of {o['model']}: {quote}")
        why = o["why"].strip()
        if not why:
            problems.append(f"why of option {i} is empty")
        elif phrase.PRICE_PATTERN.search(why):
            problems.append(f"why of option {i} must not contain a price: {why}")
    used = {o["model"] for o in opts}
    for m in picked[:MAX_OPTIONS]:
        if m not in used:
            problems.append(f"the customer named {m}; at least one option must use it")
    return problems


def _language(payload: dict, language: str | None) -> list[str]:
    """Check that the explanations are written in the requested language."""
    return phrase.language_problems("\n".join(o["why"] for o in payload["options"]), language)


def _specs(payload: dict, space: OptionSpace) -> list[OptionSpec]:
    """Convert a validated reply into OptionSpec objects keyed A, B, C."""
    return [
        OptionSpec(
            chr(ord("A") + i),
            o["model"],
            {k: o[k] for k in space.assume_choices},
            o["why"].strip(),
            {k: quote.strip() for k, quote in o.get("spec_checks", {}).items()},
        )
        for i, o in enumerate(payload["options"])
    ]


def _with_slots(specs: list[OptionSpec], bundle: stance.Bundle | None, answers: dict) -> list[OptionSpec]:
    """Tag options with their bundle group and per-group quantity."""
    if not bundle:
        return specs
    slot_of = {m: i for i, group in enumerate(bundle.groups) for m in group}
    if any(s.model not in slot_of for s in specs) or {slot_of[s.model] for s in specs} != set(range(len(bundle.groups))):
        print(f"[options] treating as not a bundle: option models {[s.model for s in specs]} do not match groups {bundle.groups}")
        return specs
    quantities = bundle.quantities
    one_number = answer_state(answers, "quantity") == ANSWERED and isinstance(answers["quantity"]["value"], int)
    if None in quantities and any(q is not None for q in quantities) and not one_number:
        print(f"[options] only some group quantities given {quantities} and the answered quantity is not a single number; using the same for every model")
        quantities = [None] * len(quantities)
    return [replace(s, slot=slot_of[s.model], quantity=quantities[slot_of[s.model]]) for s in specs]


def _apply_supplements(specs: list[OptionSpec], archetype: dict, answers: dict, language: str | None) -> list[OptionSpec]:
    """Fill spec-check entries from supplementary facts in code, overriding the model."""
    fields = {f["key"]: f for f in archetype["required_fields"]}
    extra = knowledge.supplements_by_model()
    out = []
    for spec in specs:
        checks, why = dict(spec.spec_checks), spec.why
        for item in extra.get(spec.model, []):
            if item["field"] not in checks:
                continue
            checks[item["field"]] = item["line"]
            name = "why_supplement_confirmed" if item["confirmed"] else "why_supplement_unconfirmed"
            said = item["zh"] if lookup.resolve(language) == "zh" else item
            sentence = fixed_text.text(
                name, language, label=said["label"].strip(), value=said["value"].strip(),
                asked=phrase.answer_text(fields[item["field"]], answers[item["field"]]),
            )
            if sentence not in why:
                why = f"{why}{'' if lookup.resolve(language) == 'zh' else ' '}{sentence}"
        out.append(replace(spec, spec_checks=checks, why=why))
    return out


def _supplement_spots(payload: dict, archetype: dict, answers: dict) -> list[tuple[int, str, str, str, bool]]:
    """Spec-check entries for which a supplementary fact exists."""
    spec_keys = _spec_check_keys(archetype, answers)
    extra = knowledge.supplements_by_model()
    spots = []
    for i, o in enumerate(payload["options"], 1):
        for item in extra.get(o["model"], []):
            k = item["field"]
            if k in spec_keys:
                spots.append((i, o["model"], k, item["line"], _squash(o.get("spec_checks", {}).get(k, "")) == _squash(item["line"])))
    return spots


def _recopy_supplements(client, prompt: list[dict], payload: dict, schema: dict, config, check, archetype: dict, answers: dict) -> dict:
    """One more model call so the explanation no longer contradicts a supplementary fact."""
    spots = _supplement_spots(payload, archetype, answers)
    if not spots:
        return payload
    lines = [
        f"- {k} of option {i} ({model}): the last line of this model's spec is about this item, '{line}'. "
        "Copy that whole line into spec_checks for this item; in why, do not say the spec does not cover this item or that it needs confirming, and do not discuss it otherwise: the program appends a note after why"
        for i, model, k, line, _ in spots
    ]
    ask = "The options above are fine. Do not change the models or assumptions, nor the number or order of options. Change only the following and return everything again:\n" + "\n".join(lines)
    try:
        fixed = llm.call_json(client, [*prompt, {"role": "assistant", "content": _json(payload)}, {"role": "user", "content": ask}], schema, config)
    except llm.LLMCallFailed:
        return payload

    def picks(p: dict) -> list[dict]:
        return [{k: v for k, v in o.items() if k not in ("spec_quotes", "spec_checks", "why")} for o in p["options"]]

    if check(fixed) or picks(fixed) != picks(payload) or not all(copied for *_, copied in _supplement_spots(fixed, archetype, answers)):
        return payload
    return fixed


def _fallback(archetype: dict, answers: dict, space: OptionSpace, language: str | None) -> list[OptionSpec]:
    """Rule-based option used when the model cannot produce a valid one."""
    fields = {f["key"]: f for f in archetype["required_fields"]}

    score = {m: 0 for m in space.models}
    for k, answer in answers.items():
        if k not in fields or answer["status"] != ANSWERED:
            continue
        values = answer["value"] if isinstance(answer["value"], list) else [answer["value"]]
        for o in fields[k].get("options", []):
            if o["value"] in values:
                for b in o.get("basis", []):
                    for m in b.get("models", []):
                        if m in score:
                            score[m] += 1
    model = max(space.models, key=lambda m: score[m])

    assume = {}
    for k, values in space.assume_choices.items():
        fits = [v for v in values if not _violations(archetype, {**_answered_values(answers), **assume, k: v})]
        assume[k] = (fits or values)[0]

    group = next(lookup.pick(g["display"], language) for g in archetype["base_products"] if model in g["models"])
    picks = ""
    for k, v in assume.items():
        names = {o["value"]: lookup.pick(o["display"], language) for o in fields[k].get("options", [])}
        picks += lookup.pick(fixed_text.JOINERS, language) + names.get(v, v)
    why = fixed_text.text("why_fallback", language, group=group, model=model, picks=picks)
    return [OptionSpec("A", model, assume, why)]


def _generic_option(client, messages: list[str], answers: dict, catalog: dict, language: str | None) -> list[OptionSpec]:
    """Option for the catch-all archetype, built in code."""
    found = named.named_models(messages, [p["model"] for p in catalog["products"]])

    stances = stance.read_stances(client, messages, found, llm.load_config("stance"))
    usable = [m for m in found if stances[m] == stance.WANT] + [m for m in found if stances[m] == stance.MENTION]

    route = answers["base_route"]["value"] if answer_state(answers, "base_route") == ANSWERED else None

    if not usable:
        return [OptionSpec("A", None, {}, fixed_text.text("why_record_as_is" if route == "as_is" else "why_record", language))]

    point = usable[0]
    if route == "as_is":
        return [OptionSpec("A", point, {}, fixed_text.text("why_as_is", language, model=point))]
    if route == "white_label":
        return [OptionSpec("A", point, {}, fixed_text.text("why_white_label", language, model=point))]
    if route is None:
        return [OptionSpec("A", point, {"base_route": "white_label"}, fixed_text.text("why_assume_white_label", language, model=point))]
    return [OptionSpec("A", point, {}, fixed_text.text("why_modify", language, model=point))]


def _json(payload: dict) -> str:
    """Echo the model's first reply back for the retry."""
    return json.dumps(payload, ensure_ascii=False)


def draft_options(
    client,
    messages: list[str],
    message: str,
    archetype: dict,
    answers: dict,
    catalog: dict,
    revision: Revision | None,
    language: str | None,
    config: llm.LLMConfig,
) -> tuple[list[OptionSpec], bool]:
    """Draft options for this inquiry. Never raises: falls back to a rule-based option."""
    space = option_space(archetype, answers)
    if not space.models:
        return _generic_option(client, messages, answers, catalog, language), False

    named_all = named.named_models(messages, space.models)
    stances = stance.read_stances(client, messages, named_all, llm.load_config("stance"))
    picked = [m for m in named_all if stances[m] == stance.WANT]
    excluded = [m for m in named_all if stances[m] == stance.EXCLUDE]

    left = [m for m in space.models if m not in excluded]
    if excluded and not left:
        print(f"[options] the excluded {', '.join(excluded)} are all the base models available; drafting as if nothing was excluded")
        excluded = []
    elif excluded:
        space = OptionSpace(left, space.assume_choices)

    if picked:
        kept = [s.model for s in (revision["previous"] if revision else []) if s.model in space.models and s.model not in picked]
        space = OptionSpace([*picked, *dict.fromkeys(kept)], space.assume_choices)
    else:
        space = OptionSpace(_route_models(archetype, answers, space.models), space.assume_choices)

    bundle = stance.read_bundle(client, messages, picked, llm.load_config("stance")) if 2 <= len(picked) <= MAX_OPTIONS else None

    specs = {p["model"]: p["specs_raw"] for p in catalog["products"]}
    prompt = build_messages(messages, message, archetype, answers, space, picked, excluded, catalog, revision, language)
    schema = build_schema(space, _spec_check_keys(archetype, answers))

    def check(p: dict) -> list[str]:
        return _check(p, space, archetype, answers, picked, specs) + _language(p, language)

    try:
        payload = llm.call_json(client, prompt, schema, config)
        problems = check(payload)
        if not problems:
            payload = _recopy_supplements(client, prompt, payload, schema, config, check, archetype, answers)
            return _with_slots(_apply_supplements(_specs(payload, space), archetype, answers, language), bundle, answers), False

        retry = [
            *prompt,
            {"role": "assistant", "content": _json(payload)},
            {"role": "user", "content": "The reply above has these problems. Draft everything again:\n" + "\n".join(f"- {p}" for p in problems)},
        ]
        payload = llm.call_json(client, retry, schema, config)
        problems = check(payload)
        if not problems:
            payload = _recopy_supplements(client, prompt, payload, schema, config, check, archetype, answers)
            return _with_slots(_apply_supplements(_specs(payload, space), archetype, answers, language), bundle, answers), False
    except llm.LLMCallFailed as err:
        problems = [str(err)]

    print("[options] falling back to fixed rules: " + "; ".join(problems))
    return _fallback(archetype, answers, space, language), True
