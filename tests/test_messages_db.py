import uuid

import pytest

from persistence import messages_db

PID = "3f2a9c1e-7b4d-4c1a-9e2f-0a1b2c3d4e5f"
NEW_ID = uuid.UUID(int=11)


class FakeCursor:

    def __init__(self, existing=None):
        self.existing = existing
        self.executed = []

    def execute(self, sql, params):
        self.executed.append((" ".join(sql.split()), params))

    def fetchone(self):
        if self.executed[-1][0].startswith("insert"):
            return None if self.existing else (NEW_ID,)
        return self.existing


@pytest.mark.parametrize(
    "kind, speaker",
    [
        ("first_message", "customer"),
        ("product_reply", "customer"),
        ("gap_reply", "customer"),
        ("gap_reply", "user"),
        ("quote_feedback", "customer"),
        ("product_ask", "ai"),
        ("gap_ask", "ai"),
        ("goodbye", "ai"),
    ],
)
def test_new_row(kind, speaker):
    cur = FakeCursor()
    assert messages_db.insert_message(cur, PID, 3, speaker, kind, "白牌，直接量产，500 台", ask_round=1, meta={"keys": ["quantity"]}) == str(NEW_ID)
    assert len(cur.executed) == 1
    sql, params = cur.executed[0]
    assert sql.startswith("insert into messages") and sql.endswith("on conflict (project_id, seq) do nothing returning id")
    assert params[:7] == (PID, 3, speaker, kind, "白牌，直接量产，500 台", 1, None)
    assert params[7].obj == {"keys": ["quantity"]}


def test_quote_id_passed():
    cur = FakeCursor()
    messages_db.insert_message(cur, PID, 7, "customer", "quote_feedback", "数量改成 800 台", quote_id="q-001")
    assert cur.executed[0][1][5:7] == (None, "q-001")


def test_meta_none_is_empty():
    cur = FakeCursor()
    messages_db.insert_message(cur, PID, 1, "customer", "first_message", "我要做个定位手表")
    assert cur.executed[0][1][7].obj == {}


def test_rerun_same_line_skipped():
    cur = FakeCursor(existing=("gap_reply", "白牌，直接量产，500 台"))
    assert messages_db.insert_message(cur, PID, 3, "customer", "gap_reply", "白牌，直接量产，500 台", ask_round=1) is None
    assert cur.executed[1] == ("select kind, text from messages where project_id = %s and seq = %s", (PID, 3))


@pytest.mark.parametrize(
    "existing",
    [
        ("gap_ask", "想先确认几件事：..."),
        ("gap_reply", "500 台"),
    ],
)
def test_seq_taken_by_another_line(existing):
    cur = FakeCursor(existing=existing)
    with pytest.raises(RuntimeError, match="seq was computed wrong"):
        messages_db.insert_message(cur, PID, 3, "customer", "gap_reply", "白牌，直接量产，500 台", ask_round=1)


@pytest.mark.parametrize(
    "existing, expect",
    [
        (None, False),
        (("quote", "报价：A 方案 NW-PT30，..."), True),
    ],
)
def test_written_before(existing, expect):
    cur = FakeCursor(existing=existing)
    assert messages_db.written_before(cur, PID, 6, "quote", "报价：A 方案 NW-PT30，...") is expect
    assert cur.executed == [("select kind, text from messages where project_id = %s and seq = %s", (PID, 6))]


def test_written_before_other_line():
    cur = FakeCursor(existing=("gap_ask", "想先确认几件事：..."))
    with pytest.raises(RuntimeError, match="seq was computed wrong"):
        messages_db.written_before(cur, PID, 6, "quote", "报价：A 方案 NW-PT30，...")


def test_conflict_but_gone():
    class Gone(FakeCursor):
        def fetchone(self):
            return None

    with pytest.raises(RuntimeError, match="missing on re-read"):
        messages_db.insert_message(Gone(), PID, 3, "customer", "gap_reply", "500 台", ask_round=1)


class ListCursor:

    def __init__(self, rows):
        self.rows = rows
        self.executed = []

    def execute(self, sql, params):
        self.executed.append((" ".join(sql.split()), params))

    def fetchall(self):
        return self.rows


def test_list_messages():
    cur = ListCursor(
        [
            (1, "customer", "first_message", "我要做个定位手表", False, None, None),
            (2, "user", "first_message", "先按 500 台报", False, None, None),
            (3, "ai", "quote", "报价：A 方案 NW-PT30，...", False, 1, "6d9a4e9"),
            (4, "ai", "answer_after_quote", "这个问题已转给工程师，等待回复。", True, 1, "6d9a4e9"),
        ]
    )
    assert messages_db.list_messages(cur, PID) == [
        {"seq": 1, "speaker": "customer", "kind": "first_message", "text": "我要做个定位手表", "handoff": False,
         "quote_version": None, "knowledge_version": None},
        {"seq": 2, "speaker": "user", "kind": "first_message", "text": "先按 500 台报", "handoff": False,
         "quote_version": None, "knowledge_version": None},
        {"seq": 3, "speaker": "ai", "kind": "quote", "text": "报价：A 方案 NW-PT30，...", "handoff": False, "quote_version": 1,
         "knowledge_version": "6d9a4e9"},
        {"seq": 4, "speaker": "ai", "kind": "answer_after_quote", "text": "这个问题已转给工程师，等待回复。", "handoff": True,
         "quote_version": 1, "knowledge_version": "6d9a4e9"},
    ]
    sql, params = cur.executed[0]
    assert "coalesce((m.meta->>'handoff')::boolean, false)" in sql
    assert "from messages m left join quotes q on q.id = m.quote_id" in sql
    assert sql.endswith("where m.project_id = %s order by m.seq")
    assert params == (PID,)
