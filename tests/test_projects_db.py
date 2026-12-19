import uuid
from datetime import datetime, timezone

import pytest

from persistence import projects_db


class FakeCursor:

    def __init__(self, new_id):
        self.new_id = new_id
        self.executed = []

    def execute(self, sql, params):
        self.executed.append((sql, params))

    def fetchone(self):
        return (self.new_id,)


ORG = "6c1d8e2a-4b7f-4e09-a3d5-1f2e3d4c5b6a"


@pytest.mark.parametrize(
    "args, params",
    [
        (("Heron 定位手表", ORG, "u-001"), ("Heron 定位手表", ORG, "u-001")),
        (("Heron 定位手表", ORG), ("Heron 定位手表", ORG, None)),
        (("Tom 的宠物定位器",), ("Tom 的宠物定位器", None, None)),
    ],
)
def test_create_project(args, params):
    cur = FakeCursor(uuid.UUID("3f2a9c1e-7b4d-4c1a-9e2f-0a1b2c3d4e5f"))
    assert projects_db.create_project(cur, *args) == "3f2a9c1e-7b4d-4c1a-9e2f-0a1b2c3d4e5f"
    assert cur.executed == [("insert into projects (title, org_id, created_by_user_id) values (%s, %s, %s) returning id", params)]


@pytest.mark.parametrize(
    "rowcount, expected",
    [
        (1, True),
        (0, False),
    ],
)
def test_rename_project(rowcount, expected):
    cur = FakeCursor(None)
    cur.rowcount = rowcount
    assert projects_db.rename_project(cur, "3f2a9c1e-7b4d-4c1a-9e2f-0a1b2c3d4e5f", "Heron 定位手表（第二版 PRD）") is expected
    assert cur.executed == [
        ("update projects set title = %s where id = %s", ("Heron 定位手表（第二版 PRD）", "3f2a9c1e-7b4d-4c1a-9e2f-0a1b2c3d4e5f"))
    ]


class ListCursor(FakeCursor):

    def __init__(self, rows):
        super().__init__(None)
        self.rows = rows

    def fetchall(self):
        return self.rows


UPDATED_AT = datetime(2026, 11, 3, 14, 20, 5, 123456, tzinfo=timezone.utc)
CREATED_AT = datetime(2026, 11, 3, 10, 5, 0, 654321, tzinfo=timezone.utc)


def test_list_projects():
    cur = ListCursor(
        [
            (uuid.UUID("3f2a9c1e-7b4d-4c1a-9e2f-0a1b2c3d4e5f"), "Heron 定位手表", uuid.UUID(ORG), "Heron",
             "wait_quote_feedback", False, False, UPDATED_AT, CREATED_AT),
            (uuid.UUID("7b4d0e55-1a2b-4c3d-8e9f-0a1b2c3d4e5f"), "Tom 的宠物定位器", None, None,
             "new", False, True, CREATED_AT, CREATED_AT),
            (uuid.UUID("9a8b7c6d-1a2b-4c3d-8e9f-0a1b2c3d4e5f"), "Acme 空气传感节点", uuid.UUID(ORG), "Acme Devices Inc.",
             "wait_gap_reply", True, True, CREATED_AT, CREATED_AT),
        ]
    )
    assert projects_db.list_projects(cur) == [
        {"id": "3f2a9c1e-7b4d-4c1a-9e2f-0a1b2c3d4e5f", "title": "Heron 定位手表", "org": {"id": ORG, "name": "Heron"},
         "status": "wait_quote_feedback", "agent_running": False, "needs_retry": False,
         "updated_at": UPDATED_AT, "created_at": CREATED_AT},
        {"id": "7b4d0e55-1a2b-4c3d-8e9f-0a1b2c3d4e5f", "title": "Tom 的宠物定位器", "org": None,
         "status": "new", "agent_running": False, "needs_retry": True,
         "updated_at": CREATED_AT, "created_at": CREATED_AT},
        {"id": "9a8b7c6d-1a2b-4c3d-8e9f-0a1b2c3d4e5f", "title": "Acme 空气传感节点", "org": {"id": ORG, "name": "Acme Devices Inc."},
         "status": "wait_gap_reply", "agent_running": True, "needs_retry": False,
         "updated_at": CREATED_AT, "created_at": CREATED_AT},
    ]
    sql, params = cur.executed[0]
    assert "from projects p left join organizations o on o.id = p.org_id" in sql
    assert "p.running_since > now() - %s::interval, p.run_id is not null" in sql
    assert sql.endswith(" order by p.updated_at desc, p.created_at desc")
    assert params == ("5 minutes",)


def test_list_projects_empty():
    assert projects_db.list_projects(ListCursor([])) == []


CHECKPOINT_ID = "1f0b4c31-7e2a-6d18-8003-9c4e2b7fa635"
RUN_ID = "9b2d7e41-3c5a-4f80-a1e6-2d7c9f0b5a13"
TEXT = {"customer": "白牌，直接量产，500 台", "user": ""}


class RowCursor(FakeCursor):

    def __init__(self, row):
        super().__init__(None)
        self.row = row

    def fetchone(self):
        return self.row


@pytest.mark.parametrize(
    "row, expected",
    [
        (None, None),
        (
            ("wait_gap_reply", False, CHECKPOINT_ID, False, None, 0, "Heron 定位手表", uuid.UUID(ORG), "Heron"),
            {"title": "Heron 定位手表", "org": {"id": ORG, "name": "Heron"},
             "status": "wait_gap_reply", "agent_running": False, "needs_retry": False, "run_reply": None, "retry_count": 0, "checkpoint_id": CHECKPOINT_ID},
        ),
        (
            ("wait_gap_reply", True, CHECKPOINT_ID, True, TEXT, 0, "Heron 定位手表", uuid.UUID(ORG), "Heron"),
            {"title": "Heron 定位手表", "org": {"id": ORG, "name": "Heron"},
             "status": "wait_gap_reply", "agent_running": True, "needs_retry": False, "run_reply": TEXT, "retry_count": 0, "checkpoint_id": CHECKPOINT_ID},
        ),
        (
            ("wait_gap_reply", False, CHECKPOINT_ID, True, TEXT, 3, "Heron 定位手表", uuid.UUID(ORG), "Heron"),
            {"title": "Heron 定位手表", "org": {"id": ORG, "name": "Heron"},
             "status": "wait_gap_reply", "agent_running": False, "needs_retry": True, "run_reply": TEXT, "retry_count": 3, "checkpoint_id": CHECKPOINT_ID},
        ),
        (
            ("new", False, None, False, None, 0, "Tom 的宠物定位器", None, None),
            {"title": "Tom 的宠物定位器", "org": None,
             "status": "new", "agent_running": False, "needs_retry": False, "run_reply": None, "retry_count": 0, "checkpoint_id": None},
        ),
        (
            ("new", False, None, True, {"customer": "我要做个定位手表", "user": ""}, 0, "Tom 的宠物定位器", None, None),
            {"title": "Tom 的宠物定位器", "org": None,
             "status": "new", "agent_running": False, "needs_retry": True, "run_reply": {"customer": "我要做个定位手表", "user": ""}, "retry_count": 0, "checkpoint_id": None},
        ),
    ],
)
def test_get_project(row, expected):
    cur = RowCursor(row)
    assert projects_db.get_project(cur, "3f2a9c1e-7b4d-4c1a-9e2f-0a1b2c3d4e5f") == expected
    sql, params = cur.executed[0]
    assert "p.running_since > now() - %s::interval, p.checkpoint_id, p.run_id is not null, p.run_reply, p.retry_count" in sql
    assert "from projects p left join organizations o on o.id = p.org_id where p.id = %s" in sql
    assert params == ("5 minutes", "3f2a9c1e-7b4d-4c1a-9e2f-0a1b2c3d4e5f")


LOCKED_AT = datetime(2026, 10, 29, 14, 6, 0, 123456, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    "row, expected",
    [
        ((LOCKED_AT,), LOCKED_AT),
        (None, None),
    ],
)
def test_take_lock(row, expected):
    cur = RowCursor(row)
    assert projects_db.take_lock(cur, "3f2a9c1e-7b4d-4c1a-9e2f-0a1b2c3d4e5f", RUN_ID, TEXT) == expected
    sql, params = cur.executed[0]
    assert sql.startswith("update projects set running_since = now(), run_id = %s, run_reply = %s")
    assert "(running_since is null or running_since <= now() - %s::interval) and run_id is null" in sql
    assert sql.endswith(" returning running_since")
    assert params[0] == RUN_ID and params[1].obj == TEXT and params[2:] == ("3f2a9c1e-7b4d-4c1a-9e2f-0a1b2c3d4e5f", "5 minutes")


RETRY_AT = datetime(2026, 10, 29, 14, 12, 0, 654321, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    "row, expected",
    [
        ((RETRY_AT, uuid.UUID(RUN_ID), TEXT), (RETRY_AT, RUN_ID, TEXT)),
        (None, None),
    ],
)
def test_take_retry_lock(row, expected):
    cur = RowCursor(row)
    assert projects_db.take_retry_lock(cur, "3f2a9c1e-7b4d-4c1a-9e2f-0a1b2c3d4e5f") == expected
    sql, params = cur.executed[0]
    assert sql.startswith("update projects set running_since = now(), retry_count = retry_count + 1 where")
    assert "(running_since is null or running_since <= now() - %s::interval) and run_id is not null" in sql
    assert sql.endswith(" returning running_since, run_id, run_reply")
    assert params == ("3f2a9c1e-7b4d-4c1a-9e2f-0a1b2c3d4e5f", "5 minutes")


RENEWED_AT = datetime(2026, 10, 29, 14, 6, 20, 345678, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    "row, expected",
    [
        ((RENEWED_AT,), RENEWED_AT),
        (None, None),
    ],
)
def test_renew_lock(row, expected):
    cur = RowCursor(row)
    assert projects_db.renew_lock(cur, "3f2a9c1e-7b4d-4c1a-9e2f-0a1b2c3d4e5f", LOCKED_AT) == expected
    assert cur.executed == [
        (
            "update projects set running_since = now() where id = %s and running_since = %s returning running_since",
            ("3f2a9c1e-7b4d-4c1a-9e2f-0a1b2c3d4e5f", LOCKED_AT),
        )
    ]


class UpdateCursor(FakeCursor):

    def __init__(self, rowcount):
        super().__init__(None)
        self.rowcount = rowcount


@pytest.mark.parametrize(
    "rowcount, expected",
    [
        (1, True),
        (0, False),
    ],
)
def test_finish_run(rowcount, expected):
    cur = UpdateCursor(rowcount)
    assert projects_db.finish_run(cur, "3f2a9c1e-7b4d-4c1a-9e2f-0a1b2c3d4e5f", "wait_gap_reply", LOCKED_AT, CHECKPOINT_ID) is expected
    assert cur.executed == [
        (
            "update projects set status = %s, checkpoint_id = %s, running_since = null, run_id = null, run_reply = null, retry_count = 0,"
            " updated_at = now()"
            " where id = %s and running_since = %s",
            ("wait_gap_reply", CHECKPOINT_ID, "3f2a9c1e-7b4d-4c1a-9e2f-0a1b2c3d4e5f", LOCKED_AT),
        )
    ]


@pytest.mark.parametrize(
    "rowcount, expected",
    [
        (1, True),
        (0, False),
    ],
)
def test_release_lock(rowcount, expected):
    cur = UpdateCursor(rowcount)
    assert projects_db.release_lock(cur, "3f2a9c1e-7b4d-4c1a-9e2f-0a1b2c3d4e5f", LOCKED_AT) is expected
    assert cur.executed == [
        (
            "update projects set running_since = null where id = %s and running_since = %s",
            ("3f2a9c1e-7b4d-4c1a-9e2f-0a1b2c3d4e5f", LOCKED_AT),
        )
    ]
