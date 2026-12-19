"""PATCH /api/projects/{id}: rename a project."""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from api.common import check_id
from persistence import db, projects_db

router = APIRouter()


class NewTitle(BaseModel):
    """Request body: {"title": ...}."""
    title: str


@router.patch("/api/projects/{project_id}")
def rename_project(project_id: str, body: NewTitle) -> dict:
    """Change the project title."""
    check_id(project_id)
    title = body.title.strip()
    if not title:
        raise HTTPException(status_code=422, detail="empty title")

    with db.connect() as conn, conn.cursor() as cur:
        found = projects_db.rename_project(cur, project_id, title)
    if not found:
        raise HTTPException(status_code=404, detail="project not found")
    return {"id": project_id, "title": title}
