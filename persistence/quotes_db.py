"""quotes table: one row per quote version."""

import psycopg
from psycopg.types.json import Jsonb

from persistence.jsonable import to_jsonable
from pricing.quote import Quote


def next_version(cur: psycopg.Cursor, project_id: str) -> int:
    """Next quote (and requirement) version number for a project."""
    cur.execute("select coalesce(max(version), 0) + 1 from quotes where project_id = %s", (project_id,))
    return cur.fetchone()[0]


def latest_quote_id(cur: psycopg.Cursor, project_id: str) -> str | None:
    """Id of the project's latest quote version."""
    cur.execute("select id from quotes where project_id = %s order by version desc limit 1", (project_id,))
    row = cur.fetchone()
    return None if row is None else str(row[0])


def quote_id_of_version(cur: psycopg.Cursor, project_id: str, version: int) -> str | None:
    """Id of a specific quote version."""
    cur.execute("select id from quotes where project_id = %s and version = %s", (project_id, version))
    row = cur.fetchone()
    return None if row is None else str(row[0])


def insert_quote(
    cur: psycopg.Cursor,
    project_id: str,
    version: int,
    requirement_id: str,
    supersedes_quote_id: str | None,
    quote: Quote,
    view: dict,
    notice: str | None,
    specs_fallback: bool,
    knowledge_version: str,
) -> str:
    """Insert one quote version and return its id."""
    cur.execute(
        """
        insert into quotes (project_id, version, requirement_id, supersedes_quote_id, can_quote, specs_fallback,
                            notice, final_gaps, view, knowledge_version)
        values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        returning id
        """,
        (
            project_id,
            version,
            requirement_id,
            supersedes_quote_id,
            quote.can_quote,
            specs_fallback,
            notice,
            Jsonb(to_jsonable(quote.final_gaps)),
            Jsonb(to_jsonable(view)),
            knowledge_version,
        ),
    )
    return str(cur.fetchone()[0])


def mark_accepted(cur: psycopg.Cursor, quote_id: str, options: list[str]) -> int:
    """Record which options of a quote the customer accepted."""
    cur.execute(
        "update quotes set accepted_options = %s, accepted_at = now() where id = %s and accepted_options is null",
        (options, quote_id),
    )
    return cur.rowcount
