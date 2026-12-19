import uuid

from db_fakes import PID, FakeCursor

from persistence import quote_feedbacks_db


def test_fill_resulted():
    cur = FakeCursor(rowcount=1)
    assert quote_feedbacks_db.fill_resulted(cur, PID, "q-001", "q-002") == 1
    sql, params = cur.executed[0]
    assert sql == ("update quote_feedbacks set resulted_quote_id = %s where project_id = %s and from_quote_id = %s "
                   "and kind = %s and resulted_quote_id is null")
    assert params == ("q-002", PID, "q-001", "revise")


def test_fill_resulted_first_quote():
    cur = FakeCursor()
    assert quote_feedbacks_db.fill_resulted(cur, PID, None, "q-001") == 0
    assert cur.executed == []


def test_insert_feedback():
    cur = FakeCursor((uuid.UUID(int=4),))
    got = quote_feedbacks_db.insert_feedback(cur, PID, "m-007", "q-001", "revise", [], False, 1)
    assert got == str(uuid.UUID(int=4))
    sql, params = cur.executed[0]
    assert sql == ("insert into quote_feedbacks (project_id, message_id, from_quote_id, kind, options, failed, revise_round) "
                   "values (%s, %s, %s, %s, %s, %s, %s) returning id")
    assert params == (PID, "m-007", "q-001", "revise", [], False, 1)
