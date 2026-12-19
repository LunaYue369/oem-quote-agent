"""POST /api/projects/{id}/drafts: write a customer-facing reply email and store it.

Before a quote exists the draft answers questions and asks for what is missing; after a quote
it is written against the quote version shown on the page.
"""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from api import page
from api.common import check_id
from persistence import db, drafts_db, messages_db, projects_db, quotes_db
from quote_graph import graph, llm, reply_draft

router = APIRouter()

DEFAULT_LANGUAGE = "en"


class DraftRequest(BaseModel):
    """Request body: optional language code and extra writing instructions."""
    language: str = ""
    instructions: str = ""
    seed_subject: str = ""
    seed_body: str = ""


@router.post("/api/projects/{project_id}/drafts")
def write_draft(project_id: str, body: DraftRequest) -> dict:
    """Write one reply draft (and customer quote sheet), store it and return it."""
    check_id(project_id)
    language = body.language.strip() or DEFAULT_LANGUAGE
    instructions = body.instructions.strip()
    with db.connect() as conn, conn.cursor() as cur:
        project = projects_db.get_project(cur, project_id)
        records = messages_db.list_messages(cur, project_id)
        previous = drafts_db.edited_latest(cur, project_id, language) if project is not None else None
    if previous is None and body.seed_body.strip():
        previous = {"subject": body.seed_subject.strip(), "body": body.seed_body.strip(),
                    "original_subject": "", "original_body": "", "seeded": True}
    if project is None:
        raise HTTPException(status_code=404, detail="project not found")

    checkpoint_id = project["checkpoint_id"]
    if checkpoint_id is None:
        raise HTTPException(status_code=409, detail="nothing said yet")
    with graph.postgres_checkpointer() as saver:
        state = graph.build_graph(saver).get_state(graph.run_config(project_id, checkpoint_id)).values

    version = page.quote_version(state, records)

    client = llm.build_llm_client()
    draft = reply_draft.reply_draft(client, state, language, instructions, llm.load_config("draft"), previous)
    if draft is None:
        raise HTTPException(status_code=502, detail="draft failed")

    with db.connect() as conn, conn.cursor() as cur:
        quote_id = None if version is None else quotes_db.quote_id_of_version(cur, project_id, version)
        draft_id, created_at = drafts_db.insert_draft(
            cur, project_id, quote_id, language, instructions, draft["subject"], draft["body"], draft["note"]
        )

    return {
        "id": draft_id,
        "quote_version": version,
        "language": language,
        "instructions": instructions,
        "subject": draft["subject"],
        "body": draft["body"],
        "note": draft["note"],
        "created_at": created_at,
        "edited_at": None,
    }
