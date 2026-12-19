"""messages table: one row per line said by the customer, the salesperson or the AI."""

import psycopg
from psycopg.types.json import Jsonb

CUSTOMER_KINDS = ("first_message", "product_reply", "gap_reply", "quote_feedback")


def insert_message(
    cur: psycopg.Cursor,
    project_id: str,
    seq: int,
    speaker: str,
    kind: str,
    text: str,
    ask_round: int | None = None,
    quote_id: str | None = None,
    meta: dict | None = None,
) -> str | None:
    """Insert one message; returns its id, or None if this line was already written (idempotent on retry)."""
    cur.execute(
        """
        insert into messages (project_id, seq, speaker, kind, text, ask_round, quote_id, meta)
        values (%s, %s, %s, %s, %s, %s, %s, %s)
        on conflict (project_id, seq) do nothing
        returning id
        """,
        (project_id, seq, speaker, kind, text, ask_round, quote_id, Jsonb(meta or {})),
    )
    row = cur.fetchone()
    if row is not None:
        return str(row[0])

    if not written_before(cur, project_id, seq, kind, text):
        raise RuntimeError(f"message {seq} of project {project_id} conflicted on insert but is missing on re-read")
    return None


def written_before(cur: psycopg.Cursor, project_id: str, seq: int, kind: str, text: str) -> bool:
    """Whether line number seq of this project was already written."""
    cur.execute("select kind, text from messages where project_id = %s and seq = %s", (project_id, seq))
    row = cur.fetchone()
    if row is None:
        return False
    if tuple(row) != (kind, text):
        raise RuntimeError(
            f"message {seq} of project {project_id} is already {tuple(row)!r} but this write is {(kind, text)!r}: seq was computed wrong"
        )
    return True


def list_messages(cur: psycopg.Cursor, project_id: str) -> list[dict]:
    """All message rows of a project with hand-off marks and quote versions."""
    cur.execute(
        "select m.seq, m.speaker, m.kind, m.text, coalesce((m.meta->>'handoff')::boolean, false), q.version, q.knowledge_version"
        " from messages m left join quotes q on q.id = m.quote_id"
        " where m.project_id = %s order by m.seq",
        (project_id,),
    )
    return [
        {"seq": seq, "speaker": speaker, "kind": kind, "text": text, "handoff": handoff, "quote_version": version, "knowledge_version": kv}
        for seq, speaker, kind, text, handoff, version, kv in cur.fetchall()
    ]
