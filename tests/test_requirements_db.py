import uuid

from db_fakes import PID, FakeCursor

from persistence import requirements_db


def test_insert_requirements():
    cur = FakeCursor((uuid.UUID(int=5),))
    answers = {"quantity": {"status": "answered", "value": 800}, "water_resistance": {"status": "unknown"}}
    assert requirements_db.insert_requirements(cur, PID, 2, "gps_tracker", answers) == str(uuid.UUID(int=5))
    sql, params = cur.executed[0]
    assert sql == "insert into requirements (project_id, version, archetype_key, answers) values (%s, %s, %s, %s) returning id"
    assert params[:3] == (PID, 2, "gps_tracker") and params[3].obj == answers
