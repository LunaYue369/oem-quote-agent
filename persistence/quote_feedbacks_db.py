"""quote_feedbacks table: how each message after a quote was classified."""

import psycopg

REVISE_KIND = "revise"


def fill_resulted(cur: psycopg.Cursor, project_id: str, from_quote_id: str | None, resulted_quote_id: str) -> int:
    """Link the feedback that triggered a new quote version to that version."""
    if from_quote_id is None:
        return 0
    cur.execute(
        """
        update quote_feedbacks set resulted_quote_id = %s
        where project_id = %s and from_quote_id = %s and kind = %s and resulted_quote_id is null
        """,
        (resulted_quote_id, project_id, from_quote_id, REVISE_KIND),
    )
    return cur.rowcount


def insert_feedback(
    cur: psycopg.Cursor,
    project_id: str,
    message_id: str,
    from_quote_id: str,
    kind: str,
    options: list[str],
    failed: bool,
    revise_round: int | None,
) -> str:
    """Record the classification of one post-quote message."""
    cur.execute(
        """
        insert into quote_feedbacks (project_id, message_id, from_quote_id, kind, options, failed, revise_round)
        values (%s, %s, %s, %s, %s, %s, %s)
        returning id
        """,
        (project_id, message_id, from_quote_id, kind, options, failed, revise_round),
    )
    return str(cur.fetchone()[0])
