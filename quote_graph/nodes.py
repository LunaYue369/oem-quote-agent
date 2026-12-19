"""Nodes of the quote graph.

Three kinds of node: model nodes call the LLM and validate its output, code nodes compute,
save nodes write to the database and append to the conversation. Interrupt nodes wait for
the next message.
"""

import datetime as dt
from dataclasses import replace

from langchain_core.runnables import RunnableConfig
from langgraph.types import interrupt

from i18n import lookup
from intake.answers import ANSWERED, NOT_IN_MODEL, UNKNOWN, answer_state, customer_said_unknown, validate_answers
from intake.gaps import max_asks
from intake.gaps import compute_gaps as _compute_gaps
from pricing.quote import assemble_quote
from persistence import jsonable, store
from quote_graph import analyze, feedback, fixed_text, knowledge, llm, model_spec, moq, named, options, phrase, pick, stance
from quote_graph.asking import drop_statements
from quote_graph.quote_view import quote_view
from quote_graph.state import QuoteState, locate_questions, plain_said, said_lines, said_messages, said_rows, whole_columns

BASE_ROUTE = "base_route"
MAJOR_CHANGE = "major_change"
NEW_DESIGN = "new_design"
QUANTITY = "quantity"
SAMPLE_QUANTITY = "sample_quantity"
STAGE_SAMPLES = "samples"


def _squash(text: str) -> str:
    """Lowercase and strip whitespace, for comparing two texts."""
    return "".join(text.split()).lower()


def _seq(state: QuoteState, lines: list[str]) -> int:
    """Position of this message in the whole conversation, stored as messages.seq."""
    return len(state["messages"]) + len(lines)


def _said(state: QuoteState) -> tuple[list[str], list[dict]]:
    """Validate and unpack the latest input into message lines and rows to store."""
    resume_input = state["resume_input"]
    if set(resume_input) != {"customer", "user"}:
        raise ValueError(f"the two fields must be exactly customer and user, got {sorted(resume_input)}")
    return said_lines(resume_input), said_rows(resume_input)


def save_first_message(state: QuoteState, config: RunnableConfig) -> dict:
    """Save node: store the first message. Entry point of the graph."""
    _, rows = _said(state)
    store.persist(config, "first_message", {"seq": 1, "lines": rows})
    return {}


def _after_quote(state: QuoteState) -> bool:
    """Whether this message follows a quote."""
    return state["quote"] is not None and state["ai_message"] is None


def pick_archetype(state: QuoteState) -> dict:
    """Model node: choose the product archetype and read intent, questions and price-change requests."""
    config = llm.load_config("pick")
    client = llm.build_llm_client()

    mentions = named.mentions(state["turn_text"])

    picked, intent, texts, price_texts, engineer_texts, intent_text = pick.read_archetype(
        client,
        state["messages"],
        state["turn_text"],
        knowledge.archetypes(),
        state["archetype_key"],
        mentions,
        config,
    )
    questions = drop_statements(locate_questions(texts, state["turn_text"]), state["turn_text"])
    price_changes = locate_questions(price_texts, state["turn_text"])
    engineer_requests = [r for r in locate_questions(engineer_texts, state["turn_text"]) if r["asked_by"] == "user"]

    answering = not (_after_quote(state) or intent == pick.END)

    out = {
        "archetype_draft": picked,
        "intent": intent,
        "pending_questions": questions if answering else [],
        "pending_price_changes": price_changes if answering else [],
        "pending_engineer_requests": engineer_requests if answering else [],
    }
    if intent == pick.SKIP_REST:
        located = locate_questions([intent_text], state["turn_text"])
        out["skip_said_by"] = located[0]["asked_by"] if located else None
    return out


def _versions_notice(turn_text: str, language: str | None) -> str | None:
    """Notice for the salesperson when a model stem with several versions was mentioned."""
    products = {p["model"]: p for p in knowledge.catalog()["products"]}
    lines = []
    for stem, members in named.versions_named(turn_text):
        prices = {m: products[m]["prices_usd"] for m in members}
        if all(prices[m] == prices[members[0]] for m in members):
            lines.append(fixed_text.text(
                "notice_versions_same", language, stem=stem, count=len(members), models=fixed_text.join(members, language)
            ))
            continue
        each = []
        for m in members:
            values = [v for v in prices[m].values() if v is not None]
            amounts = sorted(float(v) for v in values)
            each.append(fixed_text.text(
                "notice_version_price", language, model=m, low=f"${amounts[0]:,.2f}", high=f"${amounts[-1]:,.2f}"
            ))
        lines.append(fixed_text.text(
            "notice_versions_differ", language, stem=stem, count=len(members), prices=fixed_text.join(each, language)
        ))
    return "\n".join(lines) or None


def settle_archetype(state: QuoteState) -> dict:
    """Code node: validate the chosen archetype and handle named models that cannot be used."""
    picked = state["archetype_draft"]
    skip = state["intent"] == pick.SKIP_REST
    no_product = picked is None
    if no_product:
        if not skip:
            return {"archetype_key": None, "archetype_is_fallback": False, "archetype_changed": False, "answers": state["answers"]}
        picked = knowledge.fallback_key()

    if picked not in knowledge.archetypes():
        raise ValueError(f"pick_archetype chose {picked}, which has no archetype file")

    answers = state["answers"]
    declined = state["skipped_fields"]
    changed = picked != state["archetype_key"]
    counts = state["gap_ask_counts"]
    if changed:
        new = knowledge.archetypes()[picked]
        answers = {k: v for k, v in answers.items() if v["status"] != UNKNOWN and not validate_answers(new, {k: v})}
        declined = []
        counts = {}

    archetype_is_fallback = bool(knowledge.archetypes()[picked].get("fallback"))
    out = {
        "archetype_key": picked,
        "archetype_is_fallback": archetype_is_fallback,
        "archetype_changed": changed,
        "answers": answers,
        "skipped_fields": declined,
        "gap_ask_counts": counts,
    }
    if archetype_is_fallback and state["archetype_key"] != picked:
        mentioned = named.mentions(state["turn_text"])
        if no_product:
            out["pending_notice"] = fixed_text.text("notice_no_product", fixed_text.SALES_LANGUAGE)
        elif mentioned:
            out["pending_notice"] = fixed_text.text("notice_named", fixed_text.SALES_LANGUAGE, model=mentioned[0][0])
        else:
            out["pending_notice"] = fixed_text.text("notice_not_listed", fixed_text.SALES_LANGUAGE)

    if not archetype_is_fallback:
        new = knowledge.archetypes()[picked]
        unused = [m for m, _, owner in named.mentions(state["turn_text"]) if owner != picked]
        if unused:
            language = fixed_text.SALES_LANGUAGE
            out["pending_notice"] = fixed_text.text(
                "notice_unused", language, models=fixed_text.join(unused, language), category=lookup.pick(new["display"], language)
            )

    versions = _versions_notice(state["turn_text"], fixed_text.SALES_LANGUAGE)
    if versions:
        out["pending_notice"] = "\n".join(filter(None, [out.get("pending_notice"), versions]))

    if skip and not no_product:
        out["stopped_asking"] = True

    return out


def write_ai_message(state: QuoteState) -> dict:
    """Model node: phrase what to tell the salesperson. Code decides what to say, the model only how."""
    config = llm.load_config("phrase")
    client = llm.build_llm_client()

    if state["intent"] == pick.END:
        return {"ai_message": {"kind": "goodbye", "text": phrase.say_goodbye(client, state["messages"], fixed_text.SALES_LANGUAGE, config)}}

    if state["archetype_key"] is None:
        text, example = phrase.ask_product(client, state["messages"], knowledge.archetypes(), fixed_text.SALES_LANGUAGE, config)
        return {"ai_message": {"kind": "product_ask", "text": text, "example": example}}

    keys = state["gaps"].next_questions
    ai_message = state["ai_message"]
    before = ai_message["keys"] if ai_message and ai_message["kind"] == "gap_ask" else []
    asked_again = [k for k in keys if k in before]
    archetype = knowledge.archetypes()[state["archetype_key"]]
    text, example = phrase.ask_fields(
        client, state["messages"], archetype, keys, asked_again, state["pending_notice"], fixed_text.SALES_LANGUAGE, config
    )
    return {"ai_message": {"kind": "gap_ask", "keys": keys, "text": text, "example": example}}


def save_product_ask(state: QuoteState, config: RunnableConfig) -> dict:
    """Save node: store the question about what product the customer wants."""
    number = state["product_asks_done"] + 1

    text = state["ai_message"]["text"]
    lines = [f"AI: {text}"]
    store.persist(config, "product_ask", {"seq": _seq(state, lines), "round": number, "text": text})

    return {"messages": lines, "product_asks_done": number}


def wait_product(state: QuoteState) -> dict:
    """Interrupt node: wait for the product answer."""
    return {"resume_input": interrupt({"kind": "wait_product", "text": state["ai_message"]["text"], "example": state["ai_message"]["example"]})}


def save_product_reply(state: QuoteState, config: RunnableConfig) -> dict:
    """Save node: store the product answer and hand it back to pick_archetype."""
    lines, rows = _said(state)

    store.persist(config, "product_reply", {"seq": len(state["messages"]) + 1, "lines": rows, "round": state["product_asks_done"]})

    return {"messages": lines, "turn_text": "\n".join(lines)}


MODEL_SPEC_ROUTES = ("white_label", "minor_change")


def _from_model_spec(answer: dict) -> bool:
    """Whether an answer was filled from a named model's spec rather than stated by the customer."""
    return answer["status"] == NOT_IN_MODEL or "from_model" in answer


def _spec_model(client, state: QuoteState, archetype: dict, merged: dict, previous: str | None) -> str | None:
    """Which base model's spec should fill the requirements this turn, if any."""
    if archetype.get("fallback"):
        return None
    if answer_state(merged, BASE_ROUTE) != ANSWERED or merged[BASE_ROUTE]["value"] not in MODEL_SPEC_ROUTES:
        return None
    models = [m for g in archetype["base_products"] for m in g["models"]]
    found = named.named_models(state["messages"], models)
    if not found:
        return None
    if previous in found and not named.named_models(state["turn_text"].split("\n"), models):
        return previous
    stances = stance.read_stances(client, state["messages"], found, llm.load_config("stance"))
    wanted = [m for m in found if stances[m] == stance.WANT]
    return wanted[0] if len(wanted) == 1 else None


def _fill_from_model(client, archetype: dict, merged: dict, model: str, cached: dict) -> dict:
    """Merge a base model's spec into the answers without overriding what the customer said."""
    readable, unread = model_spec.spec_keys(archetype)
    need = [k for k in [*readable, *unread] if answer_state(merged, k) != ANSWERED]
    if not need:
        return merged
    if all(k in cached for k in need):
        read = cached
    else:
        product = next(p for p in knowledge.catalog()["products"] if p["model"] == model)
        read = model_spec.read_model_spec(client, archetype, product, llm.load_config("model_spec"))
        if read is None:
            return merged
    return {**merged, **{k: read[k] for k in need}}


def extract_answers(state: QuoteState) -> dict:
    """Model node: extract answers from the message and merge them into the existing answers."""
    archetype = knowledge.archetypes()[state["archetype_key"]]
    own = {k: v for k, v in state["answers"].items() if not _from_model_spec(v)}
    derived = {k: v for k, v in state["answers"].items() if _from_model_spec(v)}
    ai_message = state["ai_message"]
    asked = ai_message["keys"] if ai_message and ai_message["kind"] == "gap_ask" else []
    field_keys = {f["key"] for f in archetype["required_fields"]}
    asked = [k for k in asked if k in field_keys]

    everything = "\n".join(said_messages(state["messages"]))
    whole = state["archetype_changed"] and everything != state["turn_text"]
    said = everything if whole else state["turn_text"]
    asked_now = state["quote_feedback"]["questions"] if _after_quote(state) else state["pending_questions"]
    in_questions = [q["text"] for q in asked_now]
    if _after_quote(state):
        in_questions += state["quote_feedback"]["option_changes"]
    handed = state["quote_feedback"]["engineer_requests"] if _after_quote(state) else state["pending_engineer_requests"]
    in_questions += [r["text"] for r in handed]
    if whole:
        in_questions = [q["text"] for q in state["asked_questions"]] + in_questions

    config = llm.load_config("analyze")
    client = llm.build_llm_client()
    llm_result = analyze.read_answers(
        client, state["messages"], said, whole, archetype, own, asked, in_questions, dt.date.today(), config
    )

    route_notice = None
    if (
        llm_result.get(BASE_ROUTE) == {"status": ANSWERED, "value": MAJOR_CHANGE}
        and answer_state(own, BASE_ROUTE) != ANSWERED
        and not named.named_models(state["messages"], [p["model"] for p in knowledge.catalog()["products"]])
    ):
        if BASE_ROUTE in asked:
            llm_result = {**llm_result, BASE_ROUTE: {"status": ANSWERED, "value": NEW_DESIGN}}
            route_notice = fixed_text.text("notice_route_new_design", fixed_text.SALES_LANGUAGE)
            print("[extract_answers] route was asked and the model recorded major change, but no base model was ever named; recording new design")
        else:
            llm_result = {k: v for k, v in llm_result.items() if k != BASE_ROUTE}
            print("[extract_answers] the model recorded major change but no base model was named; not recorded, will ask next round")

    merged = {**own, **llm_result}
    for k, v in llm_result.items():
        if v == {"status": UNKNOWN} and customer_said_unknown(own, k):
            merged[k] = own[k]
    problems = validate_answers(archetype, merged)
    if problems:
        raise ValueError("extract_answers produced malformed answers: " + "; ".join(problems))

    samples_said = merged.get(SAMPLE_QUANTITY, {})
    if (
        merged.get("stage") == {"status": ANSWERED, "value": STAGE_SAMPLES}
        and answer_state(merged, QUANTITY) != ANSWERED
        and samples_said.get("status") == ANSWERED
        and samples_said["value"] > 0
    ):
        merged[QUANTITY] = {"status": ANSWERED, "value": samples_said["value"]}
        del merged[SAMPLE_QUANTITY]

    counts = state["gap_ask_counts"]
    fields = {f["key"]: f for f in archetype["required_fields"]}
    spoken = _squash(plain_said(state["turn_text"]))
    for q in [*asked_now, *state["pending_price_changes"], *state["pending_engineer_requests"]]:
        spoken = spoken.replace(_squash(q["text"]), "")
    if spoken:
        for k in asked:
            if k not in merged and counts.get(k, 0) >= max_asks(fields[k]):
                merged[k] = {"status": UNKNOWN}

    if archetype.get("fallback") and answer_state(merged, "product_description") != ANSWERED:
        products = knowledge.catalog()["products"]
        found = named.named_models(state["messages"], [p["model"] for p in products])
        if found:
            name = next(p["name"] for p in products if p["model"] == found[0])
            merged["product_description"] = {"status": ANSWERED, "value": f"{found[0]} ({name})"}

    previous = next((a["model"] if a["status"] == NOT_IN_MODEL else a["from_model"]["model"] for a in derived.values()), None)
    target = _spec_model(client, state, archetype, merged, previous)
    if target is not None:
        merged = _fill_from_model(client, archetype, merged, target, derived if target == previous else {})
        problems = validate_answers(archetype, merged)
        if problems:
            raise ValueError("answers filled from the base model spec are malformed: " + "; ".join(problems))

    if route_notice is not None:
        return {"answers": merged, "pending_notice": "\n".join(filter(None, [state["pending_notice"], route_notice]))}
    return {"answers": merged}


def refresh_gaps(state: QuoteState) -> dict:
    """Code node: recompute missing fields."""
    archetype = knowledge.archetypes()[state["archetype_key"]]
    declined = state["skipped_fields"]
    seen = {**{k: {"status": UNKNOWN} for k in declined}, **state["answers"]}
    gaps = _compute_gaps(archetype, seen)

    if state["stopped_asking"]:
        open_keys = {g.key for g in gaps.gaps} | set(declined)
        declined = [f["key"] for f in archetype["required_fields"] if f["key"] in open_keys]

    return {"gaps": gaps, "skipped_fields": declined}


def answer_before_quote(state: QuoteState) -> dict:
    """Model node: answer questions asked before a quote exists, without changing answers or quoting totals."""
    answered = []
    if state["pending_questions"]:
        config = llm.load_config("answer")
        client = llm.build_llm_client()
        products = [p["model"] for p in knowledge.catalog()["products"]]
        named_models = named.named_models(state["messages"], products)
        answered = phrase.answer_question(
            client,
            state["messages"],
            state["pending_questions"],
            knowledge.archetypes(),
            state["archetype_key"],
            state["answers"],
            knowledge.catalog(),
            knowledge.rules_file(),
            named_models,
            fixed_text.SALES_LANGUAGE,
            config,
        )

    answered = answered + phrase.price_change_answers(state["pending_price_changes"], fixed_text.SALES_LANGUAGE)
    answered = answered + phrase.engineer_request_answers(state["pending_engineer_requests"], fixed_text.SALES_LANGUAGE)

    text = phrase.answers_text(answered, fixed_text.SALES_LANGUAGE)
    handoff = any(q["handoff"] for q in answered)
    return {"pending_output": {"kind": "answer", "text": text, "handoff": handoff, "asks_which": False, "questions": answered}}


def save_answer_before_quote(state: QuoteState, config: RunnableConfig) -> dict:
    """Save node: store the pre-quote answers and clear pending questions."""
    out = state["pending_output"]
    lines = [f"AI: {out['text']}"]
    seq = _seq(state, lines)
    store.persist(
        config,
        "answer_before_quote",
        {"seq": seq, "text": out["text"], "handoff": out["handoff"], "questions": out["questions"]},
    )
    return {
        "messages": lines,
        "pending_output": None,
        "pending_questions": [],
        "pending_price_changes": [],
        "pending_engineer_requests": [],
        "asked_questions": [{**q, "seq": seq} for q in out["questions"]],
    }

def save_gap_ask(state: QuoteState, config: RunnableConfig) -> dict:
    """Save node: store which fields are asked this round and the question text."""
    number = state["gap_asks_done"] + 1

    text = state["ai_message"]["text"]
    lines = _with_notice(state, text)
    store.persist(
        config,
        "gap_ask",
        {
            "seq": _seq(state, lines),
            "keys": state["ai_message"]["keys"],
            "round": number,
            "text": text,
            "notice": state["pending_notice"],
        },
    )

    counts = dict(state["gap_ask_counts"])
    for k in state["ai_message"]["keys"]:
        counts[k] = counts.get(k, 0) + 1

    return {"messages": lines, "pending_notice": None, "gap_asks_done": number, "gap_ask_counts": counts}


def _with_notice(state: QuoteState, text: str) -> list[str]:
    """Prefix a message with the pending notice, if any."""
    notice = [f"AI: {state['pending_notice']}"] if state["pending_notice"] else []
    return [*notice, f"AI: {text}"]


def wait_gap_reply(state: QuoteState) -> dict:
    """Interrupt node: wait for the answers to this round of questions."""
    return {
        "resume_input": interrupt(
            {
                "kind": "wait_gap_reply",
                "keys": state["ai_message"]["keys"],
                "text": state["ai_message"]["text"],
                "example": state["ai_message"]["example"],
            }
        )
    }


def save_gap_reply(state: QuoteState, config: RunnableConfig) -> dict:
    """Save node: store the customer's reply."""
    lines, rows = _said(state)

    store.persist(config, "gap_reply", {"seq": len(state["messages"]) + 1, "lines": rows, "round": state["gap_asks_done"]})

    return {"messages": lines, "turn_text": "\n".join(lines)}


def generate_options(state: QuoteState) -> dict:
    """Model node: draft one to three options."""
    config = llm.load_config("options")
    client = llm.build_llm_client()

    archetype = knowledge.archetypes()[state["archetype_key"]]
    specs, is_fallback = options.draft_options(
        client,
        state["messages"],
        state["turn_text"],
        archetype,
        state["answers"],
        knowledge.catalog(),
        _revision(state, archetype),
        fixed_text.SALES_LANGUAGE,
        config,
    )
    return {"specs": specs, "specs_fallback": is_fallback}


def _revision(state: QuoteState, archetype: dict) -> options.Revision | None:
    """Previous options, the customer's words and the changed fields, for redrafting after feedback."""
    if state["quote"] is None:
        return None
    fb = state["quote_feedback"]
    same = state["quoted_archetype_key"] == state["archetype_key"]
    return {
        "text": fb["text"],
        "questions": [q["text"] for q in fb["questions"]],
        "previous": state["specs"] if same else [],
        "req_changes": options.req_revision_changes(archetype, state["quoted_answers"], state["answers"]) if same else [],
    }


def reuse_options(state: QuoteState) -> dict:
    """Code node: keep the previous options and drop assumptions the customer has now answered."""
    specs = [
        replace(s, assume={k: v for k, v in s.assume.items() if answer_state(state["answers"], k) != ANSWERED})
        for s in state["specs"]
    ]
    return {"specs": specs}


def price_quote(state: QuoteState) -> dict:
    """Code node: price the options against the current answers."""
    archetype = knowledge.archetypes()[state["archetype_key"]]
    language = fixed_text.SALES_LANGUAGE
    quote = assemble_quote(archetype, state["answers"], state["specs"], knowledge.catalog(), knowledge.rules_file(), language)
    if _same_quote(state, quote):
        sales = fixed_text.SALES_LANGUAGE
        unchanged = fixed_text.text("quote_unchanged", sales)
        questions = [{**q, "kind": "question", "answer": unchanged, "handoff": True} for q in whole_columns(state["quote_feedback"]["text"])]
        lines = [unchanged, *(fixed_text.text("handoff", sales, question=plain_said(q["text"])) for q in questions)]
        text = "\n".join(lines)
        return {"pending_output": {"kind": "answer", "text": text, "handoff": True, "asks_which": False, "questions": questions}}
    view = quote_view(quote, archetype, state["answers"], knowledge.catalog(), knowledge.rules_file(), language)
    text = _quote_text(quote, fixed_text.SALES_LANGUAGE)
    return {"quote": quote, "quote_view": view, "pending_output": {"kind": "quote", "quote": quote, "text": text}}


def _same_quote(state: QuoteState, quote) -> bool:
    """Whether the re-priced quote equals the previous version."""
    fb = state["quote_feedback"]
    if state["quote"] is None or fb is None or fb["kind"] != "revise":
        return False
    if state["answers"] != state["quoted_answers"]:
        return False
    def comparable(q):
        return jsonable.to_jsonable(replace(q, options=[replace(o, why="") for o in q.options]))
    return comparable(state["quote"]) == comparable(quote)


def present_quote(state: QuoteState) -> dict:
    """Model node: write the chat summary of the quote (no prices; those are on the quote card)."""
    config = llm.load_config("present")
    client = llm.build_llm_client()

    delegated = state["stopped_asking"] or bool(state["skipped_fields"])
    text = phrase.present_quote(
        client,
        state["messages"],
        state["quote_view"],
        state["pending_notice"],
        delegated,
        fixed_text.SALES_LANGUAGE,
        config,
    )
    view, language = state["quote_view"], fixed_text.SALES_LANGUAGE
    notes = [phrase.bundle_note(view, language)]
    moq_value = moq.read_moq(client, state["messages"], llm.load_config("stance"))
    below = moq.below_moq(view, moq_value)
    if below:
        quantities = fixed_text.join([fixed_text.text("tier_qty", language, qty=f"{q:,}") for q in below], language)
        notes.append(fixed_text.text("moq_note", language, moq=f"{moq_value:,}", quantities=quantities))
    notes = [n for n in notes if n]
    if text is None and not notes:
        return {}
    text = text if text is not None else state["pending_output"]["text"]
    return {"pending_output": {**state["pending_output"], "text": "\n".join([text, *notes])}}


def save_quote(state: QuoteState, config: RunnableConfig) -> dict:
    """Save node: store the quote version together with the requirements it was priced from."""
    text = state["pending_output"]["text"]
    lines = _with_notice(state, text)
    store.persist(
        config,
        "quote",
        {
            "seq": _seq(state, lines),
            "text": text,
            "archetype_key": state["archetype_key"],
            "answers": state["answers"],
            "quote": state["pending_output"]["quote"],
            "view": state["quote_view"],
            "notice": state["pending_notice"],
            "specs_fallback": state["specs_fallback"],
        },
    )
    return {
        "messages": lines,
        "quoted_archetype_key": state["archetype_key"],
        "quoted_answers": state["answers"],
        "pending_output": None,
        "pending_notice": None,
        "ai_message": None,
        "asked_which_option": False,
    }


def _quote_text(quote, language: str | None) -> str:
    """Fixed one-line summary of a quote, used when the model summary is rejected."""
    parts = []
    for opt in quote.options:
        prices = []
        for s in opt.scenarios:
            if s.total_low_usd is None:
                prices.append(fixed_text.text("quote_manual", language, quantity=s.quantity))
            else:
                low, high = f"${s.total_low_usd:,.2f}", f"${s.total_high_usd:,.2f}"
                prices.append(fixed_text.text("quote_price", language, quantity=s.quantity, low=low, high=high))
        if opt.model is not None:
            head = fixed_text.text("quote_option", language, key=opt.key, model=opt.model)
        else:
            head = fixed_text.text("quote_option_no_model", language, key=opt.key)
        part = fixed_text.gap("part", language)
        parts.append(head + part + part.join(prices))
    return fixed_text.text("quote_head", language) + fixed_text.gap("option", language).join(parts)


def wait_quote_feedback(state: QuoteState) -> dict:
    """Interrupt node: wait for feedback on the quote."""
    return {"resume_input": interrupt({"kind": "wait_quote_feedback", "quote": state["quote_view"]})}


def classify_quote_feedback(state: QuoteState) -> dict:
    """Model node: classify the post-quote message."""
    lines, _ = _said(state)

    config = llm.load_config("feedback")
    client = llm.build_llm_client()

    archetype = knowledge.archetypes()[state["archetype_key"]]
    fb = feedback.read_feedback(client, [*state["messages"], *lines], "\n".join(lines), state["quote_view"], archetype, config)

    keys = [o["key"] for o in state["quote_view"]["options"]]
    if fb["kind"] == "accept" and not fb["options"] and (len(keys) == 1 or state["asked_which_option"]):
        fb = {**fb, "options": keys}

    out = {"quote_feedback": fb}
    if fb["kind"] == "end":
        out["intent"] = pick.END
    return out


def save_quote_feedback(state: QuoteState, config: RunnableConfig) -> dict:
    """Save node: store the feedback and count revision rounds."""
    fb = state["quote_feedback"]
    revising = fb["kind"] == "revise"
    revisions_done = state["revisions_done"] + revising

    lines, rows = _said(state)
    store.persist(
        config,
        "quote_feedback",
        {
            "seq": len(state["messages"]) + 1,
            "lines": rows,
            "feedback_kind": fb["kind"],
            "options": fb["options"],
            "failed": fb["failed"],
            "revise_round": revisions_done if revising else None,
        },
    )

    return {
        "messages": lines,
        "turn_text": "\n".join(lines),
        "revisions_done": revisions_done,
        "stopped_asking": False,
        "skip_said_by": None,
    }


def answer_after_quote(state: QuoteState) -> dict:
    """Model node: answer questions about the quote without changing it."""
    fb = state["quote_feedback"]
    if fb["failed"]:
        answered = [{**q, "kind": "question", "answer": "", "handoff": True} for q in fb["questions"]]
        text = phrase.answers_text(answered, fixed_text.SALES_LANGUAGE)
        return {"pending_output": {"kind": "answer", "text": text, "handoff": True, "asks_which": False, "questions": answered}}

    client = llm.build_llm_client()
    parts, answered = [], []

    if fb["questions"]:
        changing = fb["kind"] == "revise"
        archetype = knowledge.archetypes()[state["archetype_key"]]
        answered = phrase.clarify_quote_feedback_questions(
            client,
            state["messages"],
            fb["questions"],
            state["quote_view"],
            archetype,
            knowledge.rules_file(),
            knowledge.catalog(),
            changing,
            fixed_text.SALES_LANGUAGE,
            llm.load_config("answer"),
        )
    answered = answered + phrase.price_change_answers(fb["price_changes"], fixed_text.SALES_LANGUAGE)
    answered = answered + phrase.engineer_request_answers(fb["engineer_requests"], fixed_text.SALES_LANGUAGE)
    if answered:
        parts.append(phrase.answers_text(answered, fixed_text.SALES_LANGUAGE))

    asks_which = fb["kind"] == "accept" and not fb["options"]
    if asks_which:
        parts.append(
            phrase.ask_which_option(client, state["messages"], state["quote_view"], fixed_text.SALES_LANGUAGE, llm.load_config("phrase"))
        )

    handoff = any(q["handoff"] for q in answered)
    return {
        "pending_output": {"kind": "answer", "text": "\n\n".join(parts), "handoff": handoff, "asks_which": asks_which, "questions": answered}
    }


def save_answer_after_quote(state: QuoteState, config: RunnableConfig) -> dict:
    """Save node: store the post-quote answers."""
    return _save_answer(state, config)


def save_quote_unchanged(state: QuoteState, config: RunnableConfig) -> dict:
    """Save node: the requested change produced the same quote; store an explanation and hand over."""
    return _save_answer(state, config)


def _save_answer(state: QuoteState, config: RunnableConfig) -> dict:
    """Shared by the two answer save nodes."""
    out = state["pending_output"]
    lines = [f"AI: {out['text']}"]
    seq = _seq(state, lines)
    store.persist(
        config,
        "answer_after_quote",
        {
            "seq": seq,
            "text": out["text"],
            "handoff": out["handoff"],
            "asks_which": out["asks_which"],
            "questions": out["questions"],
        },
    )
    return {
        "messages": lines,
        "pending_output": None,
        "asked_which_option": state["asked_which_option"] or out["asks_which"],
        "asked_questions": [{**q, "seq": seq} for q in out["questions"]],
    }


def confirm_accept(state: QuoteState) -> dict:
    """Model node: confirm which options the customer accepted."""
    config = llm.load_config("phrase")
    client = llm.build_llm_client()
    keys = state["quote_feedback"]["options"]
    text = phrase.confirm_accept(client, state["messages"], state["quote_view"], keys, fixed_text.SALES_LANGUAGE, config)
    return {"pending_output": {"kind": "accept", "options": keys, "text": text}}


def save_accept(state: QuoteState, config: RunnableConfig) -> dict:
    """Save node: store the acceptance. The graph ends here."""
    out = state["pending_output"]
    lines = [f"AI: {out['text']}"]
    store.persist(
        config,
        "confirm_accept",
        {"seq": _seq(state, lines), "text": out["text"], "options": out["options"]},
    )
    return {"messages": lines, "pending_output": None}


def save_end(state: QuoteState, config: RunnableConfig) -> dict:
    """Save node: store the closing message. The graph ends here."""
    text = state["ai_message"]["text"]
    lines = [f"AI: {text}"]
    store.persist(config, "goodbye", {"seq": _seq(state, lines), "text": text})
    return {"messages": lines}
