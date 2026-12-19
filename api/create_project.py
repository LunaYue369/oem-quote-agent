"""POST /api/projects: create a quote project and return its id."""

import uuid

import psycopg
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from persistence import db, projects_db

router = APIRouter()


class NewProject(BaseModel):
    """Request body: a title plus an optional organization id."""
    title: str
    org_id: str | None = None


@router.post("/api/projects", status_code=201)
def create_project(body: NewProject) -> dict:
    """Create a project row."""
    title = body.title.strip()
    if not title:
        raise HTTPException(status_code=422, detail="empty title")

    if body.org_id is not None:
        try:
            uuid.UUID(body.org_id)
        except ValueError:
            raise HTTPException(status_code=422, detail="organization not found") from None

    try:
        with db.connect() as conn, conn.cursor() as cur:
            return {"id": projects_db.create_project(cur, title, body.org_id)}
    except psycopg.errors.ForeignKeyViolation:
        raise HTTPException(status_code=422, detail="organization not found") from None
