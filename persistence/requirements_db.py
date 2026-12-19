"""requirements table: the requirements as they stood when each quote version was issued."""

import psycopg
from psycopg.types.json import Jsonb

from persistence.jsonable import to_jsonable


def insert_requirements(cur: psycopg.Cursor, project_id: str, version: int, archetype_key: str, answers: dict) -> str:
    """Insert one requirements version and return its id."""
    cur.execute(
        "insert into requirements (project_id, version, archetype_key, answers) values (%s, %s, %s, %s) returning id",
        (project_id, version, archetype_key, Jsonb(to_jsonable(answers))),
    )
    return str(cur.fetchone()[0])
