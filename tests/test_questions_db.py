from db_fakes import PID, FakeCursor

from persistence import questions_db

SQL = ("insert into questions (project_id, message_id, position, kind, asked_by, text, answer, handoff, quote_id) "
       "values (%s, %s, %s, %s, %s, %s, %s, %s, %s) on conflict (message_id, position) do nothing")


def test_insert_questions():
    cur = FakeCursor()
    questions = [{"text": "认证费为什么要这么多", "asked_by": "customer", "kind": "question", "answer": "认证费按每个目标市场收一笔",
                  "handoff": False},
                 {"text": "模具费按 8000 报", "asked_by": "user", "kind": "price_change", "answer": "在线报价改不了价钱", "handoff": True}]
    questions_db.insert_questions(cur, PID, "m-009", questions, "q-002")
    assert cur.executed == [
        (SQL, (PID, "m-009", 1, "question", "customer", "认证费为什么要这么多", "认证费按每个目标市场收一笔", False, "q-002")),
        (SQL, (PID, "m-009", 2, "price_change", "user", "模具费按 8000 报", "在线报价改不了价钱", True, "q-002")),
    ]


def test_insert_no_questions():
    cur = FakeCursor()
    questions_db.insert_questions(cur, PID, "m-009", [], None)
    assert cur.executed == []
