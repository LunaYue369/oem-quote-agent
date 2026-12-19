"""Single entry point for graph nodes that write to the database: persist(config, kind, payload).

A node only says what happened; this module decides which tables to write. Each event is
written in one connection and one transaction.
"""

import psycopg
from langchain_core.runnables import RunnableConfig

from persistence import (
    db,
    messages_db,
    quote_feedbacks_db,
    questions_db,
    quote_options_db,
    quotes_db,
    requirements_db,
    versions,
)

KINDS = (
    "first_message",
    "product_reply",
    "gap_reply",
    "quote_feedback",
    "product_ask",
    "gap_ask",
    "quote",
    "answer_after_quote",
    "answer_before_quote",
    "confirm_accept",
    "goodbye",
)

ROUND_KINDS = ("product_ask", "product_reply", "gap_ask", "gap_reply")


def project_id(config: RunnableConfig) -> str:
    """Extract the project id from a node's config."""
    return config["configurable"]["thread_id"]


def persist(config: RunnableConfig, kind: str, payload: dict) -> None:
    """Write one event inside a single transaction."""
    if kind not in KINDS:
        raise ValueError(f"unknown write kind {kind!r}; must be one of {KINDS}")

    pid = project_id(config)

    write = HANDLERS[kind]

    with db.connect() as conn, conn.cursor() as cur:
        write(cur, pid, kind, payload)


def _write_said(cur: psycopg.Cursor, pid: str, kind: str, payload: dict) -> list[str] | None:
    """A message from the salesperson: one row per filled field (customer said / salesperson said)."""
    ask_round = payload["round"] if kind in ROUND_KINDS else None
    ids = []
    for i, row in enumerate(payload["lines"]):
        got = messages_db.insert_message(
            cur, pid, payload["seq"] + i, row["speaker"], kind, row["text"], ask_round=ask_round, quote_id=payload.get("quote_id")
        )
        if got is None:
            return None
        ids.append(got)
    return ids


def _write_message(cur: psycopg.Cursor, pid: str, kind: str, payload: dict) -> None:
    """A single AI message, plus one questions row per question it answered."""
    ask_round = payload["round"] if kind in ROUND_KINDS else None

    quote_id = quotes_db.latest_quote_id(cur, pid) if kind == "answer_after_quote" else None

    if kind == "gap_ask":
        meta = {"keys": payload["keys"], "notice": payload["notice"]}
    elif kind == "answer_after_quote":
        meta = {"handoff": payload["handoff"], "asks_which": payload["asks_which"]}
    elif kind == "answer_before_quote":
        meta = {"handoff": payload["handoff"]}
    else:
        meta = {}

    message_id = messages_db.insert_message(
        cur, pid, payload["seq"], "ai", kind, payload["text"], ask_round=ask_round, quote_id=quote_id, meta=meta
    )

    if kind in ("answer_after_quote", "answer_before_quote") and message_id is not None:
        questions_db.insert_questions(cur, pid, message_id, payload["questions"], quote_id)


def _write_quote(cur: psycopg.Cursor, pid: str, kind: str, payload: dict) -> None:
    """A new quote version: requirements, quote, options and the quote message."""
    if messages_db.written_before(cur, pid, payload["seq"], kind, payload["text"]):
        return

    version = quotes_db.next_version(cur, pid)
    previous = quotes_db.latest_quote_id(cur, pid)

    requirement_id = requirements_db.insert_requirements(cur, pid, version, payload["archetype_key"], payload["answers"])
    quote_id = quotes_db.insert_quote(
        cur,
        pid,
        version,
        requirement_id,
        previous,
        payload["quote"],
        payload["view"],
        payload["notice"],
        payload["specs_fallback"],
        versions.knowledge_version(),
    )
    quote_options_db.insert_options(cur, quote_id, payload["quote"])

    messages_db.insert_message(cur, pid, payload["seq"], "ai", kind, payload["text"], quote_id=quote_id)

    quote_feedbacks_db.fill_resulted(cur, pid, previous, quote_id)


def _write_quote_feedback(cur: psycopg.Cursor, pid: str, kind: str, payload: dict) -> None:
    """A message after a quote: the message rows plus its classification."""
    from_quote_id = quotes_db.latest_quote_id(cur, pid)

    ids = _write_said(cur, pid, kind, {**payload, "quote_id": from_quote_id})
    if ids is None:
        return
    message_id = ids[0]

    quote_feedbacks_db.insert_feedback(
        cur,
        pid,
        message_id,
        from_quote_id,
        payload["feedback_kind"],
        payload["options"],
        payload["failed"],
        payload["revise_round"],
    )


def _write_accept(cur: psycopg.Cursor, pid: str, kind: str, payload: dict) -> None:
    """Customer acceptance: the confirmation message and the accepted options."""
    quote_id = quotes_db.latest_quote_id(cur, pid)

    if messages_db.insert_message(cur, pid, payload["seq"], "ai", kind, payload["text"], quote_id=quote_id) is None:
        return

    quotes_db.mark_accepted(cur, quote_id, payload["options"])


HANDLERS = {
    "first_message": _write_said,
    "product_reply": _write_said,
    "gap_reply": _write_said,
    "quote_feedback": _write_quote_feedback,
    "product_ask": _write_message,
    "gap_ask": _write_message,
    "quote": _write_quote,
    "answer_after_quote": _write_message,
    "answer_before_quote": _write_message,
    "confirm_accept": _write_accept,
    "goodbye": _write_message,
}
