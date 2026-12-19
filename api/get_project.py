"""GET /api/projects/{id}: everything the project page needs, assembled from the project row,
the graph checkpoint, the messages table and the drafts table.
"""

from fastapi import APIRouter, HTTPException

from api import page
from api.common import check_id
from persistence import db, drafts_db, messages_db, projects_db
from quote_graph import graph

router = APIRouter()


@router.get("/api/projects/{project_id}")
def get_project(project_id: str, lang: str = "zh") -> dict:
    """Return the full project page payload."""
    check_id(project_id)
    if lang not in page.TERMS_LANGUAGES:
        raise HTTPException(status_code=422, detail="unknown lang")
    with db.connect() as conn, conn.cursor() as cur:
        project = projects_db.get_project(cur, project_id)
        records = messages_db.list_messages(cur, project_id)
        drafts = drafts_db.list_drafts(cur, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="project not found")
    checkpoint_id = project.pop("checkpoint_id")

    if checkpoint_id is None:
        state = None
    else:
        with graph.postgres_checkpointer() as saver:
            state = graph.build_graph(saver).get_state(graph.run_config(project_id, checkpoint_id)).values

    return page.project_page(project_id, project, state, records, drafts, lang)
