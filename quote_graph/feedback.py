"""Classify the message that follows a quote into one of four kinds (accept, revise, clarify, end)
and copy out the questions and changes it contains.
"""

import re

from quote_graph import llm
from quote_graph.prompt_parts import SALES_FIRST, SPEAKERS_NOTE
from quote_graph.asking import drop_statements
from quote_graph.state import FEEDBACK_KINDS, QuoteFeedback, locate_questions, whole_columns

CLARIFY = "clarify"
ACCEPT = "accept"
REVISE = "revise"

SYSTEM_PROMPT = """You are reading a customer's response to a quote, for a company that builds AI hardware on an ODM/OEM basis.
One quote version has been issued; its options and the whole conversation follow.
"The turn to analyse" is sent by our salesperson and may be in English or Chinese.
""" + SPEAKERS_NOTE + """

Decide which kind of message this is:
clarify   only asks, haggles, thanks or acknowledges; changes nothing, accepts nothing, ends nothing. When unsure choose clarify.
          e.g. 'why is certification so expensive', 'can it be cheaper', 'ok thanks', 'let me think about it'
revise    wants a change: to the requirements, to the options, or both. Copy each change into changes (rule 4).
accept    accepts the quote and wants to proceed, order or sign with an option. A bare 'ok' does not count.
          e.g. 'go with A', 'fine, place the order', 'we want both A and B'
end       stops the conversation or the project.
          e.g. 'never mind, we are not doing it', 'not considering it for now, thanks'

Rules:
1. Judge only "the turn to analyse". Earlier conversation is context only.
2. Haggling or complaining about price without asking for another option is clarify ('too expensive', 'can it be cheaper').
   Asking for a cheaper option or whether other options exist is revise; copy that span into changes typed option.
3. A message that both changes and asks ('make it 800 units, why is certification so expensive') is revise, with the
   question copied into questions. A message that both accepts and asks ('go with A, what is the lead time') is accept,
   with the question copied into questions.
4. changes is filled only for revise; otherwise an empty array. One entry per change, text copied verbatim without the
   "Customer: " / "Sales: " prefix; separate changes are separate entries. Each entry has a type:
   requirement   a condition on the customer's side changed: any item in the "requirement list", such as product, quantity
                 and tiers, lead time, target markets, development route (off-the-shelf, white label, minor change, major
                 change, new design), features, packaging, who handles certification, who owns firmware and software.
                 Whether it is changed, added or removed, if it touches an item in the requirement list it is a requirement.
                 e.g. 'make it 800 units', 'add a 5000 tier', 'no gift box, standard packaging', 'also selling in Europe'
                 A change in what we are responsible for is also a requirement ('ID goes to a third party, quote structure only').
   option        the requirement list is unchanged but our options should change: a model or option they want or do not want,
                 or an extra option for comparison.
                 e.g. 'quote PT20 too', 'switch to AT03', 'A is enough, drop B', 'is there a cheaper option'
   When unsure between requirement and option, use requirement.
   Directly setting a price or discount is not a change: it goes into price_changes (rule 9), and if the message contains
   nothing else the kind is clarify (e.g. 'quote the tooling at $8,000 instead', '10% off the unit price').
   When both occur, copy each separately: 'switch to AT03, make it 500 units' -> 'switch to AT03' is option,
   'make it 500 units' is requirement.
5. kind_evidence is the short verbatim span supporting accept or end; an empty string for clarify and revise.
6. questions: the spans that ask something, one per entry, text verbatim without prefixes; an empty array if nothing is asked.
   type is question when they want information or an opinion, request when they want us to do something.
   Copy questions for clarify too ('why is certification so expensive'); haggling counts ('can it be cheaper').
   Questions in "Customer: " and in "Sales: " are separate entries; two unrelated questions in one field are two entries.
   Questions the salesperson asks you ('where does the 17000 tooling fee come from') count.
   Asking us to re-quote after a change is a request ('can you re-quote with only structural engineering?').
   A "Customer: " line with no question mark and no interrogative wording (what, how, why, can you, do you, I wonder, and
   their Chinese equivalents) is a statement of requirements, not a question, even if it could be read as one.
   "Sales: " lines are casual and often lack question marks: judge them by meaning.
7. options is filled only for accept, with the option keys the customer named: 'go with A' -> ["A"], 'both A and B' ->
   ["A", "B"]. If no option is named ('fine, place the order') give []. For other kinds give [].
8. Changes and requests from "Sales: " count exactly like the customer's ('also run it for 1000 units' is revise with one
   requirement change).
   """ + SALES_FIRST + """
   E.g. customer 'go with A', sales 'hold the order, the customer is still comparing' -> not accept; follow sales: clarify.
9. price_changes: spans that directly set a price or a discount, one per entry, verbatim, without prefixes; an empty array
   if none (e.g. 'quote tooling at 8000', 'keep the total under 40k'). These set prices: they are not questions and not
   changes. A budget or target unit price is a requirement change and goes into changes, not price_changes.
10. engineer_requests: look only at "Sales: ". Copy what the salesperson explicitly wants handed to, asked of or confirmed by
    an engineer, one span per entry, verbatim, including the half that says what it is about; an empty array if none.
    Do not repeat these in questions or changes; if the message contains nothing else the kind is clarify.
    A customer asking us to check with our engineers is a customer question and goes into questions.
    A salesperson asking you without mentioning an engineer is a question. Directly setting a price goes into price_changes.

Reply with one JSON object whose only keys are kind, kind_evidence, changes, questions, options, price_changes and
engineer_requests. Do not echo the input."""


def build_schema(option_keys: list[str]) -> dict:
    """JSON schema: kind, changes and option keys are all restricted to allowed values."""
    def typed(kinds: list[str]) -> dict:
        return {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["text", "type"],
                "properties": {"text": {"type": "string"}, "type": {"type": "string", "enum": kinds}},
            },
        }

    return {
        "name": "classify_feedback",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["kind", "kind_evidence", "changes", "questions", "options", "price_changes", "engineer_requests"],
            "properties": {
                "kind": {"type": "string", "enum": list(FEEDBACK_KINDS)},
                "kind_evidence": {"type": "string"},
                "changes": typed(["requirement", "option"]),
                "questions": typed(["question", "request"]),
                "options": {"type": "array", "items": {"type": "string", "enum": option_keys}},
                "price_changes": {"type": "array", "items": {"type": "string"}},
                "engineer_requests": {"type": "array", "items": {"type": "string"}},
            },
        },
    }


def build_messages(messages: list[str], message: str, view: dict, archetype: dict) -> list[dict]:
    """Build the system and user messages."""
    lines = ["Options in this quote:"]
    for opt in view["options"]:
        head = f"{opt['model']} ({opt['model_name']})" if opt["model"] else "no matching base model"
        lines.append(f"- {opt['key']}: {head}. {opt['why']}")
    labels = ", ".join(f["label"] for f in archetype["required_fields"])
    lines += ["", f"Requirement list: {labels}", "", "Conversation:", *messages, "", f"The turn to analyse: {message}"]
    return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": "\n".join(lines)}]


def _squash(text: str) -> str:
    """Lowercase and strip whitespace, for matching quoted evidence."""
    return re.sub(r"\s+", "", text).lower()


def _said(evidence: str, message: str) -> bool:
    """Whether the evidence literally appears in the message."""
    said = _squash(evidence)
    return bool(said) and said in _squash(message)


def read_feedback(
    client, messages: list[str], message: str, view: dict, archetype: dict, config: llm.LLMConfig
) -> QuoteFeedback:
    """Classify post-quote feedback. Never raises: a failed call counts as 'clarify' with failed=True."""
    keys = [o["key"] for o in view["options"]]
    try:
        payload = llm.call_json(client, build_messages(messages, message, view, archetype), build_schema(keys), config)
    except llm.LLMCallFailed as err:
        print(f"[feedback] model call failed, handing over as a question: {err}")
        return {
            "kind": CLARIFY, "text": message, "questions": whole_columns(message), "price_changes": [], "engineer_requests": [],
            "requirement_changes": [], "option_changes": [],
            "options": [], "failed": True,
        }

    kind = payload["kind"]
    if kind in (ACCEPT, "end") and not _said(payload["kind_evidence"], message):
        kind = CLARIFY

    asked = [q["text"] for q in payload["questions"] if q["type"] == "question"]
    questions = drop_statements(locate_questions(asked, message), message)

    price_changes = locate_questions(payload["price_changes"], message)
    changed = {_squash(c["text"]) for c in price_changes}
    questions = [q for q in questions if _squash(q["text"]) not in changed]

    engineer_requests = [
        r for r in locate_questions(payload["engineer_requests"], message)
        if r["asked_by"] == "user" and _squash(r["text"]) not in changed
    ]
    handed = [_squash(r["text"]) for r in engineer_requests]
    questions = [q for q in questions if not any(_squash(q["text"]) in h for h in handed)]

    kept = [
        c for c in payload["changes"]
        if _said(c["text"], message) and not any(_squash(c["text"]) in p for p in [*changed, *handed])
    ]
    requirement_changes = [c["text"] for c in kept if c["type"] == "requirement"] if kind == REVISE else []
    option_changes = [c["text"] for c in kept if c["type"] == "option"] if kind == REVISE else []
    if kind == REVISE and not requirement_changes and not option_changes:
        kind = CLARIFY

    if kind == CLARIFY and not questions and not price_changes and not engineer_requests:
        questions = whole_columns(message)

    options = [k for k in keys if k in payload["options"]] if kind == ACCEPT else []
    return {
        "kind": kind, "text": message, "questions": questions, "price_changes": price_changes,
        "engineer_requests": engineer_requests, "requirement_changes": requirement_changes, "option_changes": option_changes,
        "options": options, "failed": False,
    }

