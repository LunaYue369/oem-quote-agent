"""Read the customer's latest message against the archetype's required fields and produce answers:
build the prompt, call the model, validate what comes back.

Every answer must cite evidence that literally appears in the message; anything else is dropped.
"""

import datetime as dt
import json
import re

from intake.answers import UNKNOWN, ANSWERED, SAID_BY_CUSTOMER, _check_value
from intake.timeline import weeks_from_said
from quote_graph import llm, named
from quote_graph.prompt_parts import SALES_FIRST, SPEAKERS_NOTE
from quote_graph.state import CUSTOMER_PREFIX, turn_columns

SYSTEM_PROMPT = """You are organising a customer inquiry for a company that builds AI hardware on an ODM/OEM basis.
You get the requirement list (required fields) of this product archetype and the conversation.
Decide what "the turn to analyse" says about each item of the list.
""" + SPEAKERS_NOTE + """

Rules:
1. Analyse only "the turn to analyse". Earlier conversation is context only, e.g. to resolve "the first one" or "same as before".
   Do not repeat answers that already exist unless this message changes them.
2. Each item gets a status:
   answered       the message clearly gives an answer. A value the salesperson sets on the customer's behalf in "Sales: " counts
                  (e.g. 'the customer gave no lead time, use 8 weeks' -> lead time answered, 8 weeks).
                  Haggling, discounts and changing a fee ('10% off the unit price', 'quote tooling at 8000') are not
                  requirements: the related items are not_mentioned
   unknown        the message clearly says they do not know, have not decided, do not mind or want our recommendation,
                  or it rejects an earlier answer without giving a new one
   not_mentioned  the message does not touch the item, or what it says matches none of the options
3. Do not infer, do not choose for the customer, do not calculate. Anything neither "Customer: " nor "Sales: " said is not_mentioned.
   A blanket 'you decide the rest' or 'just give me a ballpark' that is not about a specific item leaves those items
   not_mentioned, not unknown (another step handles such messages). Only an item they specifically say they do not know
   or leave to us is unknown.
4. evidence is the span of the message supporting your judgement, copied verbatim. An empty string for not_mentioned.
   When the support is spread over several places (e.g. component part numbers on separate lines), copy one span per place
   and separate the spans with "；". Every span must be verbatim: do not add words to join them and do not skip words
   to splice two places together.
5. When status is not answered, value is null. When answered, fill value by the item's type:
   single choice   the option's value, not its description
   multi choice    a list of option values
   integer         an integer
   quantity        fill exactly one of three forms and leave the others null:
                   one number -> exact;
                   a range (e.g. 500 to 1000 units) -> min and max;
                   several quantities to be quoted separately (e.g. 'quote 100, 500 and 2000 units') -> tiers, including
                   tiers marked as indicative. A customer who has not fixed the order quantity but asks for these tiers
                   is tiers, not unknown
   time            copy only the number and unit the customer gave; do not convert to weeks yourself:
                   'within ...' (three months, 6 weeks, 45 days): kind duration, amount the number, unit day / week / month,
                   everything else null
                   'by ...' (end of November, 15 January next year): kind date, year only if the customer gave one, month,
                   day only if the customer gave one, part start / mid / end (null if not said), amount and unit null
   text            copy the customer's words
6. "Base models named in this message" are complete devices on our price list that the customer wants to buy or use as a
   reference. They are not the answer to any item. E.g. pt30 is a complete tracker, not a GNSS module part number: for
   'we want pt30' the positioning requirement is not_mentioned. Naming a model does not state the development route either:
   base_route is not_mentioned.
7. Questions to us are not answers. Items touched only in "What the customer asks us in this message" are not_mentioned.
   E.g. 'does PT30 use LTE-M' leaves connectivity not_mentioned; '500 units, how long does certification take' only asks
   about certification, so quantity is answered as usual.
8. """ + SALES_FIRST + """
   E.g. customer 'I need 1000 units', sales 'quote 500 units first' -> quantity 500, evidence '500 units';
   customer 'need 1000 units', sales 'shall we set it to 100 units? what do you think?' -> quantity 1000, evidence '1000 units'.

Reply with one JSON object whose keys are exactly the keys of the list. Do not echo the input."""

WHOLE_NOTE = (
    "(The archetype was only settled or switched in this turn. Below is everything \"Customer: \" and \"Sales: \" have said so far, "
    "in order; analyse every line. "
    "When an item is stated differently at different times, the later statement wins and evidence is copied from it. "
    "Items already in \"Existing answers\" that these lines do not change need not be repeated.)"
)

TIME_UNITS = ["day", "week", "month"]
TIME_PARTS = ["start", "mid", "end"]

TYPE_WORDS = {
    "single_choice": "single choice",
    "multi_choice": "multi choice",
    "integer": "integer",
    "integer_or_range": "quantity",
    "weeks": "time",
    "text": "text",
}


def _nullable(schema: dict) -> dict:
    """Allow null in a JSON schema fragment."""
    out = {**schema, "type": [schema["type"], "null"]}
    if "enum" in schema:
        out["enum"] = [*schema["enum"], None]
    return out


def _value_schema(field: dict) -> dict:
    """JSON schema for one field's value, by value_type."""
    vt = field["value_type"]
    options = [o["value"] for o in field.get("options", [])]
    if vt == "single_choice":
        return _nullable({"type": "string", "enum": options})
    if vt == "multi_choice":
        return _nullable({"type": "array", "items": {"type": "string", "enum": options}})
    if vt == "integer":
        return _nullable({"type": "integer"})
    if vt == "integer_or_range":
        return _nullable({
            "type": "object",
            "additionalProperties": False,
            "required": ["exact", "min", "max", "tiers"],
            "properties": {
                **{k: _nullable({"type": "integer"}) for k in ("exact", "min", "max")},
                "tiers": _nullable({"type": "array", "items": {"type": "integer"}}),
            },
        })
    if vt == "weeks":
        return _nullable({
            "type": "object",
            "additionalProperties": False,
            "required": ["kind", "amount", "unit", "year", "month", "day", "part"],
            "properties": {
                "kind": {"type": "string", "enum": ["duration", "date"]},
                "amount": _nullable({"type": "number"}),
                "unit": _nullable({"type": "string", "enum": TIME_UNITS}),
                "year": _nullable({"type": "integer"}),
                "month": _nullable({"type": "integer"}),
                "day": _nullable({"type": "integer"}),
                "part": _nullable({"type": "string", "enum": TIME_PARTS}),
            },
        })
    if vt == "text":
        return _nullable({"type": "string"})
    raise ValueError(f"unknown value_type for {field['key']}: {vt}")


def build_schema(archetype: dict) -> dict:
    """JSON schema for the model reply: status / value / evidence for every required field."""
    props = {}
    for f in archetype["required_fields"]:
        props[f["key"]] = {
            "type": "object",
            "additionalProperties": False,
            "required": ["status", "value", "evidence"],
            "properties": {
                "status": {"type": "string", "enum": ["answered", "unknown", "not_mentioned"]},
                "value": _value_schema(f),
                "evidence": {"type": "string"},
            },
        }
    return {
        "name": "read_answers",
        "strict": True,
        "schema": {"type": "object", "additionalProperties": False, "required": list(props), "properties": props},
    }


def _field_line(field: dict) -> str:
    """One required field rendered as prompt lines."""
    line = f"- {field['key']} ({field['label']}, {TYPE_WORDS[field['value_type']]})"
    options = field.get("options", [])
    if options:
        line += " options: " + "; ".join(f"{o['value']}={o['label']}" for o in options)
    if field.get("why"):
        line += f"\n  Why we ask: {field['why']}"
    return line


def build_messages(
    messages: list[str], message: str, whole: bool, archetype: dict, answers: dict, asked: list[str], questions: list[str]
) -> list[dict]:
    """Build the system and user messages."""
    labels = {f["key"]: f["label"] for f in archetype["required_fields"]}
    asked_text = ", ".join(f"{k} ({labels[k]})" for k in asked) or "none"
    named_text = ", ".join(f"{m} ({name})" for m, name, _ in named.mentions(message)) or "none"
    lines = [
        f"Archetype: {archetype['name']}",
        "",
        "Requirement list:",
        *(_field_line(f) for f in archetype["required_fields"]),
        "",
        f"Existing answers: {json.dumps(answers, ensure_ascii=False)}",
        "",
        f"Asked last round: {asked_text}",
        "",
        f"Base models named in this message: {named_text}",
        "",
        "Conversation:",
        *messages,
        "",
        f"The turn to analyse: {WHOLE_NOTE + chr(10) if whole else ''}{message}",
        "",
        f"What the customer asks us in this message: {'; '.join(questions) or 'none'}",
    ]
    return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": "\n".join(lines)}]


def _squash(text: str) -> str:
    """Lowercase and strip all whitespace, for evidence matching."""
    return re.sub(r"\s+", "", text).lower()


EVIDENCE_GAP = re.compile(r"[;；\n]|\.{3,}|…+")


def _evidence_parts(evidence: str, message: str) -> list[str]:
    """Split the model's evidence into the pieces that are checked one by one."""
    if _squash(evidence) in _squash(message):
        return [evidence]
    parts = [p.strip() for p in EVIDENCE_GAP.split(evidence) if _squash(p)]
    return parts or [evidence]


def _to_answer(field: dict, item: dict, message: str, questions: list[str], today: dt.date) -> tuple[dict | None, str | None]:
    """Convert the model's reply for one field into an Answer, rejecting unsupported evidence."""
    key, status = field["key"], item["status"]
    if status == "not_mentioned":
        return None, None

    if not _squash(item["evidence"]):
        return None, f"{key} is {status} but evidence is empty; copy the words from this message"
    parts = _evidence_parts(item["evidence"], message)
    missing = [p for p in parts if _squash(p) not in _squash(message)]
    if len(parts) == 1 and missing:
        return None, f"evidence for {key} '{item['evidence']}' is not in this message; copy it verbatim"
    if missing:
        return None, f"the span '{missing[0]}' in the evidence for {key} is not in this message; copy every span verbatim"

    outside = _squash(message)
    for q in questions:
        outside = outside.replace(_squash(q), "")
    if questions and not any(_squash(p) in outside for p in parts):
        return None, None
    if status == UNKNOWN:
        customer = "".join(_squash(text) for speaker, text in turn_columns(message) if speaker == "customer")
        if any(_squash(p) in customer for p in parts):
            return {"status": UNKNOWN, "said_by": SAID_BY_CUSTOMER}, None
        return {"status": UNKNOWN}, None

    vt, value = field["value_type"], item["value"]
    if vt == "integer_or_range":
        if value is None:
            return None, f"{key} is answered, so value must not be null"
        exact, lo, hi, tiers = value["exact"], value["min"], value["max"], value["tiers"]
        tiers = tiers or None
        if exact is not None and lo is None and hi is None and tiers is None:
            value = exact
        elif exact is None and lo is not None and hi is not None and tiers is None:
            value = lo if lo == hi else {"min": lo, "max": hi}
        elif exact is None and lo is None and hi is None and tiers is not None:
            value = sorted(set(tiers))
            if len(value) == 1:
                value = value[0]
        else:
            return None, f"{key}: one number goes in exact, a range in min and max, tiers in tiers; fill exactly one form"
    elif vt == "weeks":
        if value is None:
            return None, f"{key} is answered, so value must not be null"
        weeks = weeks_from_said(value, today)
        if weeks is None:
            return {"status": UNKNOWN}, None
        value = weeks

    problem = _check_value(field, value)
    if problem:
        return None, problem
    return {"status": ANSWERED, "value": value}, None


def _convert(archetype: dict, payload: dict, message: str, questions: list[str], today: dt.date) -> tuple[dict, dict[str, str]]:
    """Convert the whole model reply into answers."""
    answers, problems = {}, {}
    for f in archetype["required_fields"]:
        ans, problem = _to_answer(f, payload[f["key"]], message, questions, today)
        if problem:
            problems[f["key"]] = problem
        elif ans is not None:
            answers[f["key"]] = ans
    return answers, problems


ALSO_DECLINED_PROMPT = """You are organising a customer inquiry for a company that builds AI hardware on an ODM/OEM basis.
Customers sometimes state outright that there are items they do not have yet, have not decided or do not know.
What the previous step already recorded is listed under "Already recorded" and may be "none".
Customers often list several such items in one sentence, e.g. 'no fixed target price, confirmed order, sample quantity
or delivery date' covers four items; the previous step sometimes records only one or two of them, sometimes none.
For each of the "Items to check" decide which stance the customer's words take on it:
   undecided      the customer clearly says this item is not decided, not available or unknown to them
                  (e.g. 'no fixed delivery date', 'sample quantity not yet determined')
   decided        the customer states something definite about the item, including that they do not want it, will not
                  change it, keep the standard one or use the stock version (e.g. 'no chip or feature changes',
                  'standard packaging', 'no additional country certifications for now', 'no cellular requirement').
                  These are decisions, not undecided
   not_mentioned  the customer does not mention the item, only says 'you decide the rest', or is asking us

Rules:
1. Use only "The customer's words". Only an explicit 'not decided / not available / do not know' about the item is undecided;
   when unsure it is not undecided.
2. 'Do not want', 'no change', 'keep the base model' is decided, not undecided. A blanket 'keep the base model, no changes'
   does not mean form factor, water resistance, positioning or battery life are undecided: items not mentioned individually are
   not_mentioned.
3. For undecided, evidence is the verbatim span supporting your judgement; an empty string for the other two.
   The evidence must contain a word that points at this item (e.g. 'delivery date' for lead time) and a word carrying the
   'not decided / none / unknown' meaning. If no such span exists, it is not undecided.
4. Saying something else is missing does not make this item missing. E.g. 'no confirmed order' is about the order, not
   about target countries or who handles certification; if the customer never mentions where it will be sold, target
   markets is not_mentioned.

Reply with one JSON object whose keys are exactly the keys of the "Items to check"."""


def _also_declined(
    client, archetype: dict, messages: list[str], message: str, questions: list[str], answers: dict, result: dict, payload: dict,
    config: llm.LLMConfig,
) -> dict:
    """One extra model call: when some item was recorded as 'customer has none', check whether other items were declined too."""
    fields = {f["key"]: f for f in archetype["required_fields"]}
    current = [text for speaker, text in turn_columns(message) if speaker == "customer"]
    noted = [k for k, v in result.items() if v.get("said_by") == SAID_BY_CUSTOMER]
    this_turn = _squash("\n".join(current))
    hinted = [
        k for k in fields
        if payload[k]["status"] == "not_mentioned" and _squash(payload[k]["evidence"])
        and any(_squash(p) in this_turn for p in _evidence_parts(payload[k]["evidence"], "\n".join(current)))
    ]
    if not noted and not hinted:
        return {}
    todo = [
        k for k in fields
        if fields[k]["criticality"] != "blocking"
        and result.get(k, {}).get("status") != ANSWERED and k not in noted
        and answers.get(k, {}).get("status") != ANSWERED and answers.get(k, {}).get("said_by") != SAID_BY_CUSTOMER
    ]
    earlier = [m.removeprefix(CUSTOMER_PREFIX) for m in messages if m.startswith(CUSTOMER_PREFIX)]
    said = "\n".join(dict.fromkeys(t.strip() for t in [*earlier, *current] if t.strip()))
    if not todo or not said:
        return {}
    lines = [
        "Items to check:",
        *(_field_line(fields[k]) for k in todo),
        "",
        "Already recorded (customer said none, undecided or unknown):",
        *([f"- {k} ({fields[k]['label']}), based on '{payload[k]['evidence']}'" for k in noted] or ["none"]),
        "",
        "The customer's words:",
        said,
    ]
    one = {
        "type": "object",
        "additionalProperties": False,
        "required": ["stance", "evidence"],
        "properties": {"stance": {"type": "string", "enum": ["undecided", "decided", "not_mentioned"]}, "evidence": {"type": "string"}},
    }
    schema = {
        "name": "also_declined",
        "strict": True,
        "schema": {"type": "object", "additionalProperties": False, "required": todo, "properties": {k: one for k in todo}},
    }
    prompt = [{"role": "system", "content": ALSO_DECLINED_PROMPT}, {"role": "user", "content": "\n".join(lines)}]
    try:
        reply = llm.call_json(client, prompt, schema, config)
    except llm.LLMCallFailed as err:
        print(f"[analyze] the second pass over declined items failed, keeping the first result: {err}")
        return {}
    customer = _squash(said)
    outside = customer
    for q in questions:
        outside = outside.replace(_squash(q), "")
    more = {}
    for k in todo:
        item = reply[k]
        if item["stance"] != "undecided" or not _squash(item["evidence"]):
            continue
        parts = _evidence_parts(item["evidence"], said)
        if all(_squash(p) in customer for p in parts) and any(_squash(p) in outside for p in parts):
            more[k] = {"status": UNKNOWN, "said_by": SAID_BY_CUSTOMER}
    if more:
        print("[analyze] second pass, also declined by the customer: " + ", ".join(more))
    return more


def read_answers(
    client,
    messages: list[str],
    message: str,
    whole: bool,
    archetype: dict,
    answers: dict,
    asked: list[str],
    questions: list[str],
    today: dt.date,
    config: llm.LLMConfig,
) -> dict:
    """Extract answers from the latest message. Raises llm.LLMCallFailed when no usable reply is obtained."""
    schema = build_schema(archetype)
    prompt = build_messages(messages, message, whole, archetype, answers, asked, questions)
    payload = llm.call_json(client, prompt, schema, config)
    result, problems = _convert(archetype, payload, message, questions, today)

    if not problems:
        return {**result, **_also_declined(client, archetype, messages, message, questions, answers, result, payload, config)}
    retry = [
        *prompt,
        {"role": "assistant", "content": json.dumps(payload, ensure_ascii=False)},
        {"role": "user", "content": "The reply above has these problems. Analyse the whole message again:\n" + "\n".join(f"- {p}" for p in problems.values())},
    ]
    payload = llm.call_json(client, retry, schema, config)
    result, problems = _convert(archetype, payload, message, questions, today)

    if problems:
        print("[analyze] still wrong after one retry, dropped: " + "; ".join(f"{k} ({p})" for k, p in problems.items()))
    return {**result, **_also_declined(client, archetype, messages, message, questions, answers, result, payload, config)}
