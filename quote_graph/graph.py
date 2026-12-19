"""Wiring of the quote graph: edges between nodes, the ten routers (R1-R10) and the checkpointers.

Nodes live in nodes.py, state fields in state.py.
"""

from collections.abc import Iterator
from contextlib import contextmanager

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.graph import END, START, StateGraph
from psycopg import Connection
from psycopg.rows import dict_row

from persistence import db

from intake.changes import compute_changes
from intake.defaults import Requirements
from intake.gaps import Gap, Gaps
from pricing.apply import ChargeLine, PricingResult
from pricing.quote import OptionSpec, Quote, QuoteOption, Scenario
from pricing.ranges import QuoteRange
from pricing.tiers import TierPrice
from quote_graph import knowledge, nodes, pick
from quote_graph.state import QuoteState

RECURSION_LIMIT = 50

STATE_TYPES = [Gap, Gaps, OptionSpec, Quote, QuoteOption, Scenario, PricingResult, ChargeLine, QuoteRange, TierPrice, Requirements]


def answer_first(state: QuoteState, then: str) -> str:
    """R3: if the message contains questions, price changes or engineer requests, answer them before continuing."""
    pending = state["pending_questions"] or state["pending_price_changes"] or state["pending_engineer_requests"]
    return "answer_before_quote" if pending else then


def route_after_settle_archetype(state: QuoteState) -> str:
    """R2: with a product type settled, analyse the message; otherwise ask what the customer wants to build."""
    if state["archetype_key"] is None:
        return answer_first(state, "write_ai_message")
    return "extract_answers"


def route_after_pick_archetype(state: QuoteState) -> str:
    """R1: end the conversation if the customer wants to stop, else validate the product type."""
    return "write_ai_message" if state["intent"] == pick.END else "settle_archetype"


def route_after_write_ai_message(state: QuoteState) -> str:
    """R5: send the written message to the matching save node."""
    if state["intent"] == pick.END:
        return "save_end"
    return "save_product_ask" if state["archetype_key"] is None else "save_gap_ask"


def route_after_refresh_gaps(state: QuoteState) -> str:
    """R6: answer questions first, then decide between asking and quoting."""
    return answer_first(state, ask_or_quote(state))


def ask_or_quote(state: QuoteState) -> str:
    """Keep asking for missing fields, or issue the quote."""
    if not state["gaps"].can_quote and not state["stopped_asking"]:
        return "write_ai_message"
    return route_options(state)


def route_after_save_answer_before_quote(state: QuoteState) -> str:
    """R4: after answering, return to where the flow would have gone without the question."""
    ai_message = state["ai_message"]
    last_kind = ai_message["kind"] if ai_message else None

    if state["archetype_key"] is None:
        return "wait_product" if last_kind == "product_ask" else "write_ai_message"

    target = ask_or_quote(state)
    if target != "write_ai_message":
        return target

    asked = list(ai_message["keys"]) if last_kind == "gap_ask" else None
    to_ask = list(state["gaps"].next_questions)
    if asked == to_ask and state["pending_notice"] is None:
        return "wait_gap_reply"
    return "write_ai_message"


def route_options(state: QuoteState) -> str:
    """R7: draft new options, or reuse the previous options and only re-price."""
    if state["quote"] is None:
        return "generate_options"

    if state["quote_feedback"]["option_changes"]:
        return "generate_options"

    old = knowledge.archetypes()[state["quoted_archetype_key"]]
    new = knowledge.archetypes()[state["archetype_key"]]
    changes = compute_changes(old, state["quoted_answers"], new, state["answers"])
    if changes.archetype_changed:
        return "generate_options"

    only_numbers = {"quantity"} | {f["key"] for f in new["required_fields"] if not f["affects"]}
    if set(changes.changed) <= only_numbers:
        return "reuse_options"
    return "generate_options"


def route_after_price_quote(state: QuoteState) -> str:
    """R8: present a new version, or hand over to an engineer when the re-priced quote is unchanged."""
    return "save_quote_unchanged" if state["pending_output"]["kind"] == "answer" else "present_quote"


FEEDBACK_EXITS = {
    "clarify": "wait_quote_feedback",
    "revise": "pick_archetype",
    "accept": "confirm_accept",
}


def route_after_save_quote_feedback(state: QuoteState) -> str:
    """R9: route post-quote feedback by kind."""
    fb = state["quote_feedback"]
    if fb["kind"] == "end":
        return "write_ai_message"
    if (fb["kind"] == "accept" and not fb["options"]) or fb["questions"] or fb["price_changes"] or fb["engineer_requests"]:
        return "answer_after_quote"
    return FEEDBACK_EXITS[fb["kind"]]


def route_after_save_answer_after_quote(state: QuoteState) -> str:
    """R10: after answering a post-quote question, continue by feedback kind or wait again."""
    fb = state["quote_feedback"]
    if fb["kind"] == "accept" and not fb["options"]:
        return "wait_quote_feedback"
    return FEEDBACK_EXITS[fb["kind"]]


def _serde() -> JsonPlusSerializer:
    """Serializer settings shared by both checkpointers, including the classes allowed on load."""
    return JsonPlusSerializer(allowed_msgpack_modules=STATE_TYPES)


def make_checkpointer() -> InMemorySaver:
    """In-memory checkpointer, used by tests."""
    return InMemorySaver(serde=_serde())


@contextmanager
def postgres_checkpointer() -> Iterator[PostgresSaver]:
    """Postgres checkpointer; a run can resume after a restart with the same thread id."""
    url = db.connection_url(direct=True)
    with Connection.connect(url, autocommit=True, prepare_threshold=0, row_factory=dict_row) as conn:
        yield PostgresSaver(conn, serde=_serde())


def run_config(project_id: str, checkpoint_id: str | None = None, run_id: str | None = None) -> dict:
    """Config for invoke / stream / get_state: one thread per project."""
    configurable = {"thread_id": project_id}
    if checkpoint_id is not None:
        configurable["checkpoint_id"] = checkpoint_id
    config = {"configurable": configurable, "recursion_limit": RECURSION_LIMIT}
    if run_id is not None:
        config["metadata"] = {"run_id": run_id}
    return config


def build_graph(checkpointer: BaseCheckpointSaver):
    """Connect nodes and routers and compile the graph."""
    builder = StateGraph(QuoteState)
    for fn in (
        nodes.save_first_message,
        nodes.pick_archetype,
        nodes.settle_archetype,
        nodes.write_ai_message,
        nodes.save_product_ask,
        nodes.wait_product,
        nodes.save_product_reply,
        nodes.extract_answers,
        nodes.refresh_gaps,
        nodes.answer_before_quote,
        nodes.save_answer_before_quote,
        nodes.save_gap_ask,
        nodes.wait_gap_reply,
        nodes.save_gap_reply,
        nodes.generate_options,
        nodes.reuse_options,
        nodes.price_quote,
        nodes.save_quote_unchanged,
        nodes.present_quote,
        nodes.save_quote,
        nodes.wait_quote_feedback,
        nodes.classify_quote_feedback,
        nodes.save_quote_feedback,
        nodes.answer_after_quote,
        nodes.save_answer_after_quote,
        nodes.confirm_accept,
        nodes.save_accept,
        nodes.save_end,
    ):
        builder.add_node(fn.__name__, fn)

    for a, b in (
        (START, "save_first_message"),
        ("save_first_message", "pick_archetype"),
        ("save_product_ask", "wait_product"),
        ("wait_product", "save_product_reply"),
        ("save_product_reply", "pick_archetype"),
        ("extract_answers", "refresh_gaps"),
        ("answer_before_quote", "save_answer_before_quote"),
        ("save_gap_ask", "wait_gap_reply"),
        ("wait_gap_reply", "save_gap_reply"),
        ("save_gap_reply", "pick_archetype"),
        ("generate_options", "price_quote"),
        ("reuse_options", "price_quote"),
        ("present_quote", "save_quote"),
        ("save_quote", "wait_quote_feedback"),
        ("save_quote_unchanged", "wait_quote_feedback"),
        ("wait_quote_feedback", "classify_quote_feedback"),
        ("classify_quote_feedback", "save_quote_feedback"),
        ("answer_after_quote", "save_answer_after_quote"),
        ("confirm_accept", "save_accept"),
        ("save_accept", END),
        ("save_end", END),
    ):
        builder.add_edge(a, b)

    builder.add_conditional_edges("pick_archetype", route_after_pick_archetype, ["write_ai_message", "settle_archetype"])
    builder.add_conditional_edges("settle_archetype", route_after_settle_archetype, ["write_ai_message", "answer_before_quote", "extract_answers"])
    builder.add_conditional_edges(
        "refresh_gaps", route_after_refresh_gaps, ["answer_before_quote", "write_ai_message", "generate_options", "reuse_options"]
    )
    builder.add_conditional_edges(
        "save_answer_before_quote",
        route_after_save_answer_before_quote,
        ["wait_product", "wait_gap_reply", "write_ai_message", "generate_options", "reuse_options"],
    )
    builder.add_conditional_edges(
        "write_ai_message", route_after_write_ai_message, ["save_end", "save_product_ask", "save_gap_ask"]
    )
    builder.add_conditional_edges("price_quote", route_after_price_quote, ["present_quote", "save_quote_unchanged"])
    builder.add_conditional_edges(
        "save_quote_feedback",
        route_after_save_quote_feedback,
        ["answer_after_quote", "pick_archetype", "generate_options", "confirm_accept", "write_ai_message"],
    )
    builder.add_conditional_edges(
        "save_answer_after_quote",
        route_after_save_answer_after_quote,
        ["wait_quote_feedback", "pick_archetype", "generate_options", "confirm_accept"],
    )

    return builder.compile(checkpointer=checkpointer)
