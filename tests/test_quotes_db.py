import uuid

from db_fakes import PID, FakeCursor, quote_and_view

from persistence import quotes_db


def test_next_version():
    cur = FakeCursor((3,))
    assert quotes_db.next_version(cur, PID) == 3
    assert cur.executed == [("select coalesce(max(version), 0) + 1 from quotes where project_id = %s", (PID,))]


def test_latest_quote_id():
    assert quotes_db.latest_quote_id(FakeCursor((uuid.UUID(int=7),)), PID) == str(uuid.UUID(int=7))
    cur = FakeCursor(None)
    assert quotes_db.latest_quote_id(cur, PID) is None
    assert cur.executed == [("select id from quotes where project_id = %s order by version desc limit 1", (PID,))]


def test_quote_id_of_version():
    assert quotes_db.quote_id_of_version(FakeCursor((uuid.UUID(int=5),)), PID, 2) == str(uuid.UUID(int=5))
    cur = FakeCursor(None)
    assert quotes_db.quote_id_of_version(cur, PID, 9) is None
    assert cur.executed == [("select id from quotes where project_id = %s and version = %s", (PID, 9))]


def test_insertquote_and_view(monkeypatch):
    quote, view = quote_and_view(monkeypatch)
    cur = FakeCursor((uuid.UUID(int=9),))
    got = quotes_db.insert_quote(cur, PID, 2, "r-002", "q-001", quote, view, None, True, "6f27d43")
    assert got == str(uuid.UUID(int=9))
    sql, params = cur.executed[0]
    assert sql.startswith("insert into quotes (project_id, version, requirement_id, supersedes_quote_id, can_quote, specs_fallback,")
    assert params[:7] == (PID, 2, "r-002", "q-001", True, True, None)
    assert params[7].obj["can_quote"] is True and isinstance(params[7].obj["gaps"], list)
    assert params[8].obj == view and params[9] == "6f27d43"


def test_mark_accepted():
    cur = FakeCursor(rowcount=1)
    assert quotes_db.mark_accepted(cur, "q-002", ["A", "B"]) == 1
    assert cur.executed == [("update quotes set accepted_options = %s, accepted_at = now() where id = %s and accepted_options is null",
                             (["A", "B"], "q-002"))]
