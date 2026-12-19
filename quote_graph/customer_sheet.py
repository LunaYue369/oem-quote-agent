"""Customer-facing quote sheet: the same quote version rendered in the language the salesperson chose.

Amounts are never re-computed or re-written by the model. The model only rewrites free-text
explanations and names, and the result is checked before it replaces the English text.
"""

import copy
import json
import re

from i18n import lookup
from quote_graph import knowledge, llm, phrase
from quote_graph.quote_view import quote_view

REWRITE_PROMPT = """You are writing the customer-facing quote sheet for a company that builds AI hardware on an ODM/OEM basis.
Each option on the sheet has a sentence on "Why this option", and options that need a manual quote also have a
"Reason for manual quote". Both were written in Chinese for our own sales team and must now be rewritten in the
customer's language for the sheet that goes to the customer.
When the user message contains "Names on the sheet", those names (item names, option names, fee names...) must be
written in the customer's language as well.

Rules:
1. The last line of the user message says which language to write in. Write everything in it; keep model numbers
   (e.g. NW-PT30) and terms such as FCC, CE, LTE-M, App and logo as they are.
2. Return one entry per option, in the order given, with the key copied back unchanged. No extra entries, none missing.
3. why: rewrite the option's "Why this option" in that language without changing the meaning. Add no feature, claim or
   promise that is not in the source. It is addressed to the customer: use the second person (you, your), not "the customer".
4. manual_reason: if the option's "Reason for manual quote" is not "none", rewrite it the same way; if it is "none",
   return an empty string.
5. names: each name comes in a Chinese and an English version with the same meaning. Write a short name in the target
   language for each, returned by number, none missing. Keep digits in names unchanged (e.g. the 1,000 in "1,000 units").
6. Write no prices, fees or discounts, no amounts and no currencies, and no number that is not in the source.
7. If the source mentions other customers, internal cost, margin or how prices are set, leave all of that out.

Reply with one JSON object. Do not echo the input."""


def _name_slots(view: dict) -> list[tuple]:
    """Every customer-visible name on the sheet, in a fixed order."""
    slots = [(view["archetype"], "name")]
    for o in view["options"]:
        for f in o["assumed"] + o["defaulted"]:
            slots += [(f, "name"), (f, "value_name")]
        slots += [(u, "name") for u in o["unresolved"]]
        for sp in o["open_splits"]:
            slots.append((sp, "name"))
            for f in sp["values"]:
                slots += [(f, "name"), (f, "value_name")]
        for s in o["scenarios"]:
            if s["tier"]:
                slots += [(s["tier"]["note_names"], i) for i in range(len(s["tier"]["note_names"]))]
            for ln in s["lines"]:
                slots += [(ln, "name"), (ln, "status_name")]
                if ln["unit_name"] is not None:
                    slots.append((ln, "unit_name"))
    slots += [(g, "name") for g in view["gaps"]]
    return slots


def _name_pairs(zh: dict, en: dict) -> list[tuple[str, str]]:
    """Pair the Chinese and English versions of each name, deduplicated."""
    pairs = []
    for (zc, zk), (ec, ek) in zip(_name_slots(zh), _name_slots(en)):
        pair = (zc[zk], ec[ek])
        if pair not in pairs:
            pairs.append(pair)
    return pairs


def build_rewrite_schema(keys: list[str], name_count: int) -> dict:
    """JSON schema for the rewrite: per-option text plus optional translated names."""
    option = {
        "type": "object",
        "additionalProperties": False,
        "required": ["key", "why", "manual_reason"],
        "properties": {
            "key": {"type": "string", "enum": list(keys)},
            "why": {"type": "string"},
            "manual_reason": {"type": "string"},
        },
    }
    properties = {"options": {"type": "array", "items": option}}
    if name_count:
        ids = [f"n{i}" for i in range(name_count)]
        properties["names"] = {
            "type": "object",
            "additionalProperties": False,
            "required": ids,
            "properties": {i: {"type": "string"} for i in ids},
        }
    return {
        "name": "customer_sheet",
        "strict": True,
        "schema": {"type": "object", "additionalProperties": False, "required": list(properties), "properties": properties},
    }


def _option_head(option: dict) -> str:
    """Heading line that tells the model which option it is rewriting."""
    if option["model"] is None:
        return f"Option {option['key']}"
    if option["model_name"] is None:
        return f"Option {option['key']} ({option['model']})"
    return f"Option {option['key']} ({option['model']}, {option['model_name']})"


def build_rewrite_messages(zh: dict, pairs: list[tuple[str, str]], language: str) -> list[dict]:
    """Build the two messages for the rewrite call."""
    lines = []
    for o in zh["options"]:
        lines += [
            _option_head(o),
            f"  Why this option: {o['why']}",
            f"  Reason for manual quote: {o['manual_reason'] or 'none'}",
            "",
        ]
    if pairs:
        lines.append("Names on the sheet:")
        lines += [f"n{i} | Chinese: {z} | English: {e}" for i, (z, e) in enumerate(pairs)]
        lines.append("")
    lines.append(phrase.language_line(language))
    return [{"role": "system", "content": REWRITE_PROMPT}, {"role": "user", "content": "\n".join(lines)}]


def _allowed_digits(zh: dict, pairs: list[tuple[str, str]]) -> set[str]:
    """Digits that may appear after rewriting: only those present in the source text."""
    parts = [f"{z}\n{e}" for z, e in pairs]
    for o in zh["options"]:
        parts += [o["why"], o["manual_reason"] or "", o["model"] or "", o["model_name"] or ""]
    return set(re.findall(r"\d+", "\n".join(parts)))


def _check_rewrite(payload: dict, zh: dict, pairs: list[tuple[str, str]], language: str) -> list[str]:
    """Validate the rewritten text and names."""
    problems = []

    want = [o["key"] for o in zh["options"]]
    got = [o["key"] for o in payload["options"]]
    if got != want:
        problems.append(f"option keys must be exactly {want} in this order, got {got}")

    originals = {o["key"]: o for o in zh["options"]}
    for o in payload["options"]:
        if not o["why"].strip():
            problems.append(f"why of {o['key']} is empty")
        manual = originals.get(o["key"], {}).get("manual_reason")
        if manual is None and o["manual_reason"].strip():
            problems.append(f"{o['key']} does not need a manual quote, so manual_reason must be an empty string")
        if manual is not None and not o["manual_reason"].strip():
            problems.append(f"{o['key']} needs a manual quote, so manual_reason must not be empty")
    names = payload.get("names", {})
    problems += [f"n{i} is empty" for i in range(len(pairs)) if not names[f"n{i}"].strip()]

    parts = [x for o in payload["options"] for x in (o["why"], o["manual_reason"])] + list(names.values())
    text = "\n".join(x.strip() for x in parts if x.strip())
    if phrase.PRICE_PATTERN.search(text):
        problems.append("a price or currency appears; prices are shown elsewhere on the sheet and must not be mentioned here")
    invented = sorted(set(re.findall(r"\d+", text)) - _allowed_digits(zh, pairs))
    if invented:
        problems.append(f"numbers that are not in the source: {invented}")

    return problems + phrase.language_problems(text, language)


def _apply_rewrite(payload: dict, zh: dict, en: dict, pairs: list[tuple[str, str]]) -> dict:
    """Apply a validated rewrite to a copy of the English sheet; amounts stay untouched."""
    out = copy.deepcopy(en)

    rewritten = {o["key"]: o for o in payload["options"]}
    for o in out["options"]:
        o["why"] = rewritten[o["key"]]["why"].strip()
        if o["manual_reason"] is not None:
            o["manual_reason"] = rewritten[o["key"]]["manual_reason"].strip()

    translated = {pair: payload["names"][f"n{i}"].strip() for i, pair in enumerate(pairs)}
    if translated:
        for (zc, zk), (oc, ok) in zip(_name_slots(zh), _name_slots(out)):
            oc[ok] = translated[(zc[zk], oc[ok])]
    return out


def rewrite_sheet(client, zh: dict, en: dict, language: str, config: llm.LLMConfig) -> dict | None:
    """Rewrite the sheet into the target language, retry once on problems, return None if it still fails."""
    english = language == "en" or language.startswith("en-")
    pairs = [] if english else _name_pairs(zh, en)
    prompt = build_rewrite_messages(zh, pairs, language)
    schema = build_rewrite_schema([o["key"] for o in zh["options"]], len(pairs))
    try:
        payload = llm.call_json(client, prompt, schema, config)
        problems = _check_rewrite(payload, zh, pairs, language)

        if problems:
            retry = [
                *prompt,
                {"role": "assistant", "content": json.dumps(payload, ensure_ascii=False)},
                {"role": "user", "content": "The reply above has these problems. Rewrite it in full:\n" + "\n".join(f"- {p}" for p in problems)},
            ]
            payload = llm.call_json(client, retry, schema, config)
            problems = _check_rewrite(payload, zh, pairs, language)
    except llm.LLMCallFailed as err:
        problems = [str(err)]

    if problems:
        print(f"[customer_sheet] could not write the {language} sheet: " + "; ".join(problems))
        return None
    return _apply_rewrite(payload, zh, en, pairs)


def sheet_view(state: dict, language: str) -> dict:
    """The latest quote in state as a full quote view in Chinese or English, without recomputation."""
    archetype = knowledge.archetypes()[state["quoted_archetype_key"]]
    return quote_view(state["quote"], archetype, state["quoted_answers"], knowledge.catalog(), knowledge.rules_file(), language)


def customer_sheet(client, state: dict, language: str, config: llm.LLMConfig) -> dict | None:
    """Build the customer-facing quote sheet in the chosen language."""
    if state["quote"] is None:
        raise ValueError("no quote has been issued yet, so there is no sheet")

    zh = sheet_view(state, "zh")

    if lookup.resolve(language) == "zh":
        return zh

    return rewrite_sheet(client, zh, sheet_view(state, "en"), language, config)
