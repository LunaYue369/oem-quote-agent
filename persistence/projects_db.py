"""projects table: create, rename, list and read projects, plus the run lock that keeps
two graph runs from overlapping on one project.
"""

from datetime import datetime

import psycopg
from psycopg.types.json import Jsonb


def create_project(cur: psycopg.Cursor, title: str, org_id: str | None = None, created_by_user_id: str | None = None) -> str:
    """Insert a project row and return its id."""
    cur.execute(
        "insert into projects (title, org_id, created_by_user_id) values (%s, %s, %s) returning id",
        (title, org_id, created_by_user_id),
    )
    (new_id,) = cur.fetchone()
    return str(new_id)


def rename_project(cur: psycopg.Cursor, project_id: str, title: str) -> bool:
    """Change the project title."""
    cur.execute("update projects set title = %s where id = %s", (title, project_id))
    return cur.rowcount == 1


def list_projects(cur: psycopg.Cursor) -> list[dict]:
    """All projects, most recently active first."""
    cur.execute(
        "select p.id, p.title, o.id, o.name, p.status,"
        " p.running_since is not null and p.running_since > now() - %s::interval, p.run_id is not null,"
        " p.updated_at, p.created_at"
        " from projects p left join organizations o on o.id = p.org_id"
        " order by p.updated_at desc, p.created_at desc",
        (LOCK_TIMEOUT,),
    )
    out = []
    for pid, title, org_id, org_name, status, agent_running, has_run, updated_at, created_at in cur.fetchall():
        out.append(
            {
                "id": str(pid),
                "title": title,
                "org": {"id": str(org_id), "name": org_name} if org_id else None,
                "status": status,
                "agent_running": agent_running,
                "needs_retry": has_run and not agent_running,
                "updated_at": updated_at,
                "created_at": created_at,
            }
        )
    return out


# Run lock: projects.running_since holds the time the lock was last taken or renewed.
# A project counts as running while now() - running_since < LOCK_TIMEOUT, so a crashed
# run releases itself after the timeout instead of leaving a stale boolean behind.
LOCK_TIMEOUT = "5 minutes"

def get_project(cur: psycopg.Cursor, project_id: str) -> dict | None:
    """Read one project: title, organization, status, whether a run is in progress or needs a retry."""
    cur.execute(
        "select p.status, p.running_since is not null and p.running_since > now() - %s::interval, p.checkpoint_id,"
        " p.run_id is not null, p.run_reply, p.retry_count, p.title, o.id, o.name"
        " from projects p left join organizations o on o.id = p.org_id where p.id = %s",
        (LOCK_TIMEOUT, project_id),
    )
    row = cur.fetchone()
    if row is None:
        return None
    status, agent_running, checkpoint_id, has_run, run_reply, retry_count, title, org_id, org_name = row
    return {
        "title": title,
        "org": {"id": str(org_id), "name": org_name} if org_id else None,
        "status": status,
        "agent_running": agent_running,
        "needs_retry": has_run and not agent_running,
        "run_reply": run_reply,
        "retry_count": retry_count,
        "checkpoint_id": checkpoint_id,
    }


def take_lock(cur: psycopg.Cursor, project_id: str, run_id: str, run_reply: dict) -> datetime | None:
    """Take the run lock before a graph run; fails if another run holds a live lock."""
    cur.execute(
        "update projects set running_since = now(), run_id = %s, run_reply = %s"
        " where id = %s and (running_since is null or running_since <= now() - %s::interval) and run_id is null"
        " returning running_since",
        (run_id, Jsonb(run_reply), project_id, LOCK_TIMEOUT),
    )
    row = cur.fetchone()
    return row[0] if row else None


def take_retry_lock(cur: psycopg.Cursor, project_id: str) -> tuple[datetime, str, dict] | None:
    """Take the lock to resume a crashed run and bump its retry counter."""
    cur.execute(
        "update projects set running_since = now(), retry_count = retry_count + 1"
        " where id = %s and (running_since is null or running_since <= now() - %s::interval) and run_id is not null"
        " returning running_since, run_id, run_reply",
        (project_id, LOCK_TIMEOUT),
    )
    row = cur.fetchone()
    if row is None:
        return None
    locked_at, run_id, run_reply = row
    return locked_at, str(run_id), run_reply


def renew_lock(cur: psycopg.Cursor, project_id: str, locked_at: datetime) -> datetime | None:
    """Renew the lock after each node, so the timeout measures inactivity rather than total run time."""
    cur.execute(
        "update projects set running_since = now() where id = %s and running_since = %s returning running_since",
        (project_id, locked_at),
    )
    row = cur.fetchone()
    return row[0] if row else None


def finish_run(cur: psycopg.Cursor, project_id: str, status: str, locked_at: datetime, checkpoint_id: str) -> bool:
    """After a normal run: write status and last checkpoint id, release the lock, reset retry state."""
    cur.execute(
        "update projects set status = %s, checkpoint_id = %s, running_since = null, run_id = null, run_reply = null, retry_count = 0,"
        " updated_at = now()"
        " where id = %s and running_since = %s",
        (status, checkpoint_id, project_id, locked_at),
    )
    return cur.rowcount == 1


def release_lock(cur: psycopg.Cursor, project_id: str, locked_at: datetime) -> bool:
    """After a crash: release the lock but keep the run id so the run can be retried."""
    cur.execute(
        "update projects set running_since = null where id = %s and running_since = %s",
        (project_id, locked_at),
    )
    return cur.rowcount == 1
