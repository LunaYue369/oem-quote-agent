import uuid
from datetime import datetime, timezone

from db_fakes import PID, FakeCursor

from psycopg.types.json import Jsonb

from persistence import drafts_db

CREATED_AT = datetime(2026, 11, 9, 15, 2, 0, tzinfo=timezone.utc)
EDITED_AT = datetime(2026, 11, 13, 15, 20, 0, tzinfo=timezone.utc)
DID = str(uuid.UUID(int=4))
NOTE = {"answered": [], "confirm": [], "asks": ["数量"], "optional_asks": [], "prices": None, "left_out": [], "suggestions": []}


class ListCursor(FakeCursor):

    def __init__(self, rows):
        super().__init__()
        self.rows = rows

    def fetchall(self):
        return self.rows


def test_insert_draft():
    cur = FakeCursor((uuid.UUID(int=4), CREATED_AT))
    got = drafts_db.insert_draft(cur, PID, "q-002", "en", "写短一点", "Quote for your tracker", "Thanks ...", NOTE)
    assert got == (str(uuid.UUID(int=4)), CREATED_AT)
    sql, params = cur.executed[0]
    assert sql == ("insert into drafts (project_id, quote_id, language, instructions, subject, body, note)"
                   " values (%s, %s, %s, %s, %s, %s, %s) returning id, created_at")
    assert params[:6] == (PID, "q-002", "en", "写短一点", "Quote for your tracker", "Thanks ...")
    assert isinstance(params[6], Jsonb) and params[6].obj == NOTE


def test_update_draft():
    cur = FakeCursor((EDITED_AT,))
    assert drafts_db.update_draft(cur, PID, DID, "Quote for your tracker", "Thanks ...") == {"edited_at": EDITED_AT}
    sql, params = cur.executed[0]
    same = "subject = %(subject)s and body = %(body)s"
    assert sql == (f"update drafts set edited_subject = case when {same} then null else %(subject)s end,"
                   f" edited_body = case when {same} then null else %(body)s end,"
                   f" edited_at = case when {same} then null else now() end"
                   " where id = %(id)s and project_id = %(project_id)s returning edited_at")
    assert params == {"subject": "Quote for your tracker", "body": "Thanks ...", "id": DID, "project_id": PID}
    assert drafts_db.update_draft(FakeCursor((None,)), PID, DID, "Quote", "Thanks ...") == {"edited_at": None}
    assert drafts_db.update_draft(FakeCursor(None), PID, DID, "Quote", "Thanks ...") is None


def test_edited_latest():
    cur = FakeCursor(("Quote for your tracker", "Thanks ...", "Quote for the watch", "Hi Alex, thanks ..."))
    assert drafts_db.edited_latest(cur, PID, "en") == {
        "subject": "Quote for the watch", "body": "Hi Alex, thanks ...",
        "original_subject": "Quote for your tracker", "original_body": "Thanks ...", "seeded": False}
    sql, params = cur.executed[0]
    assert sql == ("select subject, body, edited_subject, edited_body from drafts where project_id = %s and language = %s"
                   " order by created_at desc, id desc limit 1")
    assert params == (PID, "en")
    assert drafts_db.edited_latest(FakeCursor(("Quote", "Thanks ...", None, None)), PID, "en") is None
    assert drafts_db.edited_latest(FakeCursor(None), PID, "ja") is None


def test_list_drafts():
    rows = [
        (uuid.UUID(int=4), 2, "en", "", "Quotation for ...", "Thank you ...", NOTE, CREATED_AT, None),
        (uuid.UUID(int=6), 2, "en", "写短一点", "Quote for ...", "Thanks ...", None, CREATED_AT, EDITED_AT),
    ]
    cur = ListCursor(rows)
    assert drafts_db.list_drafts(cur, PID) == [
        {"id": str(uuid.UUID(int=4)), "quote_version": 2, "language": "en", "instructions": "", "subject": "Quotation for ...",
         "body": "Thank you ...", "note": NOTE, "created_at": CREATED_AT, "edited_at": None},
        {"id": str(uuid.UUID(int=6)), "quote_version": 2, "language": "en", "instructions": "写短一点", "subject": "Quote for ...",
         "body": "Thanks ...", "note": None, "created_at": CREATED_AT, "edited_at": EDITED_AT},
    ]
    sql, params = cur.executed[0]
    assert "coalesce(d.edited_subject, d.subject), coalesce(d.edited_body, d.body)" in sql
    assert "from drafts d left join quotes q on q.id = d.quote_id" in sql
    assert sql.endswith("where d.project_id = %s order by d.created_at, d.id") and params == (PID,)
    assert drafts_db.list_drafts(ListCursor([]), PID) == []
    (before,) = drafts_db.list_drafts(ListCursor([(uuid.UUID(int=8), None, "en", "", "A few questions", "Thank you ...", NOTE, CREATED_AT, None)]), PID)
    assert before["quote_version"] is None and before["id"] == str(uuid.UUID(int=8))
