"""Everything the assistant says to the salesperson: questions, answers, quote summary, closing.

The pattern is the same throughout: code decides what must be said, the model writes the
wording, code checks the result (keys, language, no invented numbers), retries once and
falls back to fixed text.
"""

import datetime as dt
import json
import re
from decimal import Decimal

from i18n import lookup
from intake.answers import ANSWERED, NOT_IN_MODEL
from intake.gaps import stated_default
from quote_graph import fixed_text, knowledge, llm, named, names
from quote_graph.prompt_parts import SPEAKERS_NOTE
from quote_graph.state import AI_PREFIX, AnsweredQuestion, AskedQuestion, plain_said, said_messages

SALES_ROLE = """You are the internal quoting assistant of a company that builds AI hardware on an ODM/OEM basis, talking to one of
the company's salespeople. The salesperson pastes in customer inquiries and replies and also shares their own thoughts and
questions. You help them work out what the customer needs and produce a quote.
""" + SPEAKERS_NOTE + """
Address the salesperson as "you" and refer to the customer as "the customer". Never write as if speaking to the customer
directly (not 'what product would you like to build', 'please tell us')."""

SYSTEM_PROMPT = SALES_ROLE + """
Turn the items you are given into what you say to the salesperson.

There are two cases; the user message says which one applies:
- ask requirements: each item is a piece of customer information the quote still needs. Write it as a question about the
  customer's situation (e.g. how many units does the customer want?).
- ask product: we do not know yet what product the customer wants. Each item is one of our product lines. Write one
  statement saying briefly what that line is, not a question; closing asks which one the customer wants and says that if
  none fits it will be recorded as generic hardware.

Rules:
1. The last line of the user message says "Written for the salesperson, in this language". intro, items, closing and
   example are mainly in that language. Model numbers, proper nouns, industry terms and foreign wording quoted from the
   customer may stay as they are; do not switch language elsewhere.
2. One entry per item, in the order given, key copied back unchanged. No extra entries, none missing, and no questions
   beyond the items given.
3. When asking requirements, name the options of single-choice and multi-choice items in short words (e.g. white label,
   minor change, major change or new design). Do not copy the parenthesised descriptions from the material, do not number
   the options, mention every option, do not merge any into "other" and do not mention only one. No option codes
   (such as white_label) and no type words such as "single choice" or "text".
4. No prices, fees or discounts, no amounts and no currencies; no lead-time promises; no choosing for the customer; no
   statements about whether we can do something ('we can custom develop that' is not allowed: feasibility is for engineers).
5. Stay connected to the conversation: related things already said may be picked up (they said 'around 500 units', so ask
   whether 500 is firm). Do not assume anything that was not said.
6. When asking requirements, intro is one sentence meaning: these items are still needed for a quote; tell me what you
   know, and ask the customer about the rest. Do not ask anything in intro and do not repeat an item.
   When asking product, intro may be an empty string. closing is a short wrap-up, or an empty string when not needed.
   intro must match the conversation: when the user message says "This is the first reply in this project", the
   salesperson has only pasted the first message and answered nothing yet, so do not say anything was added.
   'If none fits it will be recorded as generic hardware' is said only when asking product.
   Each entry is one or two sentences without numbering; the program adds the numbers.
7. When the user message has "Notice already sent to the salesperson earlier in this turn", that sentence has been sent;
   do not repeat it in intro.
8. Items marked "Asked last round" are asked for the second time because the answer was unclear. Do not repeat last
   round's question word for word. If something related was said last round, acknowledge it in half a sentence and then ask
   more specifically; if nothing was said, state briefly that the item still needs confirming and ask in an easier way.
   Options are still named one by one as in rule 3; only options already ruled out by what was said may be omitted.
9. example is one sample of how the salesperson might answer this round. It is shown as a grey placeholder in their
   input box so they see how to answer and how many items fit in one reply.
   Write it in the salesperson's voice relaying the customer's situation, one or two sentences they would really type,
   without numbering and not as a question.
   When asking requirements, cover every item of this round with one concrete answer each (e.g. the customer wants white
   label, 500 units first, within 8 weeks); when asking product, say which kind of product the customer wants and what for.
   Keep what was already said unchanged (they said 500 units, so the example says 500 units).
   Do not start with 'e.g.' or 'for example'; the program adds that. No prices, amounts or currencies.

Reply with one JSON object whose keys are intro, items, closing and example. Do not echo the input."""

GOODBYE_PROMPT = SALES_ROLE + """
The salesperson just said the customer is done or no longer needs this. Write a closing line.

Rules:
1. The last line of the user message says "Written for the salesperson, in this language". text is mainly in that language.
   Model numbers, proper nouns, industry terms and foreign wording quoted from the customer may stay as they are.
2. text is one or two sentences: confirm that the inquiry stops here for now and that the requirements so far are recorded.
3. No follow-up questions and no persuading; no prices or fees, no amounts and no currencies; no lead-time promises and
   no statements about whether we can do something.

Reply with one JSON object whose only key is text. Do not echo the input."""

LANGUAGE_NAMES = {
    "zh": "中文",
    "zh-Hant": "繁体中文",
    "en": "English",
    "es": "Español",
    "fr": "Français",
    "de": "Deutsch",
    "it": "Italiano",
    "pt": "Português",
    "ru": "Русский",
    "ja": "日本語",
    "ko": "한국어",
    "vi": "Tiếng Việt",
    "th": "ไทย",
    "ar": "العربية",
}


def language_name(language: str | None) -> str:
    """Language code rendered for the prompt."""
    code = language or "zh"
    name = LANGUAGE_NAMES.get(code)
    return f"{name} (language code {code})" if name else f"language code {code}"


def language_line(language: str | None) -> str:
    """Prompt line telling the model which language to write in."""
    return f"Write in this language: {language_name(language)}"


def sales_line(language: str | None) -> str:
    """Prompt line telling the model to write for the salesperson in their language."""
    return f"Written for the salesperson, in this language: {language_name(language)}"

PRICE_PATTERN = re.compile(r"[$¥￥€]|美元|人民币|(?<![^\W\d_])(?:USD|RMB)(?![^\W\d_])", re.IGNORECASE)

TYPE_WORDS = {
    "single_choice": "single choice",
    "multi_choice": "multi choice",
    "integer": "integer",
    "integer_or_range": "quantity, one number or a range",
    "weeks": "time, a number of weeks or a deadline",
    "text": "text",
}


def build_schema(keys: list[str]) -> dict:
    """JSON schema for a round of questions."""
    item = {
        "type": "object",
        "additionalProperties": False,
        "required": ["key", "question"],
        "properties": {"key": {"type": "string", "enum": list(keys)}, "question": {"type": "string"}},
    }
    return {
        "name": "write_ai_message",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["intro", "items", "closing", "example"],
            "properties": {
                "intro": {"type": "string"},
                "items": {"type": "array", "items": item},
                "closing": {"type": "string"},
                "example": {"type": "string"},
            },
        },
    }


def _field_lines(archetype: dict, keys: list[str], asked_again: list[str]) -> list[str]:
    """Fields to ask about, rendered as prompt lines."""
    fields = {f["key"]: f for f in archetype["required_fields"]}
    lines = []
    for k in keys:
        f = fields[k]
        lines.append(f"- {k}: {f['label']} ({TYPE_WORDS[f['value_type']]})")
        if f.get("options"):
            lines.append(f"  Options ({len(f['options'])} in total, mention every one): " + "; ".join(o["label"] for o in f["options"]))
        if f.get("why"):
            lines.append(f"  Why we ask: {f['why']}")
        if k in asked_again:
            lines.append("  Asked last round, still not answered clearly")
    return lines


def build_field_messages(
    messages: list[str], archetype: dict, keys: list[str], asked_again: list[str], notice: str | None, language: str | None
) -> list[dict]:
    """Messages for asking about required fields."""
    lines = [
        "Case: ask requirements",
        "",
        f"Archetype: {archetype['name']}",
        "",
        "To ask this round, in this order:",
        *_field_lines(archetype, keys, asked_again),
        "",
        *([f"Notice already sent to the salesperson earlier in this turn: {notice}", ""] if notice else []),
        *_first_reply_lines(messages),
        "Conversation:",
        *messages,
        "",
        sales_line(language),
    ]
    return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": "\n".join(lines)}]


CJK = re.compile(r"[一-鿿]")
KANA = re.compile(r"[぀-ヿ]")
HANGUL = re.compile(r"[가-힯]")


def language_problems(text: str, language: str | None) -> list[str]:
    """Check that a text is written in the expected script."""
    code = language or "zh"
    if code == "zh" or code.startswith("zh-"):
        return [] if CJK.search(text) else [f"the required language is {code}, but the text has no Chinese characters"]
    if code == "ja":
        return [] if KANA.search(text) else [f"the required language is {code}, but the text has no kana"]
    if code == "ko":
        return [] if HANGUL.search(text) else [f"the required language is {code}, but the text has no Hangul"]
    if CJK.search(text) or KANA.search(text) or HANGUL.search(text):
        return [f"the required language is {code}; the text must not contain Chinese, Japanese or Korean"]
    return []


def _first_reply_lines(messages: list[str]) -> list[str]:
    """Prompt note for the first reply of a project."""
    if not any(line.startswith(AI_PREFIX) for line in messages):
        return ["This is the first reply in this project.", ""]
    return []


def _product_lines(archetypes: dict[str, dict]) -> dict[str, dict]:
    """Product lines to present when asking what the customer wants."""
    return {k: a for k, a in archetypes.items() if not a.get("fallback")}


def build_product_messages(messages: list[str], archetypes: dict[str, dict], language: str | None) -> list[dict]:
    """Messages for asking about the product."""
    lines = ["Case: ask product", "", "Our product lines, in this order:"]
    for key, a in _product_lines(archetypes).items():
        lines.append(f"- {key}: {a['name']}")
        lines.append(f"  Description: {a['description']}")
    lines += ["", *_first_reply_lines(messages), "Conversation:", *messages, "", sales_line(language)]
    return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": "\n".join(lines)}]


def _check(payload: dict, keys: list[str]) -> list[str]:
    """Validate a round of questions."""
    problems = []

    got = [i["key"] for i in payload["items"]]
    if got != list(keys):
        problems.append(f"item keys must be exactly {list(keys)} in this order, got {got}")

    for i in payload["items"]:
        if not i["question"].strip():
            problems.append(f"question of {i['key']} is empty")

    if PRICE_PATTERN.search(_assemble(payload)):
        problems.append("a price or currency appears; do not quote prices or mention amounts when asking")
    return problems


def _assemble(payload: dict) -> str:
    """Assemble intro, numbered items and closing into one message."""
    lines = [payload["intro"].strip()]
    lines += [f"{n}. {i['question'].strip()}" for n, i in enumerate(payload["items"], 1)]
    lines.append(payload["closing"].strip())
    return "\n".join(line for line in lines if line)


def _unanswered_notes(archetype: dict, keys: list[str], language: str | None) -> dict[str, str]:
    """For fields with a stated default, the clause saying what is assumed if unanswered."""
    fields = {f["key"]: f for f in archetype["required_fields"]}
    notes = {}
    for k in keys:
        value = stated_default(fields[k])
        if value is None:
            continue
        name = f"if_unanswered_{k}" if f"if_unanswered_{k}" in fixed_text.TEXTS else "if_unanswered"
        notes[k] = fixed_text.text(name, language, value=names.value_name(fields[k], value, language))
    return notes


def _tier_notes(messages: list[str], keys: list[str], language: str | None) -> dict[str, str]:
    """Clause listing the quantities that have a price for the named models."""
    if "quantity" not in keys:
        return {}
    catalog = knowledge.catalog()
    prices = {p["model"]: p["prices_usd"] for p in catalog["products"]}
    found = named.named_models(messages, list(prices))
    groups: dict[tuple, list[str]] = {}
    for model in found:
        keys_priced = tuple(t["key"] for t in catalog["tiers"] if prices[model].get(t["key"]) is not None)
        if keys_priced:
            groups.setdefault(keys_priced, []).append(model)
    if not groups:
        return {}
    tiers = {t["key"]: t for t in catalog["tiers"]}

    def tier_name(key: str) -> str:
        t = tiers[key]
        if t["min_qty"] == t["max_qty"]:
            return fixed_text.text("tier_qty", language, qty=f"{t['min_qty']:,}")
        return fixed_text.text("tier_sample_qty", language, low=f"{t['min_qty']:,}", high=f"{t['max_qty']:,}")

    parts = [
        fixed_text.text("tier_models_list", language, models=fixed_text.join(models, language),
                        tiers=fixed_text.join([tier_name(k) for k in keys_priced], language))
        for keys_priced, models in groups.items()
    ]
    return {"quantity": fixed_text.text("tier_notes", language, parts=fixed_text.text("tier_parts_sep", language).join(parts))}


def _with_notes(payload: dict, notes: dict[str, str]) -> dict:
    """Append the notes to the matching questions."""
    items = [{**i, "question": i["question"].strip() + notes.get(i["key"], "")} for i in payload["items"]]
    return {**payload, "items": items}


def _check_example(payload: dict, language: str | None) -> list[str]:
    """Validate the example answer."""
    example = _strip_example_prefix(payload["example"])
    if not example:
        return ["example is empty"]
    problems = []
    if PRICE_PATTERN.search(example):
        problems.append("the example reply contains a price or currency")
    return problems + language_problems(example, language)


EXAMPLE_PREFIX = re.compile(r"^\s*(例如|例|比如|e\.g\.|eg\.|example|for example)\s*[：:，,]?\s*", re.IGNORECASE)


def _strip_example_prefix(example: str) -> str:
    """Remove a leading 'e.g.' the model added itself."""
    return EXAMPLE_PREFIX.sub("", example.strip()).strip()


def _example(payload: dict, language: str | None) -> str | None:
    """Validated example answer with the proper prefix, or None."""
    problems = _check_example(payload, language)
    if problems:
        print("[phrase] example reply dropped: " + "; ".join(problems))
        return None
    return fixed_text.text("example_prefix", language) + _strip_example_prefix(payload["example"])


def _write(
    client, prompt: list[dict], schema: dict, check, assemble, config: llm.LLMConfig
) -> str | tuple | None:
    """Call the model, validate, retry once; return None so the caller can use fixed text."""
    try:
        payload = llm.call_json(client, prompt, schema, config)
        problems = check(payload)
        if not problems:
            return assemble(payload)

        retry = [
            *prompt,
            {"role": "assistant", "content": _json(payload)},
            {"role": "user", "content": "The reply above has these problems. Rewrite it in full:\n" + "\n".join(f"- {p}" for p in problems)},
        ]
        payload = llm.call_json(client, retry, schema, config)
        problems = check(payload)
        if not problems:
            return assemble(payload)
    except llm.LLMCallFailed as err:
        problems = [str(err)]

    print("[phrase] falling back to fixed wording: " + "; ".join(problems))
    return None


def _json(payload: dict) -> str:
    """Echo the model's first reply back for the retry."""
    return json.dumps(payload, ensure_ascii=False)


def fields_fallback(archetype: dict, keys: list[str], language: str | None) -> str:
    """Fixed wording for asking about fields."""
    fields = {f["key"]: f for f in archetype["required_fields"]}
    notes = _unanswered_notes(archetype, keys, language)
    lines = []
    for n, k in enumerate(keys, 1):
        f = fields[k]
        name = lookup.pick(f["display"], language)
        if f.get("options"):
            options = fixed_text.gap("option", language).join(lookup.pick(o["display"], language) for o in f["options"])
            name = fixed_text.text("ask_fields_item", language, field=name, options=options)
        lines.append(f"{n}. {name}{notes.get(k, '')}")
    return "\n".join([fixed_text.text("ask_fields", language), *lines])


def product_fallback(archetypes: dict[str, dict], language: str | None) -> str:
    """Fixed wording for asking about the product."""
    names = [lookup.pick(a["display"], language) for a in _product_lines(archetypes).values()]
    return fixed_text.text("ask_product", language, names=fixed_text.join(names, language))


def ask_fields(
    client,
    messages: list[str],
    archetype: dict,
    keys: list[str],
    asked_again: list[str],
    notice: str | None,
    language: str | None,
    config: llm.LLMConfig,
) -> tuple[str, str | None]:
    """Phrase this round's questions. Never raises."""
    notes = _unanswered_notes(archetype, keys, language)
    for k, note in _tier_notes(messages, keys, language).items():
        notes[k] = note + notes.get(k, "")
    written = _write(
        client,
        build_field_messages(messages, archetype, keys, asked_again, notice, language),
        build_schema(keys),
        lambda p: _check(p, keys) + language_problems(_assemble(p), language),
        lambda p: (_assemble(_with_notes(p, notes)), _example(p, language)),
        config,
    )
    return written if written is not None else (fields_fallback(archetype, keys, language), None)


def ask_product(
    client, messages: list[str], archetypes: dict[str, dict], language: str | None, config: llm.LLMConfig
) -> tuple[str, str | None]:
    """Phrase the question about the product. Never raises."""
    keys = list(_product_lines(archetypes))
    written = _write(
        client,
        build_product_messages(messages, archetypes, language),
        build_schema(keys),
        lambda p: _check(p, keys) + language_problems(_assemble(p), language),
        lambda p: (_assemble(p), _example(p, language)),
        config,
    )
    return written if written is not None else (product_fallback(archetypes, language), None)


GOODBYE_SCHEMA = {
    "name": "say_goodbye",
    "strict": True,
    "schema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["text"],
        "properties": {"text": {"type": "string"}},
    },
}


def build_goodbye_messages(messages: list[str], language: str | None) -> list[dict]:
    """Messages for the closing line."""
    lines = ["Conversation:", *messages, "", sales_line(language)]
    return [{"role": "system", "content": GOODBYE_PROMPT}, {"role": "user", "content": "\n".join(lines)}]


def _check_goodbye(payload: dict, language: str | None) -> list[str]:
    """Validate the closing line."""
    problems = []
    if not payload["text"].strip():
        problems.append("text is empty")
    if PRICE_PATTERN.search(payload["text"]):
        problems.append("a price or currency appears; amounts must not be mentioned")
    return problems + language_problems(payload["text"], language)


def say_goodbye(client, messages: list[str], language: str | None, config: llm.LLMConfig) -> str:
    """Write a short closing. Never raises."""
    text = _write(
        client,
        build_goodbye_messages(messages, language),
        GOODBYE_SCHEMA,
        lambda p: _check_goodbye(p, language),
        lambda p: p["text"].strip(),
        config,
    )
    return text if text is not None else fixed_text.text("goodbye", language)


PRESENT_PROMPT = SALES_ROLE + """
The prices have been computed by the program and are shown on the quote card. You write the short explanation that appears
above the card in the chat, for the salesperson. The material you get may be written in Chinese.

Rules:
1. The last line of the user message says "Written for the salesperson, in this language". intro, each option's note and
   closing are mainly in that language. Model numbers, proper nouns, industry terms and foreign wording quoted from the
   customer may stay as they are; do not switch language elsewhere.
2. intro is one sentence: N options were drafted from the customer's requirements; prices and details are on the quote
   card below. N is the count given in the material; state the count once only.
3. options has one entry per option, in the order given, key copied back unchanged, none extra or missing.
   note: one or two sentences on what this option is, following the option's "Why" in the material without adding any
   feature, claim or promise that is not there. If "Reason for manual quote" is not "none", say that this option needs a
   manual quote from an engineer.
   If the option line says "not based on an existing base model; the closest existing product is ..., for reference only":
   do not say the option is that product. Make clear it is built anew to the customer's spec, that the product is only the
   closest existing one and that its unit price is a reference.
   Keep two kinds of things apart in note:
   Things the spec does not state, that were inferred or that do not yet match what the customer wants (as said in "Why"):
   keep the meaning of "Why". These are for us to clear up with engineers or the supplier. They are not assumptions made
   for the customer and not for the customer to confirm.
   Assumptions made for the customer: only the items on the "Assumed for the customer" line. Name each one, what was
   assumed, and that it needs confirming with the customer. If that line is "none", do not call anything an assumption.
   E.g. "Why" says 'the spec does not state the waterproof rating, which needs confirming' and "Assumed for the customer"
   is 'connectivity=Bluetooth only' -> '... The spec does not state the waterproof rating, which needs confirming.
   Connectivity was assumed to be Bluetooth only and should be confirmed with the customer.'
4. closing is one sentence, depending on the last block of the material:
   "The customer has said the unstated items are left to us": say the unstated items were estimated with our
   recommendations and can be confirmed with the customer when needed. Do not ask about any item.
   "Most important missing information" with items: say these are still missing and the quote gets more accurate once the
   customer answers. Mention only these items. "why we ask" is only there so you understand the item; do not write it out.
   "none": say that when the customer wants to adjust the options, the salesperson can simply paste what the customer said.
5. No prices, fees or discounts, no amounts and no currencies. No number that appears in neither the material nor the
   "Customer: " / "Sales: " lines of the conversation. No lead-time promises and no statements about whether we can do something.
6. Model numbers (e.g. NW-PT30) are written as they are, never translated.
7. When the user message has "Notice already sent to the salesperson earlier in this turn", that sentence has been sent;
   do not repeat it in intro.

Reply with one JSON object whose keys are intro, options and closing. Do not echo the input."""

MAX_ASKED_IN_SUMMARY = 2


def build_present_schema(keys: list[str]) -> dict:
    """JSON schema for the quote summary."""
    item = {
        "type": "object",
        "additionalProperties": False,
        "required": ["key", "note"],
        "properties": {"key": {"type": "string", "enum": list(keys)}, "note": {"type": "string"}},
    }
    return {
        "name": "present_quote",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["intro", "options", "closing"],
            "properties": {
                "intro": {"type": "string"},
                "options": {"type": "array", "items": item},
                "closing": {"type": "string"},
            },
        },
    }


def top_gaps(view: dict) -> list[dict]:
    """The most important missing fields of this quote."""
    return [g for level in ("blocking", "important") for g in view["gaps"] if g["criticality"] == level][:MAX_ASKED_IN_SUMMARY]


def bundle_groups(view: dict, language: str | None) -> str | None:
    """For a bundle, which options belong to each group."""
    bundle = view.get("bundle")
    if not bundle:
        return None
    models = {o["key"]: o["model"] for o in view["options"]}

    def group_text(keys: list[str]) -> str:
        names = fixed_text.text("bundle_or", language).join(
            fixed_text.text("bundle_option", language, key=k, model=models[k]) for k in keys)
        return fixed_text.text("bundle_pick", language, options=names) if len(keys) > 1 else names

    return fixed_text.text("bundle_plus", language).join(group_text(g) for g in bundle["groups"])


def bundle_note(view: dict, language: str | None) -> str | None:
    """Fixed note appended to the summary of a bundle quote."""
    groups = bundle_groups(view, language)
    if not groups:
        return None
    bundle = view["bundle"]
    if not bundle.get("same_quantity", True):
        quantities = fixed_text.text("tier_parts_sep", language).join(
            " + ".join(fixed_text.text("tier_qty", language, qty=f"{q:,}") for q in s["quantities"]) for s in bundle["scenarios"])
        return fixed_text.text("bundle_note_quantities", language, groups=groups, quantities=quantities)
    return fixed_text.text("bundle_note", language, groups=groups)


def _present_material(view: dict, delegated: bool) -> list[str]:
    """Material shown to the model for the summary; contains no prices."""
    lines = [f"This quote has {len(view['options'])} option(s), in this order:"]
    for o in view["options"]:
        if o["model"] and o["reference_only"]:
            lines.append(f"- {o['key']}: not based on an existing base model; the closest existing product is {o['model']} ({o['model_name']}), for reference only, not the option itself")
        else:
            lines.append(f"- {o['key']}: {o['model']} ({o['model_name']})" if o["model"] else f"- {o['key']}: no matching base model")
        lines.append(f"  Why: {o['why']}")
        assumed = "; ".join(f"{i['label']}={i['value_label']}" for i in o["assumed"])
        lines.append(f"  Assumed for the customer: {assumed or 'none'}")
        lines.append(f"  Reason for manual quote: {o['manual_reason'] or 'none'}")
    groups = bundle_groups(view, "zh")
    if groups:
        lines.append(f"These options form a bundle the customer buys together, not alternatives: {groups} (code appends the sentence with the bundle total and quantities after your text; do not write it)")
    if delegated:
        return [*lines, "", "The customer has said the unstated items are left to us"]
    missing = top_gaps(view)
    if not missing:
        return [*lines, "", "Most important missing information: none"]
    return [*lines, "", "Most important missing information:", *(f"- {g['label']} (why we ask: {g['why']})" for g in missing)]


def build_present_messages(
    messages: list[str], view: dict, notice: str | None, delegated: bool, language: str | None
) -> list[dict]:
    """Messages for the quote summary."""
    lines = [
        *_present_material(view, delegated),
        "",
        *([f"Notice already sent to the salesperson earlier in this turn: {notice}", ""] if notice else []),
        "Conversation:",
        *messages,
        "",
        sales_line(language),
    ]
    return [{"role": "system", "content": PRESENT_PROMPT}, {"role": "user", "content": "\n".join(lines)}]


def _allowed_numbers(messages: list[str], view: dict, notice: str | None) -> set[str]:
    """Numbers allowed in the summary: from the material, the notice and what the customer said."""
    customer = said_messages(messages)
    archetype = knowledge.archetypes()[view["archetype"]["key"]]
    option_names = [
        text
        for f in archetype["required_fields"]
        for o in f.get("options", [])
        for text in (o["label"], *o["display"].values())
    ]
    return set(re.findall(r"\d+", "\n".join([*_present_material(view, False), notice or "", *customer, *option_names])))


def _check_present(payload: dict, view: dict, allowed: set[str], language: str | None) -> list[str]:
    """Validate the quote summary."""
    problems = []

    keys = [o["key"] for o in view["options"]]
    got = [o["key"] for o in payload["options"]]
    if got != keys:
        problems.append(f"option keys must be exactly {keys} in this order, got {got}")

    if not payload["intro"].strip():
        problems.append("intro is empty")
    for o in payload["options"]:
        if not o["note"].strip():
            problems.append(f"note of {o['key']} is empty")

    text = _assemble_present(payload, view, language)
    if PRICE_PATTERN.search(text):
        problems.append("a price or currency appears; prices are on the quote card and must not be mentioned")
    invented = sorted(set(re.findall(r"\d+", text)) - allowed)
    if invented:
        problems.append(f"numbers that are in neither the material nor the customer's words: {invented}")

    written = "\n".join([payload["intro"], *(o["note"] for o in payload["options"]), payload["closing"]])
    return problems + language_problems(written, language)


def _assemble_present(payload: dict, view: dict, language: str | None) -> str:
    """Assemble the summary; option keys and model numbers are inserted by code."""
    options = {o["key"]: o for o in view["options"]}
    lines = [payload["intro"].strip()]
    for o in payload["options"]:
        option = options.get(o["key"])
        model = option["model"] if option else None
        if model and option["reference_only"]:
            head = f"{o['key']}. {fixed_text.text('option_reference_only', language, model=model)}"
        else:
            head = f"{o['key']}. {model}" if model else o["key"]
        lines.append(f"{head}: {o['note'].strip()}")
    lines.append(payload["closing"].strip())
    return "\n".join(line for line in lines if line)


def present_quote(
    client,
    messages: list[str],
    view: dict,
    notice: str | None,
    delegated: bool,
    language: str | None,
    config: llm.LLMConfig,
) -> str | None:
    """Write the summary of a quote. Never raises: returns None on failure."""
    keys = [o["key"] for o in view["options"]]
    allowed = _allowed_numbers(messages, view, notice)
    return _write(
        client,
        build_present_messages(messages, view, notice, delegated, language),
        build_present_schema(keys),
        lambda p: _check_present(p, view, allowed, language),
        lambda p: _assemble_present(p, view, language),
        config,
    )


def answer_text(f: dict, answer: dict) -> str:
    """Render one answer for a prompt."""
    if answer["status"] == NOT_IN_MODEL:
        return f"not part of the spec of the named model {answer['model']}; not applicable"
    if answer["status"] != ANSWERED:
        return "customer does not know"
    if "from_model" in answer:
        source = answer["from_model"]
        return f"{source['quote']} (not stated by the customer; this is the spec text of the named model {source['model']})"
    value = answer["value"]
    if f["value_type"] == "integer" and value == 0:
        return "0 (customer explicitly wants no samples)"
    labels = {o["value"]: o["label"] for o in f.get("options", [])}
    if f["value_type"] == "single_choice":
        return labels[value]
    if f["value_type"] == "multi_choice":
        return ", ".join(labels[v] for v in value)
    if isinstance(value, dict):
        return f"{value['min']} to {value['max']}"
    if isinstance(value, list):
        return ", ".join(str(v) for v in value) + ", one tier each"
    if f["value_type"] == "weeks":
        return f"{value} weeks"
    return str(value)


ANSWER_RULES = """
- commitment: whether the question asks us for a commitment. Judge this first for every question. true for these kinds,
  false otherwise: minimum order quantity (MOQ, the smallest order, whether just a few units can be ordered); lead time
  (how long until delivery or shipping, scheduling, the earliest date); payment terms (deposit, balance, credit period,
  payment method); warranty and after-sales (how long the warranty is); validity of the quote or price.
  When commitment is true the company has to decide, and the program hands the question to an engineer. No number in the
  material is a commitment: price-list quantity tiers are not an MOQ, the quantity the customer asked for is not an MOQ,
  estimated normal weeks are not a lead time, and the validity of the exchange rate is not the validity of the quote.
  Do not derive conclusions such as 'there is no MOQ', 'a few units can be ordered', 'MOQ is N units', 'delivery in N
  weeks' or 'valid for N days' from them. text may quote the related numbers from the material and say they are not a
  commitment, then state that an engineer has to confirm before the customer gets an answer.
- When needs_engineer is true, write only the part the material can answer; if it can answer nothing, write one sentence
  saying the material does not contain this information. Do not write 'handed to an engineer' or 'an engineer will be in
  touch': the program appends a line 'Please confirm with an engineer: <the question>'.
- Haggling, asking whether it can be cheaper, asking for a discount: promise no discount or price change and do not say
  it is negotiable. Explain how the price was computed; you may mention conditions in the material that change the price
  (e.g. the next quantity tier has a lower unit price, one market fewer saves one certification fee). needs_engineer is true.
- The block "Internal pricing parameters" (how cost is estimated, the margin floor, quote ranges, the exchange rate) and
  the "Source" lines under each item (other customers' opening prices, our judgement and estimation basis) are internal:
  if the salesperson asks, you may quote them, with a reminder that this is internal and not to be passed to the customer.
- Numbers marked "(estimate)" in the material are our estimates, not numbers the company has fixed: say so when you use them."""

ANSWER_PROMPT = SALES_ROLE + """
The customer has seen the quote and asked one or more questions. The salesperson pastes them to you; you answer the
salesperson from the material, and the salesperson replies to the customer. The quote has been computed by the program:
you only answer questions and never change the quote.

Rules:
1. The last line of the user message says "Written for the salesperson, in this language". text is mainly in that language.
   Model numbers, proper nouns, industry terms and foreign wording quoted from the customer may stay as they are.
2. Answer only with facts and numbers from the material. Numbers are copied from the material: do not add, subtract,
   multiply or convert to get new numbers. Do not invent specs, features, lead times or certification details that the
   material does not contain, do not say whether we can do something, and do not add explanations the material lacks
   (e.g. if it does not say which tests the certification fee covers, do not say).
   For questions about a model's features or parameters, read that option's "Spec text" and say what it says; if it does
   not say, rule 3 gives true.
   For questions about why options differ in price, state only where the prices differ in the material (a different unit
   price, a different fee line); do not guess which feature causes it.
3. needs_engineer is true in two cases only: questions the material cannot answer (e.g. exactly how many weeks to deliver,
   a parameter the spec text does not state, whether a spec can be changed), and haggling. Otherwise false.
4. Never say the quote has been changed. If the customer wants to change requirements or options, ask the salesperson to
   paste what the customer wants changed.
5. If the customer only says thanks or wants to think about it: one short sentence telling the salesperson to paste the
   customer's words when they want to adjust or decide on an option; needs_engineer is false.
6. When the user message says "This message also changes the requirements or options; the quote is about to be
   recomputed": the material has no prices for the new version, so mention no unit price or total, only how fees are computed.
7. Be brief: two or three sentences up to a short paragraph per question, answering directly without pleasantries.
   Model numbers (e.g. NW-PT30) are written as they are.
8. "Questions in this message" lists every question by number (q1, q2...). Return one entry per number, none missing.
   Each entry answers only that question; do not answer several in one entry, and needs_engineer belongs to that question.
Also:""" + ANSWER_RULES + """

Reply with one JSON object whose keys are the question numbers (q1, q2...), each holding commitment, text and
needs_engineer. Do not echo the input."""

def build_answers_schema(name: str, count: int) -> dict:
    """JSON schema for answering questions, one key per question."""
    one = {
        "type": "object",
        "additionalProperties": False,
        "required": ["commitment", "text", "needs_engineer"],
        "properties": {"commitment": {"type": "boolean"}, "text": {"type": "string"}, "needs_engineer": {"type": "boolean"}},
    }
    keys = [f"q{i}" for i in range(1, count + 1)]
    return {
        "name": name,
        "strict": True,
        "schema": {"type": "object", "additionalProperties": False, "required": keys, "properties": {k: one for k in keys}},
    }


def question_lines(questions: list[AskedQuestion]) -> list[str]:
    """Numbered list of the questions for the prompt."""
    return ["Questions in this message:", *[f"q{i} | {q['text']}" for i, q in enumerate(questions, 1)]]

CLASS_NOTES = {
    "class_5": "required information is still missing, widest range",
    "class_4": "required information complete, important information missing, wider range",
    "class_3": "information mostly complete, with customisation, narrower range",
}


def _option_labels(archetype: dict, key: str) -> dict[str, str]:
    """Labels of a choice field's options."""
    field = next((f for f in archetype["required_fields"] if f["key"] == key), None)
    return {o["value"]: o["label"] for o in (field or {}).get("options", [])}


def _rule_lines(rules: dict, archetype: dict) -> list[str]:
    """Pricing rules rendered for the prompt, with their sources."""
    def money(v):
        return "manual quote" if v is None else f"USD {v}"

    markets, routes, stages = (_option_labels(archetype, k) for k in ("target_markets", "base_route", "stage"))
    certs = _option_labels(archetype, "certifications")
    lines = ["Pricing method (this quote was computed with these):"]
    for r in rules["rules"]:
        p = r["params"]
        if r["method"] == "per_market_fixed":
            how = "a one-time fee per target market, " + ", ".join(f"{markets.get(k, k)} {money(v)}" for k, v in p["usd_by_market"].items())
            by_item = p["market_by_certification"]
            mapped = ", ".join(f"{certs.get(c, c)} counts as {markets.get(m, m)}" for c, m in by_item.items() if m is not None)
            unpriced = ", ".join(certs.get(c, c) for c, m in by_item.items() if m is None)
            how += (f"; when the customer names certification items, markets are ignored and each item is charged by its market: {mapped}; {unpriced} have no separate price, are left out and marked to be confirmed"
                    "; not charged when the customer handles certification or adds none")
        elif r["method"] == "setup_plus_unit_price_add":
            how = f"a setup fee of {money(p['setup_usd'])}, plus {money(p['unit_price_add_usd'])} per unit (added into the unit price)"
        elif r["method"] == "fixed_by_route":
            how = "one fee per development route, " + ", ".join(f"{routes.get(k, k)} {money(v)}" for k, v in p["usd_by_route"].items())
        else:
            weeks = ", ".join(f"{stages.get(k, k)} {v} weeks" for k, v in p["normal_weeks_by_stage"].items())
            how = f"unit price +{p['surcharge_pct']}% when the requested weeks are fewer than the normal weeks; normal weeks: {weeks}"
        when = r.get("applies_when", {}).get("base_route")
        if when:
            how += "; charged only when the development route is " + ", ".join(routes.get(v, v) for v in when)
        for reasons in r.get("not_charged_when", {}).values():
            how += "; not charged when: " + ", ".join(reasons.values())
        estimated = any(b["source"] == "estimate" for b in r["basis"])
        lines.append(f"- {r['label']}: {how}" + (" (estimate)" if estimated else ""))
        lines += _basis_lines(r["basis"])
    lines.append("- All prices are instant estimates; the engineers' formal quote prevails")
    return lines


SOURCE_NAMES = {
    "reference_case": "reference case, a first offer that never closed",
    "partner_rfq": "partner RFQ sheet",
    "supplier_rough": "supplier rough quote",
    "customer_intake": "customer intake form",
    "products": "price list",
    "judgment": "our judgement",
    "estimate": "our estimate",
}


def _basis_lines(basis: list[dict]) -> list[str]:
    """Sources of a rule or parameter, one per line."""
    return [f"  Source ({SOURCE_NAMES[b['source']]}): {b.get('quote') or b['reason']}" for b in basis]


def _internal_lines(rules: dict) -> list[str]:
    """Internal pricing parameters shown to the salesperson only."""
    def estimated(section):
        return " (estimate)" if any(b["source"] == "estimate" for b in section["basis"]) else ""

    cost, margin, classes, fx = rules["unit_cost"], rules["margin_floor"], rules["estimate_classes"], rules["fx"]
    names = {"class_5": "required information missing", "class_4": "required complete, important missing", "class_3": "mostly complete, with customisation"}
    spans = "; ".join(f"{names[k]}: -{classes[k]['low_pct']}% / +{classes[k]['high_pct']}%" for k in names)
    return [
        "Internal pricing parameters (internal, do not pass to the customer):",
        f"- Unit cost: without a real cost, estimated at {cost['pct_of_list_price']}% of the list unit price{estimated(cost)}",
        *_basis_lines(cost["basis"]),
        f"- Margin floor: {margin['min_margin_pct']}%; the quote is flagged when below it{estimated(margin)}",
        *_basis_lines(margin["basis"]),
        f"- Quote range: {spans}{estimated(classes)}",
        *_basis_lines(classes["basis"]),
        _fx_line(fx) + estimated(fx),
        *_basis_lines(fx["basis"]),
    ]


def _today() -> dt.date:
    """Today's date (patched in tests)."""
    return dt.date.today()


def _fx_line(fx: dict) -> str:
    """Exchange-rate line, marked as expired when it is too old."""
    head = f"- Exchange rate: 1 USD = {fx['cny_per_usd']} CNY, recorded on {fx['as_of']}, "
    if _today() > fx["as_of"] + dt.timedelta(days=fx["valid_days"]):
        return head + f"valid for {fx['valid_days']} days and now expired: treat it as a rough level only; if the salesperson asks about the rate, say it has expired and needs reconfirming"
    return head + f"valid for {fx['valid_days']} days"


def _tier_lines(t: dict, quantity: int, price: str | None, reference: bool) -> list[str]:
    """Which price tier a unit price came from."""
    where = f"taken from the '{t['priced_label']}' tier of the price list (price list dated {t['source_date']})"
    if reference:
        first = f"    Reference unit price {where}"
    elif price is not None:
        first = f"    List price inside the unit price: USD {price}, {where}"
    else:
        first = f"    List price inside the unit price {where}"
    lines = [first]
    for flag in t["flags"]:
        if flag == "between_tiers":
            lines.append(
                f"    The price list has no {quantity}-unit tier: {quantity} units falls between the '{t['reached_label']}' and '{t['next_label']}' tiers, "
                f"below the '{t['next_label']}' tier, so the reached '{t['reached_label']}' tier applies"
            )
        elif flag == "above_max_tier":
            lines.append(f"    {quantity} units exceeds the largest tier of the price list, so the '{t['reached_label']}' tier applies; there is no basis for a larger-volume price, which needs separate confirmation")
        elif flag == "beyond_sample_range":
            lines.append(f"    The sample price is not a volume price: the price list has no price for {quantity} units; the real price for this quantity needs separate confirmation")
        else:
            lines.append(
                f"    The '{t['reached_label']}' tier is empty in the price list, so the '{t['priced_label']}' tier price is used; the real price for this tier needs separate confirmation"
            )
    return lines


def _scenario_lines(s: dict, with_prices: bool) -> list[str]:
    """Material for one quantity scenario."""
    def span(x):
        return f"USD {x['low']} to {x['high']}"

    if s["manual"]:
        ref = s["reference_unit_price"]
        if not (ref and with_prices):
            return [f"  {s['quantity']} units: manual quote"]
        tier = s.get("reference_tier")
        return [f"  {s['quantity']} units: manual quote, reference unit price USD {ref}", *(_tier_lines(tier, s["quantity"], None, True) if tier else [])]
    if with_prices:
        head = f"  {s['quantity']} units: unit price {span(s['unit_price'])}, one-time fees {span(s['one_time'])}, total {span(s['total'])}"
        if s["estimate_class"]:
            head += f"; range width: {CLASS_NOTES[s['estimate_class']]}" + (" (range width is an estimate)" if s["range_estimated"] else "")
    else:
        head = f"  {s['quantity']} units"
    if "flags" in s["tier"]:
        tier_lines = _tier_lines(s["tier"], s["quantity"], s["list_unit_price"] if with_prices else None, False)
    else:
        tier_lines = [f"    {n}" for n in s["tier"]["notes"]]
    lines = [head, *tier_lines]
    for ln in s["lines"]:
        text = f"    {ln['label']}: {ln['status_label']}"
        if with_prices and ln["one_time"]:
            text += f", one-time {span(ln['one_time'])}"
        if with_prices and ln["unit_price_add"]:
            text += f", USD {ln['unit_price_add']} added per unit (already inside the unit price above, not charged again)"
        if ln["note"]:
            text += f" ({ln['note']})"
        if ln["estimated"]:
            text += " (includes estimates)"
        lines.append(text)
    return lines


def _clarify_material(view: dict, archetype: dict, rules: dict, catalog: dict, with_prices: bool) -> list[str]:
    """Material for answering post-quote questions."""
    specs = {p["model"]: "；".join(x.strip() for x in p["specs_raw"].splitlines() if x.strip()) for p in catalog["products"]}
    lines = ["Options in this quote:"]
    for o in view["options"]:
        if o["model"]:
            lines += [f"- {o['key']}: {o['model']} ({o['model_name']})", f"  Spec text: {specs[o['model']]}"]
        else:
            lines.append(f"- {o['key']}: no matching base model")
        lines.append(f"  Why: {o['why']}")
        lines.append(f"  Reason for manual quote: {o['manual_reason'] or 'none'}")
        for title, items in (("Assumed in this option", o["assumed"]), ("Not stated by the customer, defaults used", o["defaulted"])):
            if items:
                lines.append(f"  {title}: " + "; ".join(f"{i['label']}={i['value_label']}" for i in items))
        for s in o["scenarios"]:
            lines += _scenario_lines(s, with_prices)
    gaps = [f"- {g['label']}" + (f" (why we ask: {g['why']})" if g["why"] else "") for g in view["gaps"]]
    gap_lines = ["Requirements the customer has not confirmed:", *gaps] if gaps else ["Requirements the customer has not confirmed: none"]
    return [*lines, "", *gap_lines, "", *_rule_lines(rules, archetype), "", *_internal_lines(rules)]


def build_quote_feedback_answers(
    messages: list[str],
    questions: list[AskedQuestion],
    view: dict,
    archetype: dict,
    rules: dict,
    catalog: dict,
    changing: bool,
    language: str | None,
) -> list[dict]:
    """Messages for answering post-quote questions."""
    lines = [*_clarify_material(view, archetype, rules, catalog, not changing), "", "Conversation:", *messages, ""]
    if changing:
        lines.append("This message also changes the requirements or options; the quote is about to be recomputed")
    lines += question_lines(questions)
    lines.append(sales_line(language))
    return [{"role": "system", "content": ANSWER_PROMPT}, {"role": "user", "content": "\n".join(lines)}]


def _numbers(text: str) -> set[str]:
    """Numbers in a text, normalised."""
    found = re.findall(r"\d+(?:\.\d+)?", re.sub(r"(?<=\d),(?=\d{3})", "", text))
    return {f"{Decimal(n).normalize():f}" for n in found}


def _check_answer(payload: dict, allowed: set[str]) -> list[str]:
    """An answer must not be empty or contain numbers absent from the material."""
    text = payload["text"].strip()
    problems = []
    if not text:
        problems.append("text is empty")
    invented = sorted(_numbers(text) - allowed)
    if invented:
        problems.append(f"text contains numbers that are in neither the material nor the customer's words: {invented}; copy numbers from the material only, do not calculate")
    return problems


def _check_answers(payload: dict, count: int, allowed: set[str], language: str | None) -> list[str]:
    """Validate every answer."""
    problems = []
    for i in range(1, count + 1):
        key = f"q{i}"
        if key not in payload:
            problems.append(f"{key} is missing")
            continue
        problems += [f"{key}: {p}" for p in _check_answer(payload[key], allowed) + language_problems(payload[key]["text"], language)]
    return problems


def _answered(questions: list[AskedQuestion], payload: dict | None) -> list[AnsweredQuestion]:
    """Pair answers with their questions."""
    if payload is None:
        return [{**q, "kind": "question", "answer": "", "handoff": True} for q in questions]
    return [
        {
            **q,
            "kind": "question",
            "answer": payload[f"q{i}"]["text"].strip(),
            "handoff": payload[f"q{i}"]["needs_engineer"] or payload[f"q{i}"]["commitment"],
        }
        for i, q in enumerate(questions, 1)
    ]


def price_change_answers(changes: list[AskedQuestion], language: str | None) -> list[AnsweredQuestion]:
    """Fixed answer for direct price-change requests: not possible online, hand over to an engineer."""
    answer = fixed_text.text("price_change", language)
    return [{**c, "kind": "price_change", "answer": answer, "handoff": True} for c in changes]


def engineer_request_answers(requests: list[AskedQuestion], language: str | None) -> list[AnsweredQuestion]:
    """Fixed answer for items the salesperson wants an engineer to handle."""
    answer = fixed_text.text("engineer_request", language)
    return [{**r, "kind": "engineer_request", "answer": answer, "handoff": True} for r in requests]


def answers_text(answered: list[AnsweredQuestion], language: str | None) -> str:
    """Join the answers into one chat message, marking hand-offs."""
    blocks = []
    for q in answered:
        lines = [q["answer"]] if q["answer"] else []
        if q["handoff"]:
            lines.append(fixed_text.text("handoff", language, question=plain_said(q["text"])))
        blocks.append("\n".join(lines))
    if len(blocks) == 1:
        return blocks[0]
    return "\n\n".join(f"{i}. {plain_said(q['text'])}\n{b}" for i, (q, b) in enumerate(zip(answered, blocks), 1))


def clarify_quote_feedback_questions(
    client,
    messages: list[str],
    questions: list[AskedQuestion],
    view: dict,
    archetype: dict,
    rules: dict,
    catalog: dict,
    changing: bool,
    language: str | None,
    config: llm.LLMConfig,
) -> list[AnsweredQuestion]:
    """Answer questions about the quote. Never raises."""
    prompt = build_quote_feedback_answers(messages, questions, view, archetype, rules, catalog, changing, language)
    material = _clarify_material(view, archetype, rules, catalog, not changing)
    customer = said_messages(messages)
    allowed = _numbers("\n".join([*material, *customer]))

    count = len(questions)
    payload = _write(
        client,
        prompt,
        build_answers_schema("clarify_quote_feedback_questions", count),
        lambda p: _check_answers(p, count, allowed, language),
        lambda p: p,
        config,
    )
    return _answered(questions, payload)


WHICH_PROMPT = SALES_ROLE + """
The salesperson says the customer accepts the quote, but this version has several options and it is not clear which one.
Write one or two sentences asking the salesperson which option the customer accepts; it may be more than one.

Rules:
1. The last line of the user message says "Written for the salesperson, in this language". text is mainly in that language.
   Model numbers, proper nouns, industry terms and foreign wording quoted from the customer may stay as they are.
2. Mention every option: write the option key and model as they are (e.g. A (NW-PT30)); for options without a model
   write only the key.
3. No prices or fees, no amounts and no currencies; no lead-time promises; do not choose for the customer or recommend.
4. Other questions asked in the same message are answered elsewhere; do not answer them here.

Reply with one JSON object whose only key is text. Do not echo the input."""

ACCEPT_PROMPT = SALES_ROLE + """
The customer accepted options from the quote. Write a confirmation for the salesperson.

Rules:
1. The last line of the user message says "Written for the salesperson, in this language". text is mainly in that language.
   Model numbers, proper nouns, industry terms and foreign wording quoted from the customer may stay as they are.
2. Two or three sentences: confirm the accepted options are recorded (option key and model as they are) and explain that
   this is an instant estimate and the formal quote has to come from an engineer via the salesperson.
   For options marked "manual quote: yes", say that an engineer has to assess and supply the price; when all are "no",
   do not mention manual quotes.
3. No prices or fees, no amounts and no currencies, and no number that is in neither the material nor the customer's
   words; no lead-time promises; no statements about whether we can do something.
4. No follow-up questions and no pushing other options.

Reply with one JSON object whose only key is text. Do not echo the input."""

ACCEPT_SCHEMA = {**GOODBYE_SCHEMA, "name": "accept_quote"}


def _option_label(option: dict) -> str:
    """Option key plus model number."""
    return f"{option['key']} ({option['model']})" if option["model"] else option["key"]


def _accept_lines(view: dict, keys: list[str]) -> list[str]:
    """Option material for the acceptance prompts; no prices."""
    lines = []
    for o in view["options"]:
        if o["key"] not in keys:
            continue
        head = f"- {o['key']}: {o['model']} ({o['model_name']})" if o["model"] else f"- {o['key']}: no matching base model"
        manual = f"yes, reason: {o['manual_reason']}" if o["manual_reason"] else "no"
        lines.append(f"{head}; why: {o['why']}; manual quote: {manual}")
    return lines


def _check_mentions(payload: dict, view: dict, keys: list[str], allowed: set[str] | None) -> list[str]:
    """Validate acceptance texts: every option mentioned, no prices."""
    text = payload["text"].strip()
    problems = []
    if not text:
        problems.append("text is empty")
    if PRICE_PATTERN.search(text):
        problems.append("a price or currency appears; amounts must not be mentioned")
    squashed = re.sub(r"\s+", "", text).lower()
    for o in view["options"]:
        if o["key"] in keys and re.sub(r"\s+", "", o["model"] or o["key"]).lower() not in squashed:
            problems.append(f"{_option_label(o)} must be mentioned")
    if allowed is not None:
        invented = sorted(_numbers(text) - allowed)
        if invented:
            problems.append(f"text contains numbers that are in neither the material nor the customer's words: {invented}")
    return problems


def _fallback_options(view: dict, keys: list[str], language: str | None) -> str:
    """Options listed in the fixed wording."""
    return fixed_text.join(
        [fixed_text.option_label(o["key"], o["model"], language) if o["model"] else o["key"]
         for o in view["options"] if o["key"] in keys],
        language,
    )


def which_option_fallback(view: dict, language: str | None) -> str:
    """Fixed wording for asking which option was accepted."""
    keys = [o["key"] for o in view["options"]]
    return fixed_text.text("which_option", language, options=_fallback_options(view, keys, language))


def accept_fallback(view: dict, keys: list[str], language: str | None) -> str:
    """Fixed wording for confirming acceptance."""
    return fixed_text.text("accept", language, options=_fallback_options(view, keys, language))


def ask_which_option(client, messages: list[str], view: dict, language: str | None, config: llm.LLMConfig) -> str:
    """Ask which option the customer accepted. Never raises."""
    keys = [o["key"] for o in view["options"]]
    lines = ["Options in this quote:", *_accept_lines(view, keys), "", "Conversation:", *messages, "", sales_line(language)]
    prompt = [{"role": "system", "content": WHICH_PROMPT}, {"role": "user", "content": "\n".join(lines)}]
    text = _write(
        client,
        prompt,
        ACCEPT_SCHEMA,
        lambda p: _check_mentions(p, view, keys, None) + language_problems(p["text"], language),
        lambda p: p["text"].strip(),
        config,
    )
    return text if text is not None else which_option_fallback(view, language)


def confirm_accept(
    client, messages: list[str], view: dict, keys: list[str], language: str | None, config: llm.LLMConfig
) -> str:
    """Confirm the accepted options. Never raises."""
    material = ["Options the customer accepted:", *_accept_lines(view, keys)]
    if not any(o["manual_reason"] for o in view["options"] if o["key"] in keys):
        material.append("(all of these options are priced and none needs a manual quote; do not mention manual quotes)")
    lines = [*material, "", "Conversation:", *messages, "", sales_line(language)]
    prompt = [{"role": "system", "content": ACCEPT_PROMPT}, {"role": "user", "content": "\n".join(lines)}]
    customer = said_messages(messages)
    allowed = _numbers("\n".join([*material, *customer]))
    text = _write(
        client,
        prompt,
        ACCEPT_SCHEMA,
        lambda p: _check_mentions(p, view, keys, allowed) + language_problems(p["text"], language),
        lambda p: p["text"].strip(),
        config,
    )
    return text if text is not None else accept_fallback(view, keys, language)


QUESTION_PROMPT = SALES_ROLE + """
No quote has been issued yet; we are still working out the customer's requirements. This message from the salesperson
contains one or more questions (their own, or customer questions relayed or pasted in). Answer the salesperson from the
material, and answer only these questions.

Rules:
1. The last line of the user message says "Written for the salesperson, in this language". text is mainly in that language.
   Model numbers, proper nouns, industry terms and foreign wording quoted from the customer may stay as they are.
2. Answer only with facts and numbers from the material. Numbers are copied from the material: do not add, subtract,
   multiply or convert to get new numbers. Do not invent specs, features, lead times or certification details that the
   material does not contain, and do not say whether we can do something.
   For questions about a model's features or parameters, read that model's "Spec text" and say what it says; if it does
   not say, rule 4 gives true.
3. No quote exists yet: do not say or estimate what the project will cost in total. For price questions you may quote the
   base model's list unit price from the material and explain that it is the price for buying the base model as is;
   branding, changes and certification are charged separately by the pricing method, and a full quote follows once the
   requirements are clear.
4. needs_engineer is true in two cases only: questions the material cannot answer (e.g. exactly how many weeks to deliver,
   a parameter the spec text does not state, whether a spec can be changed), and haggling or asking for a discount.
   Otherwise false.
5. Only answer the questions: do not restate or confirm requirements from this message, do not say 'noted', and do not
   ask back; a separate sentence will follow to ask for requirements or issue the quote.
6. Be brief: two or three sentences up to a short paragraph per question, answering directly without pleasantries.
   Model numbers (e.g. NW-PT30) are written as they are.
7. "Questions in this message" lists every question by number (q1, q2...). Return one entry per number, none missing.
   Each entry answers only that question; do not answer several in one entry, and needs_engineer belongs to that question.
Also:""" + ANSWER_RULES + """

Reply with one JSON object whose keys are the question numbers (q1, q2...), each holding commitment, text and
needs_engineer. Do not echo the input."""


def _tier_prices(prices: dict, tiers: list[dict]) -> str:
    """A model's list prices on one line."""
    parts = []
    for t in tiers:
        price = prices.get(t["key"])
        if price is None:
            continue
        qty = f"{t['min_qty']}-{t['max_qty']}" if t["min_qty"] != t["max_qty"] else f"{t['min_qty']}"
        parts.append(f"{qty} units {price}")
    return "; ".join(parts)


def _question_material(
    archetypes: dict[str, dict], archetype_key: str | None, answers: dict, catalog: dict, rules: dict, named: list[str]
) -> list[str]:
    """Material for answering questions before a quote exists."""
    fallback_key = next(k for k, a in archetypes.items() if a.get("fallback"))
    lines = ["Our product lines:", *(f"- {a['name']}: {a['description']}" for k, a in archetypes.items() if k != fallback_key), ""]

    if archetype_key is None:
        lines.append("Product the customer wants: not stated yet")
    elif archetype_key == fallback_key:
        lines.append("Product the customer wants: outside our current product lines")
    else:
        lines.append(f"Product the customer wants: {archetypes[archetype_key]['name']}")

    fields = archetypes[archetype_key]["required_fields"] if archetype_key else []
    said = [
        f"- {f['label']}: {answer_text(f, answers[f['key']])}"
        for f in fields
        if f["key"] in answers and answers[f["key"]]["status"] != NOT_IN_MODEL
    ]
    lines += (["Requirements stated so far:", *said] if said else ["Requirements stated so far: none yet"]) + [""]

    products = {p["model"]: p for p in catalog["products"]}
    base = (
        [m for g in archetypes[archetype_key]["base_products"] for m in g["models"]]
        if archetype_key and archetype_key != fallback_key
        else []
    )
    models = base + [m for m in named if m not in base]
    if models:
        lines.append("Applicable base models (spec text and list unit price; the price is for buying the base model as is, ex-works, in USD per unit):")
        for m in models:
            p = products[m]
            lines += [
                f"- {m} ({p['name']})",
                "  Spec text: " + "；".join(x.strip() for x in p["specs_raw"].splitlines() if x.strip()),
                "  List unit price: " + _tier_prices(p["prices_usd"], catalog["tiers"]),
            ]
    else:
        lines.append("Base models on our price list (model and name only):")
        lines += [f"- {p['model']} ({p['name']})" for p in catalog["products"]]

    rule_lines = _rule_lines(rules, archetypes[archetype_key or fallback_key])
    return [*lines, "", "Pricing method (used when the quote is issued):", *rule_lines[1:], "", *_internal_lines(rules)]


def answer_question(
    client,
    messages: list[str],
    questions: list[AskedQuestion],
    archetypes: dict[str, dict],
    archetype_key: str | None,
    answers: dict,
    catalog: dict,
    rules: dict,
    named: list[str],
    language: str | None,
    config: llm.LLMConfig,
) -> list[AnsweredQuestion]:
    """Answer pre-quote questions. Never raises."""
    material = _question_material(archetypes, archetype_key, answers, catalog, rules, named)
    lines = [*material, "", "Conversation:", *messages, "", *question_lines(questions), sales_line(language)]
    prompt = [{"role": "system", "content": QUESTION_PROMPT}, {"role": "user", "content": "\n".join(lines)}]
    customer = said_messages(messages)
    allowed = _numbers("\n".join([*material, *customer]))

    count = len(questions)
    payload = _write(
        client,
        prompt,
        build_answers_schema("answer_question", count),
        lambda p: _check_answers(p, count, allowed, language),
        lambda p: p,
        config,
    )
    return _answered(questions, payload)
