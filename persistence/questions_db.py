"""questions table: each question, price-change request or engineer hand-off found in a message."""

import psycopg


def insert_questions(
    cur: psycopg.Cursor, project_id: str, message_id: str, questions: list[dict], quote_id: str | None
) -> None:
    """Insert one row per answered question, in order."""
    for position, q in enumerate(questions, 1):
        cur.execute(
            """
            insert into questions (project_id, message_id, position, kind, asked_by, text, answer, handoff, quote_id)
            values (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            on conflict (message_id, position) do nothing
            """,
            (project_id, message_id, position, q["kind"], q["asked_by"], q["text"], q["answer"], q["handoff"], quote_id),
        )
