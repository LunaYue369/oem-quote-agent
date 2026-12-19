"""When the customer names a base model, fill the spec-related requirement fields from that
model's spec text instead of asking the customer for them.
"""

import json

from intake.answers import ANSWERED, NOT_IN_MODEL
from quote_graph import llm
from quote_graph.analyze import _evidence_parts, _field_line, _squash, _value_schema

SYSTEM_PROMPT = """You are organising a customer inquiry for a company that builds AI hardware on an ODM/OEM basis.
The customer named one of the standard models on our price list. You get that model's spec text and the spec-related items
of the requirement list. For each item decide whether the spec text covers it, and what it says.

Rules:
1. Use only the "spec text". Do not infer or fill in from general knowledge: if no sentence of the spec text covers
   an item, it is not_written.
2. Each item gets a status:
   written       one or more sentences of the spec text are about this item
   not_written   the spec text does not cover it; or it is a single-choice item and the text matches none of the options
3. evidence is the sentence of the spec text about this item, copied verbatim as a whole "label: value" line.
   An empty string for not_written.
   When the item is covered on several lines, copy one span per line and separate the spans with "；"; do not add words
   to join them. A sentence that the spec text wraps over two lines is copied as it is.
4. value:
   single choice   for written, the value of the option closest to the spec text; for not_written, null
   text            always null; we use the evidence directly
5. Copy only what is about the item. E.g. for battery life copy only the working-time line, not charging time or battery
   capacity; for enclosure material and colour copy only that line, not size and weight.

Reply with one JSON object whose keys are exactly the keys of the items given. Do not echo the input."""


def spec_keys(archetype: dict) -> tuple[list[str], list[str]]:
    """Spec-related required fields, split into those read from the spec text and those that are not."""
    fields = [f for f in archetype["required_fields"] if f.get("spec_check")]
    return [f["key"] for f in fields if not f.get("part_check")], [f["key"] for f in fields if f.get("part_check")]


def build_schema(fields: list[dict]) -> dict:
    """JSON schema: status / value / evidence for every field to read."""
    props = {
        f["key"]: {
            "type": "object",
            "additionalProperties": False,
            "required": ["status", "value", "evidence"],
            "properties": {
                "status": {"type": "string", "enum": ["written", "not_written"]},
                "value": _value_schema(f),
                "evidence": {"type": "string"},
            },
        }
        for f in fields
    }
    return {
        "name": "read_model_spec",
        "strict": True,
        "schema": {"type": "object", "additionalProperties": False, "required": list(props), "properties": props},
    }


def build_messages(fields: list[dict], product: dict) -> list[dict]:
    """Build the system and user messages."""
    lines = [
        f"Base model: {product['model']} ({product['name']})",
        "",
        "Spec text:",
        product["specs_raw"],
        "",
        "Items to judge:",
        *(_field_line(f) for f in fields),
    ]
    return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": "\n".join(lines)}]


def _problems(payload: dict, fields: list[dict], product: dict) -> list[str]:
    """Validate the model reply against the spec text."""
    specs = _squash(product["specs_raw"])
    problems = []
    for f in fields:
        key, item = f["key"], payload[f["key"]]
        if item["status"] != "written":
            continue
        if not _squash(item["evidence"]):
            problems.append(f"{key} is marked written, so evidence must not be empty")
            continue
        missing = [p for p in _evidence_parts(item["evidence"], product["specs_raw"]) if _squash(p) not in specs]
        if missing:
            problems.append(f"evidence for {key} '{missing[0]}' is not in the spec text of {product['model']}; copy it verbatim")
            continue
        if f["value_type"] != "text" and item["value"] is None:
            problems.append(f"{key} is marked written, so value must be one of the options; if none matches, mark it not_written")
    return problems


def read_model_spec(client, archetype: dict, product: dict, config: llm.LLMConfig) -> dict | None:
    """Read spec fields from a base model's spec text. Never raises: returns None on failure."""
    readable, unread = spec_keys(archetype)
    if not readable and not unread:
        return {}
    by_key = {f["key"]: f for f in archetype["required_fields"]}
    fields = [by_key[k] for k in readable]
    model = product["model"]
    result = {k: {"status": NOT_IN_MODEL, "model": model} for k in unread}
    if not fields:
        return result

    prompt = build_messages(fields, product)
    schema = build_schema(fields)
    try:
        payload = llm.call_json(client, prompt, schema, config)
        problems = _problems(payload, fields, product)
        if problems:
            retry = [
                *prompt,
                {"role": "assistant", "content": json.dumps(payload, ensure_ascii=False)},
                {"role": "user", "content": "The reply above has these problems. Answer again in full:\n" + "\n".join(f"- {p}" for p in problems)},
            ]
            payload = llm.call_json(client, retry, schema, config)
            problems = _problems(payload, fields, product)
    except llm.LLMCallFailed as err:
        problems = [str(err)]
    if problems:
        print(f"[model_spec] could not read the spec of {model}; these items stay unanswered: " + "; ".join(problems))
        return None

    for f in fields:
        item = payload[f["key"]]
        if item["status"] != "written":
            result[f["key"]] = {"status": NOT_IN_MODEL, "model": model}
            continue
        quote = " ".join(item["evidence"].split())
        value = quote if f["value_type"] == "text" else item["value"]
        result[f["key"]] = {"status": ANSWERED, "value": value, "from_model": {"model": model, "quote": quote}}
    return {k: result[k] for k in by_key if k in result}
