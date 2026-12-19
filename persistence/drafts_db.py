"""drafts table: one row per generated reply draft."""

from datetime import datetime

import psycopg
from psycopg.types.json import Jsonb


def insert_draft(
    cur: psycopg.Cursor,
    project_id: str,
    quote_id: str | None,
    language: str,
    instructions: str,
    subject: str,
    body: str,
    note: dict,
) -> tuple[str, datetime]:
    """Store a newly written draft; returns its id and creation time."""
    cur.execute(
        """
        insert into drafts (project_id, quote_id, language, instructions, subject, body, note)
        values (%s, %s, %s, %s, %s, %s, %s)
        returning id, created_at
        """,
        (project_id, quote_id, language, instructions, subject, body, Jsonb(note)),
    )
    did, created_at = cur.fetchone()
    return str(did), created_at


def update_draft(cur: psycopg.Cursor, project_id: str, draft_id: str, subject: str, body: str) -> dict | None:
    """Store the salesperson's edited subject and body next to the model's original."""
    cur.execute(
        """
        update drafts set
            edited_subject = case when subject = %(subject)s and body = %(body)s then null else %(subject)s end,
            edited_body = case when subject = %(subject)s and body = %(body)s then null else %(body)s end,
            edited_at = case when subject = %(subject)s and body = %(body)s then null else now() end
        where id = %(id)s and project_id = %(project_id)s
        returning edited_at
        """,
        {"subject": subject, "body": body, "id": draft_id, "project_id": project_id},
    )
    row = cur.fetchone()
    return {"edited_at": row[0]} if row else None


def edited_latest(cur: psycopg.Cursor, project_id: str, language: str) -> dict | None:
    """Latest draft in this language, only if it was edited; used as the base for a rewrite."""
    cur.execute(
        "select subject, body, edited_subject, edited_body from drafts where project_id = %s and language = %s"
        " order by created_at desc, id desc limit 1",
        (project_id, language),
    )
    row = cur.fetchone()
    if row is None or row[3] is None:
        return None
    return {"subject": row[2], "body": row[3], "original_subject": row[0], "original_body": row[1], "seeded": False}


def list_drafts(cur: psycopg.Cursor, project_id: str) -> list[dict]:
    """All drafts of a project with the quote version each was written against."""
    cur.execute(
        "select d.id, q.version, d.language, d.instructions, coalesce(d.edited_subject, d.subject),"
        " coalesce(d.edited_body, d.body), d.note, d.created_at, d.edited_at"
        " from drafts d left join quotes q on q.id = d.quote_id"
        " where d.project_id = %s order by d.created_at, d.id",
        (project_id,),
    )
    return [
        {
            "id": str(did),
            "quote_version": version,
            "language": language,
            "instructions": instructions,
            "subject": subject,
            "body": body,
            "note": note,
            "created_at": created_at,
            "edited_at": edited_at,
        }
        for did, version, language, instructions, subject, body, note, created_at, edited_at in cur.fetchall()
    ]
