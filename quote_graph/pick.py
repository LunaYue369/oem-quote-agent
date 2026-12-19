"""Choose the product archetype for a message, and read whether the customer wants to stop,
asked questions, requested price changes or asked for an engineer.
"""

import re
from typing import Literal, get_args

from quote_graph import llm
from quote_graph.prompt_parts import SALES_FIRST, SPEAKERS_NOTE

Intent = Literal["continue", "skip_rest", "end"]
INTENTS = get_args(Intent)
CONTINUE = "continue"
SKIP_REST = "skip_rest"
END = "end"

NONE = "none"
UNCLEAR = "unclear"

QUESTION = "question"
QUOTE_REQUEST = "quote_request"
QUESTION_TYPES = (QUESTION, QUOTE_REQUEST)

SYSTEM_PROMPT = """You triage inquiries for a company that builds AI hardware on an ODM/OEM basis. Decide which product archetype
the customer wants, whether they want to stop answering, and what questions this message contains.
"The turn to analyse" is sent by our salesperson and may be in English or Chinese.
""" + SPEAKERS_NOTE + """

Rules:
1. Judge only the product described in "the turn to analyse". Earlier conversation is context only.
2. If the message does not say what product they want (a greeting, a price question, an answer, a quantity, a date), choose unclear.
   Saying only where or by whom it will be used is not a product either: choose unclear and do not guess
   (e.g. "devices for warehouses" -> unclear). Saying what the device does is a product (e.g. "for tracking pallets").
3. If the message names a product that fits an archetype in the list, choose it, even when it equals the current archetype.
   If the customer clearly switches to another product (e.g. "actually I want an air quality monitor"), choose the new one.
   When an archetype is already set and the customer only asks about our other products or models
   (e.g. "do you also make air quality monitors?", "does PT30 have eSIM?"), that is not a switch: choose unclear.
   When the current archetype is "not set yet", a product named inside a question still counts
   (e.g. "can you make a pet tracker?" -> gps_tracker).
   When "Customer: " and "Sales: " name different products, apply this:
   """ + SALES_FIRST + """
   E.g. customer "wants a CO2 monitor", sales "a tracker fits better, quote a tracker" -> gps_tracker, evidence "tracker";
   customer "wants a CO2 monitor", sales "shall we pitch a tracker?" -> air_quality_monitor, evidence "CO2 monitor",
   questions ["shall we pitch a tracker?"].
4. If the message names a product that fits no archetype, choose none. Do not force a match.
5. evidence is the short span of the message that names the product, copied verbatim. It is required for an archetype or none
   (e.g. "can you make a smartwatch?" -> none, evidence "smartwatch") and must be an empty string only for unclear.
6. intent says whether the customer wants to stop answering:
   continue   answering, asking, greeting, hesitating. When unsure choose continue.
   skip_rest  the customer clearly says they will not answer the remaining questions, leaves everything to us, or asks for
              a rough figure or a quote right away (e.g. "you decide the rest", "just give me a ballpark", "quote it directly").
              While the current archetype is "not set yet", a "Customer: " line saying "anything", "you recommend" is skip_rest.
              Once an archetype is set, such a "Customer: " line answers the item just asked: continue, not skip_rest.
              A "Sales: " line saying "what do you recommend?" is a question to you: continue, and copy it into questions.
   end        the customer clearly ends the conversation (e.g. "never mind, we don't need it", "let's stop here, thanks").
7. intent_evidence is the short verbatim span supporting the intent; empty string for continue.
8. "Models named in this turn" lists price-list models we found in the message, with what each is and which archetype owns it.
   If the message does not otherwise say what product they want, choose the archetype that owns the model; if no archetype
   owns it, choose none. evidence is the span that names the model.
   E.g. "something like NW-AQ10", owned by air_quality_monitor -> air_quality_monitor, evidence "NW-AQ10".
   If the message also names a product that differs from the model's archetype, follow the product, ignore the model
   (e.g. "build a tracker from NW-CAM03_WIFI" -> follow "tracker").
   If an archetype is already set and the model only appears in a question to us, rule 3 applies: unclear.
   If this section is missing or says "none", use rules 1 to 7.
9. questions: each entry has text, type and info_request. type is one of:
   question       asks us for information or an opinion (e.g. "how long does certification take?", "what is the MOQ?")
   quote_request  only asks for a quote or says which quantities to quote
                  (e.g. "please quote 100 / 500 / 2,000 pcs, plus 50,000 indicative").
   info_request: when an entry typed quote_request also asks for other information (prototype cost, earliest date, lead time,
   MOQ, payment terms, risks, what is included), copy that half-sentence verbatim into info_request, starting from words like
   "please provide", without the half that asks for the quote, the quantities or the cost breakdown.
   (e.g. text "Please quote 300/3000 units incl. packaging; also provide sampling lead time and warranty policy"
   -> type quote_request, info_request "also provide sampling lead time and warranty policy")
   Otherwise info_request is an empty string. For type question it is always an empty string.
   text is the question copied verbatim, one question per entry, without the "Customer: " / "Sales: " prefix; an empty array
   when nothing is asked. Questions in "Customer: " and in "Sales: " are separate entries; two unrelated questions in one
   field are two entries.
   Questions the customer asks or the salesperson relays, questions the salesperson asks you, and the salesperson asking for
   your opinion all count; for an opinion copy the whole sentence including the lead-in.
   Only requests for information or opinion are questions. When a sentence both answers and asks, copy only the asking part
   (e.g. "500 units, how long does certification take" -> "how long does certification take").
   These are not questions: courtesies and self-confirmation ("is that ok?"); stating a wish ("I want live tracking");
   asking to change something ("can we switch to an air quality monitor"); asking for a quote ("could you quote this?"),
   because the program issues the quote anyway.
   A "Customer: " line with no question mark and no interrogative wording (what, how, why, can you, do you, I wonder, and
   their Chinese equivalents) is a statement of requirements, not a question, even if it could be read as one.
   "Sales: " lines are casual and often lack question marks: judge them by meaning.
10. quote_request is the sentence that asks us for a quote, copied verbatim, or an empty string.
    When it sits next to a question, the request goes into quote_request and the question into questions.
11. price_changes: spans that directly set a price or a discount, one per entry, verbatim, without prefixes; an empty array
    if none (e.g. "quote tooling at 8000", "give him 10% off the unit price", "keep the total under 40k").
    Prices are computed by the program from the price list, so these are not questions.
    Asking whether it can be cheaper, or asking your opinion about a discount, is a question and goes into questions.
    A budget or target unit price is a requirement and does not go into price_changes.
12. engineer_requests: look only at "Sales: ". Copy what the salesperson explicitly wants handed to, asked of or confirmed by an
    engineer, one span per entry, verbatim, including the half that says what it is about; an empty array if none
    (e.g. "whether we can make mid-March is beyond us, pass it to engineering").
    Do not repeat these in questions.
    A customer asking us to check with our engineers is a customer question and goes into questions.
    A salesperson asking you without mentioning an engineer is a question. Directly setting a price goes into price_changes.

Reply with one JSON object whose only keys are archetype, evidence, intent, intent_evidence, questions, quote_request,
price_changes and engineer_requests. Do not echo the input."""


def _choices(archetypes: dict[str, dict]) -> dict[str, dict]:
    """Archetypes offered to the model (catch-all excluded)."""
    return {k: a for k, a in archetypes.items() if not a.get("fallback")}


def _fallback(archetypes: dict[str, dict]) -> str:
    """Key of the catch-all archetype."""
    return next(k for k, a in archetypes.items() if a.get("fallback"))


def build_schema(archetypes: dict[str, dict]) -> dict:
    """JSON schema restricting archetype and intent to known values."""
    return {
        "name": "pick_archetype",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "archetype", "evidence", "intent", "intent_evidence", "questions", "quote_request", "price_changes", "engineer_requests"
            ],
            "properties": {
                "archetype": {"type": "string", "enum": [*_choices(archetypes), NONE, UNCLEAR]},
                "evidence": {"type": "string"},
                "intent": {"type": "string", "enum": list(INTENTS)},
                "intent_evidence": {"type": "string"},
                "questions": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["text", "type", "info_request"],
                        "properties": {
                            "text": {"type": "string"},
                            "type": {"type": "string", "enum": list(QUESTION_TYPES)},
                            "info_request": {"type": "string"},
                        },
                    },
                },
                "quote_request": {"type": "string"},
                "price_changes": {"type": "array", "items": {"type": "string"}},
                "engineer_requests": {"type": "array", "items": {"type": "string"}},
            },
        },
    }


def build_messages(
    messages: list[str],
    message: str,
    archetypes: dict[str, dict],
    current: str | None,
    mentions: list[tuple[str, str, str | None]],
) -> list[dict]:
    """Build the system and user messages."""
    lines = ["Archetypes:"]
    for key, a in _choices(archetypes).items():
        lines.append(f"- {key} ({a['name']})")
        lines.append(f"  Description: {a['description']}")
        lines.append(f"  Includes: {a['scope']['includes']}")
        lines.append(f"  Excludes: {a['scope']['excludes']}")
    if current is None:
        current_text = "not set yet"
    elif current == _fallback(archetypes):
        current_text = f"{NONE} (fits no archetype)"
    else:
        current_text = current
    lines += ["", f"Current archetype: {current_text}", "", "Conversation:", *messages, "", f"The turn to analyse: {message}"]
    if not mentions:
        lines += ["", "Models named in this turn: none"]
    else:
        lines += ["", "Models named in this turn:"]
        for model, name, owner in mentions:
            lines.append(f"- {model} ({name}): " + (f"owned by {owner}" if owner else "owned by no archetype"))
    return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": "\n".join(lines)}]


def _squash(text: str) -> str:
    """Lowercase and strip whitespace, for evidence matching."""
    return re.sub(r"\s+", "", text).lower()


NUMBERING = re.compile(r"^\s*[(（]?\d{1,2}[.)）、]\s*")
QUANTITY = re.compile(r"\d[\d,]*\d(?![\d,])(?!\s*%)")


def _names_quantities(text: str) -> bool:
    """Whether a span states a quantity."""
    return bool(QUANTITY.search(NUMBERING.sub("", text)))


def read_archetype(
    client,
    messages: list[str],
    message: str,
    archetypes: dict[str, dict],
    current: str | None,
    mentions: list[tuple[str, str, str | None]],
    config: llm.LLMConfig,
) -> tuple[str | None, str, list[str], list[str], list[str], str]:
    """Choose the archetype and read intent and questions. Raises llm.LLMCallFailed."""
    payload = llm.call_json(client, build_messages(messages, message, archetypes, current, mentions), build_schema(archetypes), config)

    intent = payload["intent"]
    if intent != CONTINUE:
        said = _squash(payload["intent_evidence"])
        if not said or said not in _squash(message):
            intent = CONTINUE
    intent_text = payload["intent_evidence"].strip() if intent != CONTINUE else ""

    request = payload["quote_request"].strip()
    questions = []
    for item in payload["questions"]:
        if item["type"] == QUESTION:
            q = item["text"].strip()
        else:
            q = item["info_request"].strip(" ,，.。;；")
            if not q:
                whole = item["text"].strip()
                if _squash(whole) == _squash(request) or _names_quantities(whole):
                    continue
                q = NUMBERING.sub("", whole).strip(" ,，.。;；")
            if any(_squash(q) in _squash(kept) for kept in questions):
                continue
        if not q:
            continue
        if request and request in q:
            q = q.replace(request, "").strip(" ,，.。;；")
        if q and _squash(q) in _squash(message):
            questions.append(q)

    price_changes = [c.strip() for c in payload["price_changes"] if c.strip() and _squash(c) in _squash(message)]
    changed = {_squash(c) for c in price_changes}
    questions = [q for q in questions if _squash(q) not in changed]

    engineer_requests = [
        r.strip() for r in payload["engineer_requests"]
        if r.strip() and _squash(r) in _squash(message) and _squash(r) not in changed
    ]
    handed = [_squash(r) for r in engineer_requests]
    questions = [q for q in questions if not any(_squash(q) in r for r in handed)]

    picked = _read_picked(payload, message, questions, archetypes, current)

    return picked, intent, questions, price_changes, engineer_requests, intent_text


def _read_picked(payload: dict, message: str, questions: list[str], archetypes: dict[str, dict], current: str | None) -> str | None:
    """Take the archetype from the reply after checking its evidence."""
    if payload["archetype"] == UNCLEAR:
        return current

    picked = _fallback(archetypes) if payload["archetype"] == NONE else payload["archetype"]

    evidence = _squash(payload["evidence"])
    if picked != current and (not evidence or evidence not in _squash(message)):
        return current
    outside = _squash(message)
    for q in questions:
        outside = outside.replace(_squash(q), "")
    if picked != current and current is not None and questions and evidence not in outside:
        return current
    return picked
