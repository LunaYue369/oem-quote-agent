"""POST /api/projects/{id}/messages and /retry.

Both take the project's run lock, run the graph in a background thread and stream progress
to the page over Server-Sent Events. Retry resumes a crashed run from its last checkpoint.
"""

import json
import logging
import queue
import threading
import uuid
from datetime import datetime

from fastapi import APIRouter, HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.responses import StreamingResponse
from langgraph.types import Command
from pydantic import BaseModel

from api import page
from api.common import check_id
from api.run_status import status_after_run
from persistence import db, drafts_db, messages_db, projects_db
from quote_graph import fixed_text, graph
from quote_graph.state import initial_state

router = APIRouter()

logger = logging.getLogger(__name__)

CLOSED = ("accepted", "ended")


class Message(BaseModel):
    """Request body with two fields: what the customer said and what the salesperson adds."""
    customer: str
    user: str


@router.post("/api/projects/{project_id}/messages")
def send_message(project_id: str, message: Message) -> StreamingResponse:
    """Take the run lock, start the graph in a background thread and return an SSE stream."""
    reply = {"customer": message.customer.strip(), "user": message.user.strip()}
    if not (reply["customer"] or reply["user"]):
        raise HTTPException(status_code=422, detail="empty message")
    check_id(project_id)

    run_id = str(uuid.uuid4())
    with db.connect() as conn, conn.cursor() as cur:
        locked_at = projects_db.take_lock(cur, project_id, run_id, reply)
        project = projects_db.get_project(cur, project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="project not found")
        if locked_at is None:
            if project["needs_retry"]:
                raise HTTPException(status_code=409, detail="retry required")
            raise HTTPException(status_code=409, detail="agent running")
        if project["status"] in CLOSED:
            raise HTTPException(status_code=409, detail="project closed")

    events: queue.Queue = queue.Queue()
    threading.Thread(
        target=_run,
        args=(project_id, reply, project["checkpoint_id"], locked_at, events, run_id, False),
    ).start()
    return StreamingResponse(_sse(events), media_type="text/event-stream")


@router.post("/api/projects/{project_id}/retry")
def retry(project_id: str) -> StreamingResponse:
    """Resume the crashed run from its last checkpoint; streams the same events as send_message."""
    check_id(project_id)

    with db.connect() as conn, conn.cursor() as cur:
        taken = projects_db.take_retry_lock(cur, project_id)
        project = projects_db.get_project(cur, project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="project not found")
        if taken is None:
            if project["agent_running"]:
                raise HTTPException(status_code=409, detail="agent running")
            raise HTTPException(status_code=409, detail="nothing to retry")
        locked_at, run_id, run_reply = taken

    events: queue.Queue = queue.Queue()
    threading.Thread(
        target=_run,
        args=(project_id, run_reply, project["checkpoint_id"], locked_at, events, run_id, True),
    ).start()
    return StreamingResponse(_sse(events), media_type="text/event-stream")


def _run(
    project_id: str,
    reply: dict,
    checkpoint_id: str | None,
    locked_at: datetime,
    events: queue.Queue,
    run_id: str,
    retry: bool,
) -> None:
    """Background thread: run (or resume) the graph, renew the lock after each node, push progress,
    then write the project status, release the lock and push the full page.
    """
    try:
        with graph.postgres_checkpointer() as saver:
            g = graph.build_graph(saver)

            latest = _latest_of_run(g, project_id, run_id) if retry else None

            if latest is not None:
                inputs, config = None, graph.run_config(project_id, latest, run_id)
            elif checkpoint_id is None:
                inputs, config = initial_state(reply), graph.run_config(project_id, None, run_id)
            else:
                inputs, config = Command(resume=reply), graph.run_config(project_id, checkpoint_id, run_id)

            last_id = latest or checkpoint_id
            shown = None
            steps = g.stream(inputs, config, stream_mode=["updates", "checkpoints"], durability="sync")
            for mode, payload in steps:
                if mode == "updates":

                    if "__interrupt__" not in payload:

                        with db.connect() as conn, conn.cursor() as cur:
                            locked_at = projects_db.renew_lock(cur, project_id, locked_at)
                    
                        if locked_at is None:
                            steps.close()
                            events.put(("stopped", {}))
                            return

                else:
                    last_id = payload["config"]["configurable"]["checkpoint_id"]
                
                    tip = fixed_text.progress(payload["next"][0], fixed_text.SALES_LANGUAGE) if payload["next"] else None
                    if tip and tip != shown:
                        events.put(("progress", {"text": tip}))
                        shown = tip

            snapshot = g.get_state(graph.run_config(project_id, last_id))
            status = status_after_run(snapshot)

        with db.connect() as conn, conn.cursor() as cur:
            finished = projects_db.finish_run(cur, project_id, status, locked_at, last_id)
            if finished:
                project = projects_db.get_project(cur, project_id)
                project.pop("checkpoint_id")
                records = messages_db.list_messages(cur, project_id)
                drafts = drafts_db.list_drafts(cur, project_id)
        if not finished:
            events.put(("stopped", {}))
            return

        events.put(("done", page.project_page(project_id, project, snapshot.values, records, drafts, fixed_text.SALES_LANGUAGE)))
    except Exception:
        logger.exception("run crashed for project %s, run_id %s", project_id, run_id)
        _release(project_id, locked_at)
        events.put(("failed", {}))
    finally:
        events.put(None)


def _latest_of_run(g, project_id: str, run_id: str) -> str | None:
    """Id of the latest checkpoint written by this run, or None if it saved nothing."""
    history = g.get_state_history(graph.run_config(project_id), filter={"run_id": run_id}, limit=1)
    snapshot = next(iter(history), None)
    return snapshot.config["configurable"]["checkpoint_id"] if snapshot else None


def _release(project_id: str, locked_at: datetime) -> None:
    """Release the run lock after a crash; a failure here is only logged because the lock expires on its own."""
    try:
        with db.connect() as conn, conn.cursor() as cur:
            projects_db.release_lock(cur, project_id, locked_at)
    except Exception:
        logger.exception("releasing the lock after a crashed run also failed for project %s; the lock expires by itself after 5 minutes", project_id)


def _sse(events: queue.Queue):
    """Yield queued events in SSE format until a None sentinel arrives."""
    while (item := events.get()) is not None:
        name, data = item
        yield f"event: {name}\ndata: {json.dumps(jsonable_encoder(data), ensure_ascii=False)}\n\n"
