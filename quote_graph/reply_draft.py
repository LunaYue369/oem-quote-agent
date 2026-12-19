"""Reply draft: an email to the customer that the salesperson reviews, edits and sends.

Prices in the body are assembled by code from the quote. The model writes the prose, which is
checked for invented numbers and names. When the salesperson edited a previous draft, their
sentences must survive the rewrite.
"""

import difflib
import json
import re
from decimal import Decimal

from intake.answers import ANSWERED, customer_said_unknown
from intake.gaps import stated_default
from quote_graph import customer_sheet, knowledge, llm, names, phrase, quote_view
from quote_graph.prompt_parts import SPEAKERS_NOTE
from quote_graph.state import CUSTOMER_PREFIX, SAID_PREFIXES

INTERNAL_NAMES = ("Heron", "Northwind")

ATTACHMENT = re.compile(
    r"\b(the|this|in the|see the|per the)\s+attachments?\b|\b(attached|enclosed)\s+(quotation|quote|file|document|pdf|sheet|proposal|pricing|price)"
    r"|\b(see|find|review|refer to)\s+(the\s+)?(attached|enclosed)\b"
    r"|附件|隨信附|随信附|附上的|添付|첨부|adjunt|anex[oa]\b|ci-joint|pi[eè]ce jointe|im anhang|beigef[uü]gt|allegat[oi]"
    r"|прилож|đính kèm|แนบ|مرفق",
    re.IGNORECASE,
)
NO_ATTACHMENT = "this email has no attachment and the prices are in the body; do not refer to an attachment"

DRAFT_PROMPT = """You are helping a salesperson at a company that builds AI hardware on an ODM/OEM basis draft a reply email to a
customer. The salesperson reviews and edits it before sending it themselves.
No quote sheet is attached. The program lists our estimated prices after the opening; you write no prices, numbers or
currencies. Estimates are subject to the formal quote confirmed by our engineers, and options that need a manual quote
are quoted separately once the engineers confirm.

""" + SPEAKERS_NOTE + """
Here "AI: " is the company's internal quoting assistant talking to the salesperson. It contains internal information and
is only there so you know how the customer's questions were answered.
The email is for the customer: answer only what the customer asked in "Customer: ". "Sales: " is the salesperson
discussing with the assistant; it does not go into the email and is not repeated as something the customer said.

Rules:
1. The last line of the user message says which language to write in. Write every block in it; keep model numbers
   (e.g. NW-PT30) and terms such as FCC, CE, LTE-M, App and logo as they are.
2. This is addressed to the customer: use the second person for the customer (you, your) and "we" for our company.
   Do not mention the quoting assistant, AI, the engineer checklist, "sales" or other internal matters. Write no
   greeting and no signature; the salesperson adds them.
   Exception: when "Salesperson's requests for this email" asks for a greeting (e.g. 'open with Hi Daniel'), write it on
   its own line at the very start of opening, followed by a blank line
   (e.g. "Hi Daniel,\n\nThank you for your inquiry. ..."); still no signature.
3. subject: the email subject, one line.
4. opening: two or three sentences: thank the customer for the inquiry; say we drafted N options from their requirements
   (N as in the material; when the material says "Items the customer buys together" do not give a count, see the end of
   this rule); then follow "How prices are listed": if any option has an estimated price, say the estimated prices are
   listed below; if none has, say our engineers will confirm the prices before we quote.
   When "Drafted options" says "none yet" (we are still learning the requirements): thank the customer and say that to
   prepare options and a quote we would first like to understand the points below; mention no options and no prices.
   When an option under "Drafted options" says "not based on an existing base model; the closest existing product is ...,
   for reference only": do not present those existing products as the custom options we drafted. Make clear that the
   project will be developed anew to the customer's spec and that the models listed are the closest among our existing
   products, for reference only and not the final design.
   When the material says "Items the customer buys together": do not say 'we drafted N options', 'three options' or
   'two options'. Say that we priced each item the customer plans to buy together, that one model is chosen within each
   group, and that a combined total is at the end (e.g. we have priced each item you plan to buy together, with a
   combined total at the end).
5. answers: one entry for each of "Questions the customer asked that the AI has answered", by id, none missing; an empty
   array if there are none.
   reply answers it in the target language in one or two sentences and names what was asked, so it stands on its own.
   reply may use only facts from the "AI answer" given that can be told to the customer. Never include: prices (the
   program lists prices; you give no numbers), cost, margin, how quote ranges are set, exchange rates, names or prices
   of other customers or suppliers, sources, or wording like 'this number is our estimate'.
6. confirm_later: one entry for each of "Questions the customer asked that need an engineer" and "Things the salesperson
   wants handed to an engineer", by id, none missing; an empty array if both are empty.
   reply is one sentence: name what was asked and say we will reply after confirming with our engineers. Give no answer
   and no estimated number.
   The wording under "Things the salesperson wants handed to an engineer" was written for colleagues (e.g. 'we cannot
   answer whether mid-March is feasible, hand to engineering'): only state what it is about (e.g. whether delivery by
   mid-March is possible) and that we will reply after confirming with our engineers. Leave out internal wording such as
   'we cannot answer' or 'hand to engineering'.
   If such an item is about a question the customer asked above (the customer asks 'Can you deliver by mid-March?' and
   the salesperson only says 'hand this to engineering'), give an empty reply for it and do not write the same thing
   twice. Only items from "Things the salesperson wants handed to an engineer" may have an empty reply.
   Questions the salesperson asks the assistant in "Sales: " are in none of these lists; do not mention them.
7. asks: one entry for each item of "Information to ask the customer", by key, none missing. question asks the customer
   in one or two sentences; for single-choice and multi-choice items name the options in short words.
   asks_intro: one lead-in sentence before asks (e.g. To make the quote more accurate, could you tell us:). With nothing
   to ask, asks is an empty array and asks_intro an empty string.
8. optional_asks: one entry for each item of "Information that is optional", by key, none missing; question is written
   like in asks.
   optional_intro: one lead-in sentence saying these are welcome if convenient and that skipping them does not affect the
   quote (e.g. If it's convenient, these would also help, but feel free to skip them:). With none, optional_asks is an
   empty array and optional_intro an empty string.
9. closing: one or two closing sentences, written according to "Current stage". May be an empty string.
   This email has no attachment and the prices are in the body: no block may say 'attached', 'the enclosed quote' or
   'please see the attached quote sheet'.
10. No prices, fees, amounts or currencies. Use only numbers from the material (model numbers, quantities, what the
    customer said); do not invent or calculate any.
11. No lead-time promises and no assurance that we can do something the material does not state.
12. When "Salesperson's requests for this email" is not "none", follow it (length, tone, what to say more or less about).
    Where it conflicts with the rules above, the rules win: prices, internal information and numbers absent from the
    material stay out; answers, confirm_later, asks and optional_asks still return every entry, though they may be shorter.
13. price_words: the few words the program needs to list prices, in the target language, none containing digits or
    currencies (no lead-in needed; opening already says estimated prices follow):
    option         the word "option" (e.g. Option)
    units          the unit after a quantity (e.g. units)
    total          "total" (e.g. Total)
    unit_price     "unit price" (e.g. unit price)
    one_time       "one-time fees" such as tooling and certification (e.g. one-time fees)
    estimate_note  one sentence: the above are estimates, subject to the formal quote confirmed by our engineers
    manual_note    one sentence: the price of this item will be quoted separately once our engineers confirm it
    reference_only a phrase, not a sentence; the program puts it in parentheses after a reference-only model: closest
                   existing product, for reference only. The phrase itself must contain no parentheses
    price_tier     a phrase, not a sentence: "price tier applied". The program appends a colon and the tier quantity; used
                   when the requested quantity is not one of our price-list tiers and another tier's price was used
    above_tier_note one sentence: quantities above the largest tier of our price list are listed at the largest tier's
                   price for now; larger-volume pricing follows after confirmation
    empty_tier_note one sentence: some quantity tiers have no price yet and are listed at the next lower tier's price for
                   now; the actual price for that tier follows after confirmation
    sample_range_note one sentence: the requested quantity is above sample quantity but below our first volume tier, so
                   it is listed at the sample price for now; the sample price is not a volume price and the price for
                   this quantity follows after confirmation. Give no specific quantity; the program reuses the sentence
    certification_reference a phrase, not a sentence: certification, if required, is not included in the totals above.
                   The program appends a colon and the estimated amount; used when certification is reference-only
                   (e.g. Certification, if required (not included in the totals above))
    bundle_total   a phrase, not a sentence: "combined total (one item from each group)". The program appends which
                   options are picked per group and the total per quantity; used when the customer buys several items
                   together (e.g. Combined total (one item from each group))
    bundle_quantity_note one sentence: the combined total assumes the same quantity for every item; if the quantities
                   differ, please tell us how many of each
14. suggestions: this block does not go into the email. It is advice for the salesperson on what to consider adding
    before sending. Check each of the three spots below and return one entry per spot:
    customer_unanswered  a requirement, spec or concern the customer raised in the conversation that your email does not
                         respond to and that is not among the information to ask the customer
    plan_unconfirmed     something under "Drafted options" that was assumed for the customer, or where it is not yet
                         confirmed that the option meets the customer's requirement, that your email does not tell the
                         customer (unconfirmed items are for us to confirm with engineers, not for the customer to confirm).
                         Where "Drafted options" says something is inferred or not yet confirmed, advice and instruction
                         must also say it is inferred and still being confirmed; do not state it as fact and do not ask
                         the customer to confirm or accept what we have not cleared up ourselves
    sales_unsaid         something the salesperson ("Sales: ") said in the conversation they want the customer to know
                         that your email does not say
    Each entry has four parts:
    found        whether this spot has something worth raising, true or false
    quote        a short span copied verbatim from the conversation or "Drafted options" on which the advice is based,
                 in its original language, not translated into the language of the email
    advice       one or two full sentences, as a colleague would remind the salesperson: what the reply does not cover
                 and how to add it; call the email "the reply" (e.g. the customer wanted samples as soon as possible but
                 the reply does not respond to that; consider adding a sentence on sample timing)
    instruction  one direct request that the salesperson can paste into "requests for this email" as it is (e.g. state
                 that sample timing will be confirmed by engineers), not a tentative 'if the customer needs, you could ...'
    When found is false the other three are empty strings. advice and instruction are always written in Simplified
    Chinese, the salesperson's language, even when the email is in English, Japanese or another language.
    Questions the email already answers and information it already asks for (asks, optional_asks) do not count. Prices
    and internal information still stay out of the email; do not advise adding them.
15. customer_unknown: one entry for each item of "Information the customer said they do not have yet", by key, none
    missing; an empty array if there are none.
    The customer already said these are not available, not decided or unknown: do not ask again and do not write note as
    a question. note is one or two sentences: first mention that the customer said this item is not decided; where the
    item's "Assumed for now" line has a value, say this quote assumes it for now; where it says "none", do not say what
    is assumed and do not invent one; finally ask the customer to tell us once it is decided so we can update.
    Do not put these items into suggestions.
16. scope: one entry for each item of "This quote is based on these items", by key, none missing; with none, an empty
    array and scope_intro an empty string.
    note is one short sentence telling the customer how this quote understands the item
    (e.g. Firmware and app: developed by you; we handle flashing and production-line testing).
    State only the value given, add no promise that is not in the material and no price. "customer" in a value is the
    recipient and becomes the second person; "we" is our company. Not a question.
    scope_intro: one lead-in sentence saying the quote is based on the understanding below and asking the customer to
    tell us if anything differs.
17. components_note: written only when the material has the block "Components the customer specified, and existing
    products used as reference only". Two or three sentences for the customer covering all three points:
    whether the components you specified (as written in the material; name at least the main chip) are feasible has to
    be assessed and confirmed by our engineers before we reply;
    the existing products listed above (give the model numbers) are only the closest references and are not built on
    the components you specified;
    this does not mean we have confirmed they can replace the components you specified.
    Do not promise development with the specified components and do not say which chip the existing products use (that
    is our internal inference, not confirmed).
    This goes only into this block: do not repeat it in opening or closing and do not put it into suggestions.

Reply with one JSON object. Do not echo the input."""

SALES_EDIT_KINDS = """For every numbered sentence (e0, e1...) under "What the salesperson changed", first classify it in sales_edits; every
number must be classified:
   text         words the salesperson wrote for the customer, part of the email body (e.g. a changed greeting, an added
                sentence about meeting at a trade show).
   instruction  words the salesperson wrote for you, not for the customer: thoughts and directions typed right after a
                sentence or inside a paragraph of the draft (e.g. 'I think this sentence could be warmer', 'delete this
                sentence and add one about our trade show next week', 'this paragraph is too long').
                Such words say how 'this sentence', 'here' or 'this paragraph' should change and are often not in the
                language of the email. 'This sentence' means the sentence right before it in the previous draft (or the
                sentence it sits inside).
Return two things per number: kind (text or instruction) and plan.
   plan  for instruction, one sentence in Chinese: which sentence of the previous draft it refers to and what you will
         change it into (e.g. 'refers to the sentence on certification lead time; state the number of weeks first, then
         the reason'). What you write here must be done: that sentence must differ from the previous draft.
         For text, an empty string."""
REVISE_WITH_REQUEST = """How to revise:
1. Sentences classified as text: put them into the matching block unchanged, word for word (unless the revision request
   names them). If no block fits, use the closest block before closing.
   Sentences classified as instruction: change the sentence or paragraph they refer to as they say; the instruction
   itself does not stay in the email, translated or not.
2. Apart from the sentences the salesperson wrote for the customer, every sentence in the email was written by you last
   time and must be changed according to the revision request above. This is the most important part of this rewrite:
   the result must visibly differ from the previous draft (if the request is 'shorter', every other block is clearly
   shorter and the whole email is noticeably shorter; if it is a change of tone, the wording of every other block
   changes). Keeping the salesperson's sentences and copying the rest does not count as following the request."""
REVISE_KEEP = """How to revise:
1. Sentences classified as text: put them into the matching block unchanged, word for word. If no block fits, use the
   closest block before closing.
   Sentences classified as instruction: change the sentence or paragraph they refer to as they say; the instruction
   itself does not stay in the email, translated or not.
2. Everything else from the previous draft stays, in its matching block (opening, answers, confirm_later, asks,
   optional_asks, closing), without rewording. Change only two kinds of places: what an instruction asks to change, and
   what conflicts with the rules."""
REVISE_ALWAYS = """3. The price section is still listed by the program; copy no prices from the previous draft into any block you write.
   When an instruction asks you to add or change words inside or right next to the price section (which the program
   lists and you cannot change): write what should be said to the customer into after_prices, which is placed directly
   after the price section, as complete customer-facing text in the language of the email.
   Sentences the salesperson wrote for the customer (text) that directly followed the price section in the previous
   draft also go into after_prices unchanged. With neither, an empty string.
   What the price section already contains (each option's prices and the final 'the above are estimates' note) is listed
   by the program; do not copy it into after_prices.
4. answers, confirm_later, asks and optional_asks still return every entry by the ids and keys given, including ones
   deleted from the previous draft."""
SEED_KINDS = """For every numbered sentence (e0, e1...) under "Each sentence the salesperson wrote", first classify it in sales_edits;
every number must be classified:
   text         words the salesperson wrote for the customer: complete sentences that can go straight into the email
                (e.g. a greeting, 'see you at the show').
   instruction  words the salesperson wrote for you, not for the customer: points, outlines, thoughts and directions
                (e.g. 'thank them for visiting the booth last week', 'mention we will be in Shenzhen next month',
                'keep the tone casual', 'not too long here').
                Often not in the language of the email, or not a complete customer-facing sentence.
Return two things per number: kind (text or instruction) and plan.
   plan  for instruction, one sentence in Chinese: which block you will put it in and how (e.g. 'into opening, thanking
         the customer for joining last month's online meeting'). What you write here must be done. For text, an empty string."""
SEED_HOW = """How to write:
1. Sentences classified as text: put them into the matching block (opening, answers, confirm_later, asks, optional_asks,
   closing) unchanged, word for word. If no block fits, use the closest block before closing.
   Sentences classified as instruction: write what they ask into the matching block as complete customer-facing text in
   the language of the email; the instruction itself does not stay in the email, and is not merely translated and left
   there as a direction.
2. Blocks the seed draft does not cover are written by the usual rules; "Salesperson's requests for this email" is
   followed as usual.
3. The price section is still listed by the program; copy no prices from the seed draft into any block you write.
   When an instruction asks you to add or change words inside or right next to the price section (which the program
   lists and you cannot change): write what should be said to the customer into after_prices, which is placed directly
   after the price section, as complete customer-facing text in the language of the email.
   Sentences the salesperson wrote for the customer (text) that directly follow the price section in the seed draft also
   go into after_prices unchanged. With neither, an empty string.
   What the price section already contains (each option's prices and the final 'the above are estimates' note) is listed
   by the program; do not copy it into after_prices.
4. answers, confirm_later, asks and optional_asks still return every entry by the ids and keys given, including ones the
   seed draft does not cover."""
REVISE_PLAN = """5. revision_plan: fill this in first, then write the body. One sentence per block, in Chinese: how what you wrote in
   this block last time changes under the revision request (e.g. for 'shorter': 'merge three sentences into one and drop
   the restatement of the customer's spec'). If a block contains only the salesperson's own words and none of yours,
   write 'written by sales, unchanged'.
   'No change needed' or 'keep as is' is not allowed: apart from the sentences the salesperson wrote for the customer,
   every block changes. Then write each block as planned here."""
PLAN_BLOCKS = ("opening", "answers", "confirm_later", "asks", "optional_asks", "closing")


SAME_SENTENCE = 0.5


def _sentences(text: str) -> list[str]:
    """Split a body into sentences."""
    rows = [re.sub(r"^\d+\.\s*", "", line.strip()) for line in text.split("\n")]
    return [s.strip() for row in rows for s in re.split(r"(?<=[.!?])\s+|(?<=[.!?])(?=[\u3400-\u9fff])|(?<=[。！？])", row) if s.strip()]


def _edit_lines(previous: dict) -> list[str]:
    """Describe what the salesperson changed in the previous draft."""
    lines = []
    if previous["seeded"]:
        if previous["subject"].strip():
            lines.append(f"- subject set by the salesperson, use as is: '{previous['subject'].strip()}'")
    elif previous["subject"].strip() != previous["original_subject"].strip():
        lines.append(f"- subject changed: '{previous['original_subject'].strip()}' became '{previous['subject'].strip()}'")
    count = 0
    for kind, old, new in _body_edits(previous):
        if kind == "removed":
            lines.append(f"- deleted: '{old}'")
            continue
        lines.append(f"- e{count} changed: '{old}' became '{new}'" if kind == "changed" else f"- e{count} added: '{new}'")
        count += 1
    return lines


def _sales_sentences(previous: dict) -> list[str]:
    """Sentences the salesperson wrote in the previous draft."""
    return [new for kind, _, new in _body_edits(previous) if kind in ("changed", "added")]


def _split_sales_sentences(sentences: list[str], kinds: dict, language: str) -> tuple[list[str], list[str]]:
    """Separate customer-facing sentences from instructions addressed to the assistant."""
    texts, directives = [], []
    for i, sentence in enumerate(sentences):
        wrong_language = bool(phrase.language_problems(sentence, language)) and language.split("-")[0] not in ("zh", "ja", "ko")
        if kinds[f"e{i}"]["kind"] == "instruction" or wrong_language:
            directives.append(sentence)
        else:
            texts.append(sentence)
    return texts, directives


def _body_edits(previous: dict) -> list[tuple[str, str, str]]:
    """Edits to the previous body as (kind, before, after)."""
    edits = []
    old, new = _sentences(previous["original_body"]), _sentences(previous["body"])
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        pairs = list(zip(old[i1:i2], new[j1:j2]))
        if tag == "replace" and i2 - i1 == j2 - j1 and all(
            difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() >= SAME_SENTENCE for a, b in pairs
        ):
            edits += [("changed", a, b) for a, b in pairs]
            continue
        if tag in ("replace", "delete"):
            edits += [("removed", a, "") for a in old[i1:i2]]
        if tag in ("replace", "insert"):
            edits += [("added", "", b) for b in new[j1:j2]]
    return edits


def _lost_edits(body: str, texts: list[str]) -> list[str]:
    """Salesperson sentences that went missing or were altered in the rewrite."""
    flat = _flat(body)
    return [s for s in texts if not phrase.PRICE_PATTERN.search(s) and _flat(s) not in flat]


def _revision_text(previous: dict, instructions: str) -> str:
    """Extra prompt message used when rewriting an edited draft."""
    if previous["seeded"]:
        return "\n".join([
            "The salesperson wrote a seed draft for this email first (possibly half an email, possibly a few bullet points):",
            f"Subject: {previous['subject'].strip() or '(none)'}",
            "Body:",
            previous["body"],
            "",
            "Each sentence the salesperson wrote:",
            *_edit_lines(previous),
            "",
            SEED_KINDS,
            SEED_HOW,
        ])
    lines = [
        "This is a rewrite. Below is the previous draft, edited by hand by the salesperson on top of what you wrote last time:",
        f"Subject: {previous['subject']}",
        "Body:",
        previous["body"],
        "",
        "What the salesperson changed (line-by-line diff against what you wrote last time):",
        *(_edit_lines(previous) or ["(no differences found)"]),
        "",
    ]
    if instructions.strip():
        return "\n".join([
            *lines, "The salesperson's revision request for this rewrite, after reading the previous draft:", instructions.strip(), "",
            SALES_EDIT_KINDS, REVISE_WITH_REQUEST, REVISE_ALWAYS, REVISE_PLAN,
        ])
    return "\n".join([*lines, SALES_EDIT_KINDS, REVISE_KEEP, REVISE_ALWAYS])

SUGGESTION_SPOTS = ("customer_unanswered", "plan_unconfirmed", "sales_unsaid")


PRODUCT_KEY = "product"
PRODUCT_LINES = (
    "- product: what product the customer wants (text)",
    "  Why we ask: we do not know the product yet; only then can we ask product-specific requirements, draft options and quote",
)
PRODUCT_LABEL = "What product the customer wants"


def _view_before_quote(state: dict) -> dict:
    """Minimal view for drafts written before a quote exists."""
    gaps = state["gaps"].gaps if state["gaps"] is not None else []
    return {"options": [], "gaps": [{"key": g.key, "criticality": g.criticality} for g in gaps]}


def customer_questions(state: dict) -> tuple[list[dict], list[dict]]:
    """Questions to cover in the email: already answered, and awaiting an engineer."""
    latest, requested = {}, {}
    for q in state["asked_questions"]:
        if q["asked_by"] == "customer":
            latest[_flat(q["text"])] = q
        elif q["kind"] == "engineer_request":
            requested[_flat(q["text"])] = q
    answered = [q for q in latest.values() if not q["handoff"]]
    confirm = [q for q in latest.values() if q["handoff"]] + list(requested.values())
    return answered, confirm


STAGE_LINES = {
    "ask_product": "no quote yet; we do not know what product the customer wants",
    "ask_gaps": "no quote yet; we are learning the customer's requirements",
    "accept": "the customer accepted option {options}",
    "end": "the customer said they will not proceed for now",
    "delegated": "the quote has been issued; the customer left the unstated items to us; waiting for the customer to review it",
    "waiting": "the quote has been issued; waiting for the customer to review it",
}


def _stage(state: dict) -> str:
    """Which stage the project is in."""
    fb = state["quote_feedback"] or {}
    if fb.get("kind") == "accept" and fb.get("options"):
        return "accept"
    if fb.get("kind") == "end" or state["intent"] == "end":
        return "end"
    if state["quote"] is None:
        return "ask_product" if state["archetype_key"] is None else "ask_gaps"
    if state["stopped_asking"] and state.get("skip_said_by") == "customer":
        return "delegated"
    return "waiting"


def _stage_line(state: dict) -> str:
    """The stage as a prompt sentence."""
    stage = _stage(state)
    if stage == "accept":
        return STAGE_LINES["accept"].format(options=", ".join(state["quote_feedback"]["options"]))
    return STAGE_LINES[stage]


MAX_IMPORTANT_ASKS = 3
MAX_OPTIONAL_ASKS = 3


def asked_keys(state: dict, view: dict) -> tuple[list[str], list[str]]:
    """Fields the email asks about, split into required and optional."""
    stage = _stage(state)
    if stage == "ask_product":
        return [PRODUCT_KEY], []
    if stage not in ("waiting", "ask_gaps"):
        return [], []
    declined = declined_keys(state, view)
    by_level = {
        level: [g["key"] for g in view["gaps"] if g["criticality"] == level and g["key"] not in declined]
        for level in ("blocking", "important", "optional")
    }
    fields = knowledge.archetypes()[state["archetype_key"]]["required_fields"]
    first = {f["key"] for f in fields if f.get("ask_before_quote")}
    important = sorted(by_level["important"], key=lambda k: k not in first)[:MAX_IMPORTANT_ASKS]
    return by_level["blocking"] + important, by_level["optional"][:MAX_OPTIONAL_ASKS]


def declined_keys(state: dict, view: dict) -> list[str]:
    """Fields the customer said they do not know, which are not asked again."""
    if _stage(state) not in ("waiting", "ask_gaps"):
        return []
    answers = state["answers"] if state["quote"] is None else state["quoted_answers"]
    return [g["key"] for g in view["gaps"] if customer_said_unknown(answers, g["key"])]


SCOPE_KEYS = (
    "base_route", "stage", "firmware_owner", "software_owner", "industrial_design_owner", "certification_owner", "target_markets", "certifications",
    "logo_method",
)
SCOPE_HEADING = "This quote is based on these items (scope already settled):"


def scope_keys_of(archetype: dict, answers: dict) -> list[str]:
    """Fields the email restates so the customer can verify our understanding."""
    have = {f["key"] for f in archetype["required_fields"]}
    return [k for k in SCOPE_KEYS if k in have and answers.get(k, {}).get("status") == ANSWERED]


def _scope_lines(archetype: dict, answers: dict, keys: list[str]) -> list[str]:
    """Confirmed scope items as prompt lines."""
    fields = {f["key"]: f for f in archetype["required_fields"]}
    return [f"- {k}: {fields[k]['label']} = {quote_view._value_label(fields[k], answers[k]['value'])}" for k in keys]


UNKNOWN_HEADING = "Information the customer said they do not have yet:"


def _unknown_lines(archetype: dict, view: dict, keys: list[str]) -> list[str]:
    """Items the customer has not decided, with the assumption used for now."""
    fields = {f["key"]: f for f in archetype["required_fields"]}
    used = {}
    for o in view["options"]:
        for item in o["defaulted"]:
            used.setdefault(item["key"], item["value_name"])
    lines = []
    for k in keys:
        value = used.get(k)
        if value is None and stated_default(fields[k]) is not None:
            value = names.value_name(fields[k], stated_default(fields[k]), "zh")
        lines += [f"- {k}: {fields[k]['label']}", f"  Assumed for now: {value or 'none'}"]
    return lines


COMPONENT_KEY = "key_components"
COMPONENT_HEADING = "Components the customer specified, and existing products used as reference only:"


def _component_lines(archetype: dict, answers: dict, view: dict) -> list[str]:
    """Customer-specified components versus models offered only as references."""
    have = {f["key"] for f in archetype["required_fields"]}
    answer = answers.get(COMPONENT_KEY, {})
    models = [o["model"] for o in view["options"] if o["model"] and o["reference_only"]]
    if COMPONENT_KEY not in have or answer.get("status") != ANSWERED or not models:
        return []
    return [f"- Components the customer specified: {answer['value']}", f"- Existing products used as reference only: {', '.join(models)}"]


def build_draft_schema(
    answer_ids: list[str], confirm_ids: list[str], ask_keys: list[str], optional_keys: list[str], unknown_keys: list[str],
    scope_keys: list[str], planning: bool, edit_ids: list[str], components: bool,
) -> dict:
    """JSON schema for the draft, restricting ids and keys to the given ones."""
    def string_in(values):
        return {"type": "string", "enum": list(values)} if values else {"type": "string"}

    def items(properties):
        return {
            "type": "array",
            "items": {"type": "object", "additionalProperties": False, "required": list(properties), "properties": properties},
        }

    suggestion_parts = {"found": {"type": "boolean"}, "quote": {"type": "string"}, "advice": {"type": "string"}, "instruction": {"type": "string"}}
    suggestion = {"type": "object", "additionalProperties": False, "required": list(suggestion_parts), "properties": suggestion_parts}
    properties = {}
    if edit_ids:
        one_edit = {
            "type": "object",
            "additionalProperties": False,
            "required": ["kind", "plan"],
            "properties": {"kind": {"type": "string", "enum": ["text", "instruction"]}, "plan": {"type": "string"}},
        }
        properties["sales_edits"] = {
            "type": "object",
            "additionalProperties": False,
            "required": list(edit_ids),
            "properties": {k: one_edit for k in edit_ids},
        }
    if planning:
        properties["revision_plan"] = {
            "type": "object",
            "additionalProperties": False,
            "required": list(PLAN_BLOCKS),
            "properties": {k: {"type": "string"} for k in PLAN_BLOCKS},
        }
    properties |= {"subject": {"type": "string"}, "opening": {"type": "string"}}
    if edit_ids:
        properties["after_prices"] = {"type": "string"}
    if components:
        properties["components_note"] = {"type": "string"}
    properties |= {
        "answers": items({"id": string_in(answer_ids), "reply": {"type": "string"}}),
        "confirm_later": items({"id": string_in(confirm_ids), "reply": {"type": "string"}}),
        "asks_intro": {"type": "string"},
        "asks": items({"key": string_in(ask_keys), "question": {"type": "string"}}),
        "optional_intro": {"type": "string"},
        "optional_asks": items({"key": string_in(optional_keys), "question": {"type": "string"}}),
        "customer_unknown": items({"key": string_in(unknown_keys), "note": {"type": "string"}}),
        "scope_intro": {"type": "string"},
        "scope": items({"key": string_in(scope_keys), "note": {"type": "string"}}),
        "closing": {"type": "string"},
        "price_words": {
            "type": "object",
            "additionalProperties": False,
            "required": list(PRICE_WORDS),
            "properties": {k: {"type": "string"} for k in PRICE_WORDS},
        },
        "suggestions": {
            "type": "object",
            "additionalProperties": False,
            "required": list(SUGGESTION_SPOTS),
            "properties": {k: suggestion for k in SUGGESTION_SPOTS},
        },
    }
    return {
        "name": "reply_draft",
        "strict": True,
        "schema": {"type": "object", "additionalProperties": False, "required": list(properties), "properties": properties},
    }


PRICE_WORDS = (
    "option", "units", "total", "unit_price", "one_time", "estimate_note", "manual_note", "reference_only",
    "price_tier", "above_tier_note", "empty_tier_note", "sample_range_note", "certification_reference",
    "bundle_total", "bundle_quantity_note",
)


def _usd(r: dict) -> str:
    """Format an amount range for the customer."""
    def one(v: str) -> str:
        n = Decimal(v)
        return f"US${n:,.0f}" if n == n.to_integral_value() else f"US${n:,.2f}"
    return one(r["low"]) if r["low"] == r["high"] else f"{one(r['low'])} – {one(r['high'])}"


def price_plan(view: dict) -> tuple[list[str], list[str]]:
    """Which options get estimated prices and which need a manual quote."""
    priced = [o["key"] for o in view["options"] if any(not s["manual"] for s in o["scenarios"])]
    return priced, [o["key"] for o in view["options"] if o["key"] not in priced]


def price_block(view: dict, words: dict, language: str) -> str:
    """The price section of the body, assembled by code."""
    wide = language.split("-")[0] in ("zh", "ja")
    colon, left, semi, right = ("：", "（", "；", "）") if wide else (": ", " (", "; ", ")")
    w = {k: v.strip() for k, v in words.items()}
    blocks, estimated, borrowed = [], False, set()
    for o in view["options"]:
        head = f"{w['option']} {o['key']}" + (f" · {o['model']}" if o["model"] else "")
        if o["model"] and o["reference_only"]:
            head += f"{left}{w['reference_only']}{right}"
        if all(s["manual"] for s in o["scenarios"]):
            blocks.append(f"{head}{colon}{w['manual_note']}")
            continue
        rows = [head]
        for s in o["scenarios"]:
            qty = f"{s['quantity']:,} {w['units']}"
            if s["manual"]:
                rows.append(f"- {qty}{colon}{w['manual_note']}")
                continue
            detail = [f"{w['unit_price']} {_usd(s['unit_price'])}"]
            if s["one_time"]:
                detail.append(f"{w['one_time']} {_usd(s['one_time'])}")
            tier = _borrowed_tier(s)
            if tier is not None:
                detail.append(f"{w['price_tier']}{colon}{_tier_quantity(tier)} {w['units']}")
                borrowed.update(tier["flags"])
            rows.append(f"- {qty}{colon}{w['total']} {_usd(s['total'])}{left}{semi.join(detail)}{right}")
            estimated = estimated or s["range_estimated"] or any(
                ln["status"] in ("priced", "reference") and ln["estimated"] for ln in s["lines"])
        ref = next((ln for s in o["scenarios"] if not s["manual"] for ln in s["lines"]
                    if ln["status"] == "reference" and ln["key"] == "certification" and ln["one_time"]), None)
        if ref is not None:
            rows.append(f"- {w['certification_reference']}{colon}{_usd(ref['one_time'])}")
        blocks.append("\n".join(rows))
    bundle = view.get("bundle")
    if bundle:
        groups = " + ".join(" / ".join(f"{w['option']} {k}" for k in g) for g in bundle["groups"])
        rows = [f"{w['bundle_total']}{colon}{groups}"]
        for s in bundle["scenarios"]:
            qty = " + ".join(f"{q:,}" for q in (s["quantities"][:1] if bundle["same_quantity"] else s["quantities"]))
            rows.append(f"- {qty} {w['units']}{colon}{_usd(s['total']) if s['total'] else w['manual_note']}")
        blocks.append("\n".join(rows))
        if bundle["same_quantity"]:
            blocks.append(w["bundle_quantity_note"])
    if "above_max_tier" in borrowed:
        blocks.append(w["above_tier_note"])
    if "tier_price_missing" in borrowed:
        blocks.append(w["empty_tier_note"])
    if "beyond_sample_range" in borrowed:
        blocks.append(w["sample_range_note"])
    if estimated:
        blocks.append(w["estimate_note"])
    return "\n\n".join(blocks)


def _borrowed_tier(s: dict) -> dict | None:
    """The tier actually used when a quantity borrowed another tier's price."""
    tier = s["tier"]
    if not tier or not tier.get("flags") or not tier.get("priced_qty"):
        return None
    return tier


def _tier_quantity(tier: dict) -> str:
    """Quantity covered by a tier, formatted."""
    low, high = tier["priced_qty"]["min"], tier["priced_qty"]["max"]
    return f"{low:,}" if low == high else f"{low:,}–{high:,}"


def _option_lines(view: dict) -> list[str]:
    """Options as prompt lines; no prices."""
    if not view["options"]:
        return ["Drafted options: none yet (still learning the customer's requirements, no quote issued)"]
    groups = phrase.bundle_groups(view, "zh")
    if groups:
        lines = [f"Items the customer buys together ({groups}; in this order, not alternatives):"]
    else:
        lines = [f"Drafted options ({len(view['options'])} in total, in this order):"]
    for o in view["options"]:
        if o["model"] and o["reference_only"]:
            lines.append(f"- {o['key']}: not based on an existing base model; the closest existing product is {o['model']} ({o['model_name']}), for reference only, not the option itself")
        else:
            lines.append(f"- {o['key']}: {o['model']} ({o['model_name']})" if o["model"] else f"- {o['key']}: no matching base model")
        lines.append(f"  Why this option: {o['why']}")
        if o["assumed"]:
            lines.append("  Assumed for the customer: " + "; ".join(f"{i['label']}={i['value_label']}" for i in o["assumed"]))
        lines.append(f"  Reason for manual quote: {o['manual_reason'] or 'none'}")
    if groups:
        lines.append(f"These options form a bundle the customer buys together, not alternatives: {groups}. The price section lists the combined total")
    return lines


def build_draft_messages(
    messages: list[str],
    view: dict,
    field_lines: list[str],
    optional_lines: list[str],
    unknown_lines: list[str],
    scope_lines: list[str],
    component_lines: list[str],
    answered: list[dict],
    confirm: list[dict],
    stage: str,
    language: str,
    instructions: str,
    prices: tuple[list[str], list[str]] | None,
    previous: dict | None,
) -> list[dict]:
    """Build the system and user messages for the draft."""
    lines = ["Conversation:", *messages, "", *_option_lines(view), ""]
    if prices is None:
        lines += ["How prices are listed: this email lists no prices", ""]
    else:
        priced, manual = prices
        said = [f"the program lists estimated prices for option {', '.join(priced)}"] if priced else []
        said += [f"option {', '.join(manual)} is quoted separately once engineers confirm"] if manual else []
        lines += ["How prices are listed: " + "; ".join(said), ""]
    lines += ["Information to ask the customer:"]
    lines += field_lines or ["none"]
    lines += ["", "Information that is optional:"]
    lines += optional_lines or ["none"]
    lines += ["", UNKNOWN_HEADING]
    lines += unknown_lines or ["none"]
    lines += ["", SCOPE_HEADING]
    lines += scope_lines or ["none"]
    if component_lines:
        lines += ["", COMPONENT_HEADING, *component_lines]
    lines += ["", "Questions the customer asked that the AI has answered:"]
    lines += [x for i, q in enumerate(answered) for x in (f"a{i} | {q['text']}", f"  AI answer: {q['answer']}")] or ["none"]
    asked = [(i, q) for i, q in enumerate(confirm) if q["kind"] != "engineer_request"]
    requested = [(i, q) for i, q in enumerate(confirm) if q["kind"] == "engineer_request"]
    lines += ["", "Questions the customer asked that need an engineer:"]
    lines += [f"h{i} | {q['text']}" for i, q in asked] or ["none"]
    lines += ["", "Things the salesperson wants handed to an engineer (worded for colleagues):"]
    lines += [f"h{i} | {q['text']}" for i, q in requested] or ["none"]
    lines += ["", f"Current stage: {stage}", "", f"Salesperson's requests for this email: {instructions.strip() or 'none'}", "", phrase.language_line(language)]
    prompt = [{"role": "system", "content": DRAFT_PROMPT}, {"role": "user", "content": "\n".join(lines)}]
    if previous is not None:
        prompt.append({"role": "user", "content": _revision_text(previous, instructions)})
    return prompt


def _customer_text(messages: list[str]) -> str:
    """Everything the customer said, joined."""
    return "\n".join(m.removeprefix(CUSTOMER_PREFIX) for m in messages if m.startswith(CUSTOMER_PREFIX))


def _said_text(messages: list[str]) -> str:
    """Everything the customer and the salesperson said, joined."""
    prefixes = tuple(SAID_PREFIXES.values())
    return "\n".join(m.removeprefix(p) for m in messages for p in prefixes if m.startswith(p))


def _mentioned_models(messages: list[str]) -> list[str]:
    """Price-list models mentioned anywhere in the conversation."""
    text = "\n".join(messages).lower()
    return [p["model"] for p in knowledge.catalog()["products"] if p["model"].lower() in text]


def _allowed_digits(customer: str, view: dict, field_lines: list[str], models: list[str]) -> set[str]:
    """Digits allowed in the draft."""
    parts = ["1", customer, *field_lines, *models, str(len(view["options"]))]
    for o in view["options"]:
        parts += [o["model"] or "", o["model_name"] or "", o["why"], o["manual_reason"] or ""]
        parts += [i["value_label"] for i in o["assumed"]]
        parts += [str(s["quantity"]) for s in o["scenarios"]]
    return set(re.findall(r"\d+", "\n".join(parts)))


def _flat(text: str) -> str:
    """Normalise text for substring comparison."""
    return re.sub(r"\s+", "", text).lower()


def _check_draft(
    payload: dict,
    messages: list[str],
    view: dict,
    field_lines: list[str],
    answered: list[dict],
    confirm: list[dict],
    ask_keys: list[str],
    optional_keys: list[str],
    unknown_keys: list[str],
    scope_keys: list[str],
    components: bool,
    language: str,
    previous_text: str,
) -> list[str]:
    """Validate the draft."""
    problems = []

    for block, prefix, given in (("answers", "a", answered), ("confirm_later", "h", confirm)):
        want_ids = [f"{prefix}{i}" for i in range(len(given))]
        got_ids = [c["id"] for c in payload[block]]
        if got_ids != want_ids:
            problems.append(f"ids of {block} must be exactly {want_ids} in this order, got {got_ids}")
    for block, want_keys in (
        ("asks", ask_keys), ("optional_asks", optional_keys), ("customer_unknown", unknown_keys), ("scope", scope_keys),
    ):
        got_keys = [a["key"] for a in payload[block]]
        if got_keys != want_keys:
            problems.append(f"keys of {block} must be exactly {want_keys} in this order, got {got_keys}")

    for k in ("subject", "opening"):
        if not payload[k].strip():
            problems.append(f"{k} is empty")
    for intro, keys, what in (
        ("asks_intro", ask_keys, "information to ask"), ("optional_intro", optional_keys, "optional information"), ("scope_intro", scope_keys, "settled scope"),
    ):
        if keys and not payload[intro].strip():
            problems.append(f"{intro} is empty")
        if not keys and payload[intro].strip():
            problems.append(f"there is no {what}, so {intro} must be an empty string")
    problems += [f"question of {a['key']} in {block} is empty" for block in ("asks", "optional_asks") for a in payload[block]
                 if not a["question"].strip()]
    requested = {f"h{i}" for i, q in enumerate(confirm) if q["kind"] == "engineer_request"}
    problems += [f"reply of {c['id']} is empty" for c in [*payload["answers"], *payload["confirm_later"]]
                 if not c["reply"].strip() and c["id"] not in requested]
    problems += [f"note of {u['key']} in {block} is empty" for block in ("customer_unknown", "scope") for u in payload[block]
                 if not u["note"].strip()]
    problems += [f"{k} in price_words is empty" for k in PRICE_WORDS if not payload["price_words"][k].strip()]
    if components and not payload["components_note"].strip():
        problems.append("components_note is empty")
    if re.search(r"[()（）]", payload["price_words"]["reference_only"]):
        problems.append("reference_only in price_words must not contain parentheses; the program puts it in parentheses")

    parts = [payload["subject"], payload["opening"], payload.get("after_prices", ""), payload.get("components_note", ""),
             payload["asks_intro"], payload["optional_intro"], payload["closing"]]
    parts += [a["reply"] for a in payload["answers"]] + [c["reply"] for c in payload["confirm_later"]]
    parts += [a["question"] for a in [*payload["asks"], *payload["optional_asks"]]]
    parts += [u["note"] for u in payload["customer_unknown"]] + [payload["scope_intro"]] + [s["note"] for s in payload["scope"]]
    parts += [payload["price_words"][k] for k in PRICE_WORDS]
    text = "\n".join(x.strip() for x in parts if x.strip())
    customer = "\n".join([_customer_text(messages), previous_text])
    if phrase.PRICE_PATTERN.search(text):
        problems.append("a price or currency appears; prices follow in a formal quote once engineers confirm and must not appear in the draft")
    said = "\n".join([_said_text(messages), previous_text])
    invented = sorted(set(re.findall(r"\d+", text)) - _allowed_digits(said, view, field_lines, _mentioned_models(messages)))
    if invented:
        problems.append(f"numbers that are not in the material: {invented}")
    names = [n for n in INTERNAL_NAMES if n.lower() in text.lower() and n.lower() not in customer.lower()]
    if names:
        problems.append(f"names of internal sources appear: {names}")

    return problems + phrase.language_problems(text, language)


def _after_prices(payload: dict) -> str:
    """Text after the price block, with repetition removed."""
    text = payload.get("after_prices", "")
    for k in ("estimate_note", "manual_note", "above_tier_note", "empty_tier_note", "sample_range_note", "certification_reference",
              "bundle_quantity_note"):
        note = payload["price_words"][k].strip()
        if note:
            text = text.replace(note, "")
    return text.strip()


def assemble_body(payload: dict, prices: str) -> str:
    """Assemble the validated blocks into the email body."""
    blocks = [payload["opening"].strip(), prices, _after_prices(payload), payload.get("components_note", "").strip()]
    unknown = "\n".join(u["note"].strip() for u in payload["customer_unknown"])
    if payload["scope"]:
        blocks.append("\n".join([payload["scope_intro"].strip(), *(f"- {s['note'].strip()}" for s in payload["scope"])]))
    if prices:
        blocks.append(unknown)
    blocks += [a["reply"].strip() for a in payload["answers"]]
    blocks += [c["reply"].strip() for c in payload["confirm_later"]]
    start = 1
    for intro, block in (("asks_intro", "asks"), ("optional_intro", "optional_asks")):
        if payload[block]:
            items = [f"{i}. {a['question'].strip()}" for i, a in enumerate(payload[block], start)]
            blocks.append("\n".join([payload[intro].strip(), *items]))
            start += len(payload[block])
    if not prices:
        blocks.append(unknown)
    blocks.append(payload["closing"].strip())
    return "\n\n".join(b for b in blocks if b)


def draft_note(
    state: dict,
    archetype: dict | None,
    answered: list[dict],
    confirm: list[dict],
    ask_keys: list[str],
    optional_keys: list[str],
    declined: list[str],
    prices: tuple[list[str], list[str]] | None,
    suggestions: dict,
    material: str,
) -> dict:
    """Note for the salesperson explaining what the draft contains."""
    labels = {f["key"]: f["label"] for f in archetype["required_fields"]} if archetype else {}
    labels[PRODUCT_KEY] = PRODUCT_LABEL
    left = {}
    for q in state["asked_questions"]:
        if q["asked_by"] == "user" and q["kind"] != "engineer_request":
            left.setdefault(_flat(q["text"]), q["text"])
    return {
        "answered": [q["text"] for q in answered],
        "confirm": [q["text"] for q in confirm if q["kind"] != "engineer_request"],
        "confirm_sales": [q["text"] for q in confirm if q["kind"] == "engineer_request"],
        "asks": [labels[k] for k in ask_keys],
        "optional_asks": [labels[k] for k in optional_keys],
        "customer_unknown": [labels[k] for k in declined],
        "prices": None if prices is None else {"priced": prices[0], "manual": prices[1]},
        "left_out": list(left.values()),
        "suggestions": [
            {
                "quote": _grounded_quote(suggestions[spot]["quote"], material),
                "advice": suggestions[spot]["advice"].strip(),
                "instruction": suggestions[spot]["instruction"].strip(),
            }
            for spot in SUGGESTION_SPOTS
            if _usable_suggestion(suggestions[spot])
        ],
    }


def _grounded_quote(quote: str, material: str) -> str:
    """Keep a suggestion's citation only when it appears in the material."""
    flat = _flat(quote)
    return quote.strip() if flat and flat in _flat(material) else ""


def _usable_suggestion(suggestion: dict) -> bool:
    """Whether a model suggestion can be shown."""
    if not suggestion["found"]:
        return False
    for part in (suggestion["advice"], suggestion["instruction"]):
        if not phrase.CJK.search(part) or phrase.KANA.search(part) or phrase.HANGUL.search(part):
            return False
    return True


def reply_draft(
    client, state: dict, language: str, instructions: str, config: llm.LLMConfig, previous: dict | None
) -> dict | None:
    """Write a reply draft in the chosen language following the salesperson's instructions."""
    if state["quote"] is None:
        view = _view_before_quote(state)
        archetype = knowledge.archetypes()[state["archetype_key"]] if state["archetype_key"] else None
    else:
        view = customer_sheet.sheet_view(state, "zh")
        archetype = knowledge.archetypes()[state["quoted_archetype_key"]]

    ask_keys, optional_keys = asked_keys(state, view)
    if ask_keys == [PRODUCT_KEY]:
        field_lines, optional_lines, unknown_keys, unknown_lines = list(PRODUCT_LINES), [], [], []
    elif archetype is None:
        field_lines, optional_lines, unknown_keys, unknown_lines = [], [], [], []
    else:
        unknown_keys = declined_keys(state, view)
        unknown_lines = _unknown_lines(archetype, view, unknown_keys)
        field_lines = phrase._field_lines(archetype, ask_keys, [])
        optional_lines = phrase._field_lines(archetype, optional_keys, [])
    answered, confirm = customer_questions(state)
    stage = _stage_line(state)
    prices = None if _stage(state) == "end" or state["quote"] is None else price_plan(view)
    scope_keys = [] if prices is None else scope_keys_of(archetype, state["quoted_answers"])
    scope_lines = _scope_lines(archetype, state["quoted_answers"], scope_keys) if scope_keys else []
    component_lines = [] if prices is None else _component_lines(archetype, state["quoted_answers"], view)

    prompt = build_draft_messages(
        state["messages"], view, field_lines, optional_lines, unknown_lines, scope_lines, component_lines, answered, confirm, stage, language,
        instructions, prices, previous,
    )
    previous_text = "" if previous is None else f"{previous['subject']}\n{previous['body']}"
    planning = previous is not None and not previous["seeded"] and bool(instructions.strip())
    sales_sentences = [] if previous is None else _sales_sentences(previous)
    schema = build_draft_schema(
        [f"a{i}" for i in range(len(answered))], [f"h{i}" for i in range(len(confirm))], ask_keys, optional_keys, unknown_keys,
        scope_keys, planning,
        [f"e{i}" for i in range(len(sales_sentences))], bool(component_lines),
    )

    def check(payload):
        problems = _check_draft(
            payload, state["messages"], view, field_lines + optional_lines + unknown_lines + scope_lines + component_lines, answered, confirm,
            ask_keys, optional_keys, unknown_keys, scope_keys, bool(component_lines), language, previous_text,
        )
        mention = ATTACHMENT.search(assemble_body(payload, ""))
        if mention and not ATTACHMENT.search(f"{instructions}\n{previous_text}"):
            problems.append(f"{NO_ATTACHMENT} (found '{mention.group(0)}')")
        return problems

    def body_of(payload):
        block = "" if prices is None else price_block(view, payload["price_words"], language)
        return assemble_body(payload, block)

    try:
        payload = llm.call_json(client, prompt, schema, config)
        problems = check(payload)
        first_ok = not problems

        if problems:
            retry = [
                *prompt,
                {"role": "assistant", "content": json.dumps(payload, ensure_ascii=False)},
                {"role": "user", "content": "The reply above has these problems. Rewrite it in full:\n" + "\n".join(f"- {p}" for p in problems)},
            ]
            payload = llm.call_json(client, retry, schema, config)
            problems = [p for p in check(payload) if not p.startswith(NO_ATTACHMENT)]
    except llm.LLMCallFailed as err:
        problems = [str(err)]

    if problems:
        print(f"[reply_draft] could not write the {language} draft: " + "; ".join(problems))
        return None

    def sales_check(payload):
        if not sales_sentences:
            return [], [], []
        texts, directives = _split_sales_sentences(sales_sentences, payload["sales_edits"], language)
        body = body_of(payload)
        return _lost_edits(body, texts), [d for d in directives if _flat(d) in _flat(body)], directives

    lost, leaked, directives = sales_check(payload)
    if (lost or leaked) and first_ok:
        asks_back = []
        if lost:
            asks_back += ["These sentences the salesperson wrote for the customer are missing from your draft or were changed. Put them back into the matching block word for word:",
                          *(f"- '{s}'" for s in lost)]
        if leaked:
            asks_back += ["These sentences are the salesperson's instructions to you, not text for the customer. Do what they say; the sentences themselves must not stay in the email:",
                          *(f"- '{s}'" for s in leaked)]
        again = [
            *prompt,
            {"role": "assistant", "content": json.dumps(payload, ensure_ascii=False)},
            {"role": "user", "content": "\n".join([*asks_back, "Leave everything else as you just wrote it."])},
        ]
        try:
            second = llm.call_json(client, again, schema, config)
            if not check(second):
                payload = second
                lost, leaked, directives = sales_check(payload)
        except llm.LLMCallFailed as err:
            print(f"[reply_draft] the call to restore the salesperson's sentences failed for {language}; keeping the previous result: {err}")
    material = "\n".join([_said_text(state["messages"]), *_option_lines(view)])
    note = draft_note(state, archetype, answered, confirm, ask_keys, optional_keys, unknown_keys, prices, payload["suggestions"], material)
    scope_labels = {f["key"]: f["label"] for f in archetype["required_fields"]} if scope_keys else {}
    note["scope"] = [scope_labels[k] for k in scope_keys]
    note["components"] = bool(component_lines)
    note["lost_edits"] = lost
    note["taken_as_instructions"] = directives
    seeded = previous is not None and previous["seeded"]
    note["seed"] = {"subject": previous["subject"], "body": previous["body"]} if seeded else None
    return {"subject": payload["subject"].strip(), "body": body_of(payload), "note": note}
