"""GET /api/organizations: all customer organizations, for the new-project form."""

from fastapi import APIRouter

from persistence import db, organizations_db

router = APIRouter()


@router.get("/api/organizations")
def list_organizations() -> list[dict]:
    """Return every organization, sorted by name."""
    with db.connect() as conn, conn.cursor() as cur:
        return organizations_db.list_organizations(cur)
