"""Small helpers shared by several endpoints."""

import uuid

from fastapi import HTTPException


def check_id(project_id: str) -> str:
    """Return 404 unless the project id is a valid UUID."""
    try:
        uuid.UUID(project_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="project not found") from None
    return project_id
