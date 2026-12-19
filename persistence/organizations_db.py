"""organizations table: list and create customer organizations."""

import psycopg


def list_organizations(cur: psycopg.Cursor) -> list[dict]:
    """All organizations sorted by name."""
    cur.execute("select id, name from organizations order by lower(name)")
    return [{"id": str(oid), "name": name} for oid, name in cur.fetchall()]


def create_organization(cur: psycopg.Cursor, name: str) -> tuple[dict, bool]:
    """Create an organization, or return the existing one with the same name."""
    cur.execute(
        "insert into organizations (name) values (%s) on conflict (lower(name)) do nothing returning id, name",
        (name,),
    )
    row = cur.fetchone()
    if row is not None:
        return {"id": str(row[0]), "name": row[1]}, True

    cur.execute("select id, name from organizations where lower(name) = lower(%s)", (name,))
    oid, existing = cur.fetchone()
    return {"id": str(oid), "name": existing}, False
