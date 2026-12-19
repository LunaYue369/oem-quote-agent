"""GET /api/projects: all projects, most recently active first."""

from fastapi import APIRouter

from persistence import db, projects_db

router = APIRouter()


@router.get("/api/projects")
def list_projects() -> list[dict]:
    """Return every project with the fields the list page shows."""
    with db.connect() as conn, conn.cursor() as cur:
        return projects_db.list_projects(cur)
