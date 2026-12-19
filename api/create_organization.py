"""POST /api/organizations: create a customer organization."""

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel

from persistence import db, organizations_db

router = APIRouter()


class NewOrganization(BaseModel):
    """Request body: {"name": ...}."""
    name: str


@router.post("/api/organizations")
def create_organization(body: NewOrganization, response: Response) -> dict:
    """Create an organization, or return the existing one with the same name (case-insensitive)."""
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="empty name")

    with db.connect() as conn, conn.cursor() as cur:
        org, created = organizations_db.create_organization(cur, name)
    response.status_code = 201 if created else 200
    return org
