"""PUT /api/projects/{id}/drafts/{draft_id}: save the salesperson's edits to a reply draft.

The model's original text is kept; edits are stored next to it. No model call and no run lock.
"""

import uuid

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from api.common import check_id
from persistence import db, drafts_db

router = APIRouter()


class EditedDraft(BaseModel):
    """Request body: the edited subject and body."""
    subject: str
    body: str


@router.put("/api/projects/{project_id}/drafts/{draft_id}")
def edit_draft(project_id: str, draft_id: str, body: EditedDraft) -> dict:
    """Store the edited version of one draft."""
    check_id(project_id)
    try:
        uuid.UUID(draft_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="draft not found") from None
    subject, text = body.subject.strip(), body.body.strip()
    if not subject or not text:
        raise HTTPException(status_code=422, detail="empty subject or body")

    with db.connect() as conn, conn.cursor() as cur:
        saved = drafts_db.update_draft(cur, project_id, draft_id, subject, text)
    if saved is None:
        raise HTTPException(status_code=404, detail="draft not found")
    return {"id": draft_id, "subject": subject, "body": text, "edited_at": saved["edited_at"]}
