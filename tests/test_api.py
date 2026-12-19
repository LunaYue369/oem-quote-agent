import contextlib
import uuid
from datetime import datetime, timezone

import psycopg
import pytest
from fastapi.testclient import TestClient
from langgraph.types import Command

from api import page
from api.app import app
from persistence import db, drafts_db, messages_db, organizations_db, projects_db, quotes_db
from quote_graph import customer_sheet, graph, reply_draft
from quote_graph.graph import build_graph, make_checkpointer, run_config
from quote_graph.state import initial_state
import test_graph
from test_graph import ONE_SHOT, Fake

PID = "3f2a9c1e-7b4d-4c1a-9e2f-0a1b2c3d4e5f"
ORG = "6c1d8e2a-4b7f-4e09-a3d5-1f2e3d4c5b6a"
Heron = "0e9f8a7b-1c2d-4e3f-8a9b-0c1d2e3f4a5b"
TITLE = "Heron 定位手表"
Heron_ORG = {"id": Heron, "name": "Heron"}
DRAFT_AT = datetime(2026, 11, 9, 15, 2, 0, tzinfo=timezone.utc)


@pytest.fixture
def fake(monkeypatch):
    monkeypatch.setattr(test_graph, "PROJECT", PID)
    f = Fake()
    f.install(monkeypatch)
    return f


class Env:

    def __init__(self, monkeypatch):
        self.projects = {}
        self.created = []
        self.fake = None
        self.orgs = {}
        self.saver = make_checkpointer()

        class FakeConn:
            def cursor(self):
                return contextlib.nullcontext(None)

        @contextlib.contextmanager
        def fake_connect(**kwargs):
            yield FakeConn()

        @contextlib.contextmanager
        def fake_checkpointer():
            yield self.saver

        def fake_create(cur, title, org_id=None):
            if org_id is not None:
                try:
                    uuid.UUID(org_id)
                except ValueError:
                    raise psycopg.errors.InvalidTextRepresentation("invalid input syntax for type uuid") from None
            if org_id is not None and org_id not in self.orgs:
                raise psycopg.errors.ForeignKeyViolation("projects_org_id_fkey")
            self.created.append((title, org_id))
            self.projects[PID] = {"status": "new", "agent_running": False, "checkpoint_id": None}
            return PID

        def fake_create_org(cur, name):
            for oid, existing in self.orgs.items():
                if existing.lower() == name.lower():
                    return {"id": oid, "name": existing}, False
            self.orgs[ORG] = name
            return {"id": ORG, "name": name}, True

        monkeypatch.setattr(db, "connect", fake_connect)
        monkeypatch.setattr(projects_db, "create_project", fake_create)
        monkeypatch.setattr(organizations_db, "create_organization", fake_create_org)
        monkeypatch.setattr(
            organizations_db, "list_organizations", lambda cur: [{"id": k, "name": v} for k, v in self.orgs.items()]
        )
        self.looked_up = []
        monkeypatch.setattr(
            projects_db,
            "get_project",
            lambda cur, pid: (
                self.looked_up.append(pid),
                {"title": TITLE, "org": Heron_ORG, **self.projects[pid]} if pid in self.projects else None,
            )[1],
        )
        monkeypatch.setattr(
            messages_db, "list_messages", lambda cur, pid: _records(self.fake.persisted) if self.fake and pid in self.projects else []
        )
        monkeypatch.setattr(graph, "postgres_checkpointer", fake_checkpointer)
        self.drafts = []
        self.inserted = []
        monkeypatch.setattr(drafts_db, "list_drafts", lambda cur, pid: list(self.drafts) if pid in self.projects else [])

        def fake_insert_draft(cur, pid, quote_id, language, instructions, subject, body, note):
            self.inserted.append((quote_id, language, instructions, subject, body, note))
            return f"d-{len(self.inserted)}", DRAFT_AT

        monkeypatch.setattr(drafts_db, "insert_draft", fake_insert_draft)
        self.edited = {}
        monkeypatch.setattr(drafts_db, "edited_latest", lambda cur, pid, language: self.edited.get(language))
        monkeypatch.setattr(quotes_db, "quote_id_of_version", lambda cur, pid, version: f"q-{version}")
        self.client = TestClient(app)

    def talk(self, *lines, end=None):
        g = build_graph(self.saver)
        result = g.invoke(initial_state({"customer": lines[0], "user": ""}), run_config(PID))
        for line in lines[1:]:
            result = g.invoke(Command(resume={"customer": line, "user": ""}), run_config(PID))
        waiting = result.get("__interrupt__")
        assert bool(waiting) != bool(end), "停在中断上不给 end，走到 END 了要给"
        self.projects[PID] = {
            "status": waiting[0].value["kind"] if waiting else end,
            "agent_running": False,
            "checkpoint_id": g.get_state(run_config(PID)).config["configurable"]["checkpoint_id"],
        }

    def state(self):
        return build_graph(self.saver).get_state(run_config(PID, self.projects[PID]["checkpoint_id"])).values


KNOWLEDGE_VERSION = "6d9a4e9"


def _records(persisted):
    out, version = {}, 0
    for kind, p in persisted:
        if "seq" not in p or p["seq"] in out:
            continue
        version += kind == "quote"
        on_quote = kind in ("quote", "answer_after_quote")
        rows = p["lines"] if "lines" in p else [{"speaker": "ai", "text": p["text"]}]
        for i, row in enumerate(rows):
            out[p["seq"] + i] = {
                "seq": p["seq"] + i, "speaker": row["speaker"], "kind": kind, "text": row["text"], "handoff": p.get("handoff", False),
                "quote_version": version if on_quote else None, "knowledge_version": KNOWLEDGE_VERSION if on_quote else None,
            }
    return [out[s] for s in sorted(out)]


@pytest.fixture
def env(monkeypatch, request):
    e = Env(monkeypatch)
    if "fake" in request.fixturenames:
        e.fake = request.getfixturevalue("fake")
    return e


def _keys(x):
    if isinstance(x, dict):
        return set(x) | set().union(*(_keys(v) for v in x.values()))
    if isinstance(x, list):
        return set().union(*(_keys(v) for v in x)) if x else set()
    return set()


@pytest.mark.parametrize(
    "body, created",
    [
        ({"title": "  Heron 定位手表 ", "org_id": Heron}, ("Heron 定位手表", Heron)),
        ({"title": "Tom 的宠物定位器"}, ("Tom 的宠物定位器", None)),
        ({"title": "Tom 的宠物定位器", "org_id": None}, ("Tom 的宠物定位器", None)),
    ],
)
def test_create_project(env, body, created):
    env.orgs[Heron] = "Heron"
    r = env.client.post("/api/projects", json=body)
    assert r.status_code == 201 and r.json() == {"id": PID}
    assert env.created == [created]


@pytest.mark.parametrize(
    "body, detail",
    [
        ({}, None),
        ({"title": "   "}, "empty title"),
        ({"title": "Heron 定位手表", "org_id": "o-001"}, "organization not found"),
        ({"title": "Heron 定位手表", "org_id": "7d8e9f0a-0000-0000-0000-000000000000"}, "organization not found"),
    ],
)
def test_create_project_rejected(env, body, detail):
    env.orgs[Heron] = "Heron"
    r = env.client.post("/api/projects", json=body)
    assert r.status_code == 422
    if detail:
        assert r.json() == {"detail": detail}
    assert env.created == [] and env.projects == {}


@pytest.mark.parametrize(
    "pid, body, status, reply, renamed",
    [
        (PID, {"title": "  Heron 定位手表（第二版 PRD） "}, 200, {"id": PID, "title": "Heron 定位手表（第二版 PRD）"},
         [(PID, "Heron 定位手表（第二版 PRD）")]),
        (PID, {"title": "   "}, 422, {"detail": "empty title"}, []),
        ("abc", {"title": "x"}, 404, {"detail": "project not found"}, []),
        ("7d8e9f0a-0000-0000-0000-000000000000", {"title": "x"}, 404, {"detail": "project not found"},
         [("7d8e9f0a-0000-0000-0000-000000000000", "x")]),
    ],
)
def test_rename_project(env, monkeypatch, pid, body, status, reply, renamed):
    env.projects[PID] = {"status": "new", "agent_running": False, "checkpoint_id": None}
    calls = []
    monkeypatch.setattr(
        projects_db, "rename_project", lambda cur, p, title: (calls.append((p, title)), p in env.projects)[1]
    )
    r = env.client.patch(f"/api/projects/{pid}", json=body)
    assert r.status_code == status and r.json() == reply
    assert calls == renamed


def test_list_projects(env, monkeypatch):
    rows = [{"id": PID, "title": "Heron 定位手表", "org": {"id": Heron, "name": "Heron"}, "status": "new",
             "agent_running": False, "needs_retry": False,
             "updated_at": datetime(2026, 11, 3, 10, 5, tzinfo=timezone.utc),
             "created_at": datetime(2026, 11, 3, 10, 5, tzinfo=timezone.utc)}]
    monkeypatch.setattr(projects_db, "list_projects", lambda cur: rows)
    r = env.client.get("/api/projects")
    assert r.status_code == 200
    assert r.json() == [{**rows[0], "updated_at": "2026-11-03T10:05:00Z", "created_at": "2026-11-03T10:05:00Z"}]


def test_organizations(env):
    assert env.client.get("/api/organizations").json() == []
    r = env.client.post("/api/organizations", json={"name": "  Acme Devices Inc. "})
    assert r.status_code == 201 and r.json() == {"id": ORG, "name": "Acme Devices Inc."}
    r = env.client.post("/api/organizations", json={"name": "acme devices inc."})
    assert r.status_code == 200 and r.json() == {"id": ORG, "name": "Acme Devices Inc."}
    assert env.client.get("/api/organizations").json() == [{"id": ORG, "name": "Acme Devices Inc."}]
    r = env.client.post("/api/organizations", json={"name": "  "})
    assert r.status_code == 422 and r.json() == {"detail": "empty name"}


@pytest.mark.parametrize(
    "pid, looked_up",
    [
        ("abc", []),
        ("p-001", []),
        ("7d8e9f0a-0000-0000-0000-000000000000", ["7d8e9f0a-0000-0000-0000-000000000000"]),
    ],
)
def test_not_found(env, pid, looked_up):
    r = env.client.get(f"/api/projects/{pid}")
    assert r.status_code == 404
    assert env.looked_up == looked_up


def test_new_project(env):
    env.projects[PID] = {"status": "new", "agent_running": False, "checkpoint_id": None}
    r = env.client.get(f"/api/projects/{PID}")
    assert r.status_code == 200
    assert r.json() == {
        "id": PID, "title": TITLE, "org": Heron_ORG, "status": "new", "agent_running": False, "messages": [], "example": None,
        "requirement": {"product": None, "fields": []}, "questions": [], "quote": None, "quote_meta": None, "drafts": [],
    }


def test_asking(env, fake):
    fake.example = lambda ask: "例：直接贴牌，先打样，500 台左右"
    env.talk("我要做个定位手表")
    page = env.client.get(f"/api/projects/{PID}").json()
    assert page["status"] == "wait_gap_reply" and page["agent_running"] is False
    assert page["messages"][0] == {"speaker": "customer", "text": "我要做个定位手表", "handoff": False}
    assert [m["speaker"] for m in page["messages"]] == ["customer", "ai"]
    assert page["example"] == "例：直接贴牌，先打样，500 台左右"
    assert page["requirement"]["product"]["key"] == "gps_tracker"
    asking = [f["key"] for f in page["requirement"]["fields"] if f["status"] == "asking"]
    assert asking == ["base_route", "quantity", "timeline"]
    assert page["quote"] is None
    assert page["requirement"]["product"]["name"] == "GPS 定位器"


def test_quoted(env, fake):
    env.talk(ONE_SHOT)
    page = env.client.get(f"/api/projects/{PID}").json()
    assert page["status"] == "wait_quote_feedback"
    assert page["example"] is None
    quote = page["quote"]
    assert quote == env.state()["quote_view"]
    assert quote["archetype"]["key"] == "gps_tracker"
    assert quote["options"][0]["model"] == "NW-PT30" and quote["options"][0]["scenarios"][0]["total"]
    assert {"label", "value_label", "status_label", "notes", "note"} <= _keys(quote)
    assert quote["gaps"] and all("why" in g for g in quote["gaps"])
    assert page["title"] == TITLE and page["org"] == Heron_ORG
    assert page["quote_meta"] == {"version": 1, "knowledge_version": KNOWLEDGE_VERSION}
    assert not any(m["handoff"] for m in page["messages"])


def test_handoff_marked(env, fake):
    fake.feedback_failed = True
    env.talk(ONE_SHOT, "认证费为什么要这么多")
    page = env.client.get(f"/api/projects/{PID}").json()
    assert [m["handoff"] for m in page["messages"]] == [False, False, False, True]
    assert page["messages"][-1] == {"speaker": "ai", "text": "需要你找工程师确认：认证费为什么要这么多", "handoff": True}
    assert page["quote_meta"] == {"version": 1, "knowledge_version": KNOWLEDGE_VERSION}


def test_terms_in_english(env, fake):
    env.talk(ONE_SHOT)
    zh = env.client.get(f"/api/projects/{PID}").json()
    en = env.client.get(f"/api/projects/{PID}?lang=en").json()
    assert en["requirement"]["product"]["name"] == "GPS Tracker" and zh["requirement"]["product"]["name"] == "GPS 定位器"
    assert [f["name"] for f in en["requirement"]["fields"]][0] == "Development type"
    assert en["quote"]["archetype"]["name"] == "GPS Tracker"
    assert [o["scenarios"][0]["total"] for o in en["quote"]["options"]] == [o["scenarios"][0]["total"] for o in zh["quote"]["options"]]
    assert [o["why"] for o in en["quote"]["options"]] == [o["why"] for o in zh["quote"]["options"]]
    assert en["messages"] == zh["messages"] and en["quote_meta"] == zh["quote_meta"]
    assert zh["quote"] == env.state()["quote_view"]
    r = env.client.get(f"/api/projects/{PID}?lang=ja")
    assert (r.status_code, r.json()) == (422, {"detail": "unknown lang"})


def test_quote_meta_follows_revision(env, fake):
    env.talk(ONE_SHOT, "数量改成 800 台")
    page = env.client.get(f"/api/projects/{PID}").json()
    assert page["quote_meta"] == {"version": 2, "knowledge_version": KNOWLEDGE_VERSION}
    assert not any(m["handoff"] for m in page["messages"])


def test_matched_skips_rows_not_in_state():
    lines = ["Customer: 我要做个定位手表", "Sales: 先按 500 台报", "AI: 这个问题已转给工程师，等待回复。"]
    records = [
        {"seq": 1, "speaker": "customer", "kind": "first_message", "text": "我要做个定位手表", "handoff": False},
        {"seq": 2, "speaker": "user", "kind": "first_message", "text": "先按 500 台报", "handoff": False},
        {"seq": 3, "speaker": "ai", "kind": "answer_after_quote", "text": "这个问题已转给工程师，等待回复。", "handoff": True},
        {"seq": 4, "speaker": "customer", "kind": "quote_feedback", "text": "能不能便宜一点", "handoff": False},
    ]
    assert sorted(page._matched(lines, records)) == [1, 2, 3]
    assert page._matched(lines, [{**records[2], "text": "别的话"}]) == {}
    assert page._matched(lines, [{**records[0], "speaker": "user"}]) == {}
    assert page._matched(lines, [{**records[1], "speaker": "ai"}]) == {}


def test_ask_product(env, fake):
    fake.example = lambda ask: "例：想做一款开会用的定位设备"
    env.talk("你好，想问问价格")
    page = env.client.get(f"/api/projects/{PID}").json()
    assert page["status"] == "wait_product"
    assert [m["speaker"] for m in page["messages"]] == ["customer", "ai"]
    assert page["example"] == "例：想做一款开会用的定位设备"
    assert page["requirement"]["product"] is None
    assert page["quote"] is None


@pytest.mark.parametrize(
    "lines, end, product, has_quote",
    [
        (("算了，不需要了",), "ended", None, False),
        (("我要做个定位手表", "算了，不需要了"), "ended", "gps_tracker", False),
        ((ONE_SHOT, "算了，不需要了"), "ended", "gps_tracker", True),
        ((ONE_SHOT, "就按 A 吧"), "accepted", "gps_tracker", True),
    ],
)
def test_ended(env, fake, lines, end, product, has_quote):
    fake.example = lambda ask: "例：直接贴牌"
    env.talk(*lines, end=end)
    page = env.client.get(f"/api/projects/{PID}").json()
    assert page["status"] == end
    assert page["messages"][-1]["speaker"] == "ai"
    assert page["example"] is None
    assert (page["requirement"]["product"] or {}).get("key") == product
    assert (page["quote"] is not None) == has_quote


def test_agent_running(env, fake):
    env.talk("我要做个定位手表")
    env.projects[PID]["agent_running"] = True
    page = env.client.get(f"/api/projects/{PID}").json()
    assert page["agent_running"] is True and len(page["messages"]) == 2


def test_mid_run(env, fake):
    env.talk("我要做个定位手表")
    env.projects[PID]["agent_running"] = True
    g = build_graph(env.saver)
    steps = g.stream(
        Command(resume={"customer": "白牌，直接量产，500 台", "user": ""}), run_config(PID), stream_mode="updates", durability="sync"
    )
    for update in steps:
        if any("messages" in (u or {}) for u in update.values()):
            break

    snapshot = g.get_state(run_config(PID))
    assert snapshot.values["turn_text"] == "Customer: 白牌，直接量产，500 台" and snapshot.values["gap_asks_done"] == 1
    assert snapshot.values["answers"] == {}
    assert snapshot.values["ai_message"]["keys"] == ["base_route", "quantity", "timeline"]
    assert snapshot.next == ("pick_archetype",)

    page = env.client.get(f"/api/projects/{PID}").json()
    assert len(page["messages"]) == 2 and page["messages"][-1]["speaker"] == "ai"
    assert page["agent_running"] is True
    steps.close()


def test_reads_recorded_checkpoint(env, fake):
    env.talk("我要做个定位手表")
    recorded = env.projects[PID]["checkpoint_id"]
    g = build_graph(env.saver)
    branch_from = {"configurable": {"thread_id": PID, "checkpoint_ns": "", "checkpoint_id": recorded}}
    g.update_state(branch_from, {"messages": ["Sales: 旁枝里的一句"]}, as_node="save_gap_reply")
    assert g.get_state(run_config(PID)).config["configurable"]["checkpoint_id"] != recorded
    assert g.get_state(run_config(PID)).values["messages"][-1] == "Sales: 旁枝里的一句"

    page = env.client.get(f"/api/projects/{PID}").json()
    assert len(page["messages"]) == 2 and page["messages"][-1]["speaker"] == "ai"


NOTE = {"answered": ["How long is the lead time?"], "confirm": [], "asks": ["数量"], "optional_asks": [],
        "prices": {"priced": ["A"], "manual": []}, "left_out": [], "suggestions": []}
DRAFT = {"subject": "Your quote for the pet tracker", "body": "Thank you for your inquiry. ...", "note": NOTE}


previous_seen = []


def _draft_fakes(monkeypatch, draft_ok=True):
    calls = []

    def fake_draft(client, state, language, instructions, config, previous):
        calls.append((language, instructions))
        previous_seen.append(previous)
        return DRAFT if draft_ok else None

    def no_sheet(*args):
        raise AssertionError("草稿不附报价单，不该出客户报价单")

    monkeypatch.setattr(customer_sheet, "customer_sheet", no_sheet)
    monkeypatch.setattr(reply_draft, "reply_draft", fake_draft)
    return calls


def test_write_draft(env, fake, monkeypatch):
    env.talk(ONE_SHOT)
    calls = _draft_fakes(monkeypatch)
    r = env.client.post(f"/api/projects/{PID}/drafts", json={"language": " ja ", "instructions": "  写短一点 "})
    assert r.status_code == 200
    assert calls == [("ja", "写短一点")]
    assert env.inserted == [("q-1", "ja", "写短一点", DRAFT["subject"], DRAFT["body"], NOTE)]
    assert r.json() == {"id": "d-1", "quote_version": 1, "language": "ja", "instructions": "写短一点", "subject": DRAFT["subject"],
                        "body": DRAFT["body"], "note": NOTE, "created_at": "2026-11-09T15:02:00Z", "edited_at": None}
    env.drafts = [{"id": "d-1", "quote_version": 1, "language": "ja"}]
    assert env.client.get(f"/api/projects/{PID}").json()["drafts"] == env.drafts


DID = "5e6f7a8b-1c2d-4e3f-8a9b-0c1d2e3f4a5b"
EDITED_AT = datetime(2026, 11, 13, 15, 20, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    "pid, did, body, status, reply, saved",
    [
        (PID, DID, {"subject": " Quote for your tracker ", "body": "Thank you ...\n\n"}, 200,
         {"id": DID, "subject": "Quote for your tracker", "body": "Thank you ...", "edited_at": "2026-11-13T15:20:00Z"},
         [(PID, DID, "Quote for your tracker", "Thank you ...")]),
        (PID, DID, {"subject": "  ", "body": "Thank you ..."}, 422, {"detail": "empty subject or body"}, []),
        (PID, DID, {"subject": "Quote", "body": " \n "}, 422, {"detail": "empty subject or body"}, []),
        ("abc", DID, {"subject": "Quote", "body": "Thanks"}, 404, {"detail": "project not found"}, []),
        (PID, "d-1", {"subject": "Quote", "body": "Thanks"}, 404, {"detail": "draft not found"}, []),
        (PID, "7d8e9f0a-0000-0000-0000-000000000000", {"subject": "Quote", "body": "Thanks"}, 404, {"detail": "draft not found"},
         [(PID, "7d8e9f0a-0000-0000-0000-000000000000", "Quote", "Thanks")]),
    ],
)
def test_edit_draft(env, monkeypatch, pid, did, body, status, reply, saved):
    env.projects[PID] = {"status": "new", "agent_running": False, "checkpoint_id": None}
    calls = []

    def fake_update_draft(cur, p, d, subject, text):
        calls.append((p, d, subject, text))
        return {"edited_at": EDITED_AT} if d == DID else None

    monkeypatch.setattr(drafts_db, "update_draft", fake_update_draft)
    r = env.client.put(f"/api/projects/{pid}/drafts/{did}", json=body)
    assert r.status_code == status and r.json() == reply
    assert calls == saved


def test_edit_draft_back_to_original(env, monkeypatch):
    env.projects[PID] = {"status": "new", "agent_running": False, "checkpoint_id": None}
    monkeypatch.setattr(drafts_db, "update_draft", lambda cur, p, d, subject, text: {"edited_at": None})
    r = env.client.put(f"/api/projects/{PID}/drafts/{DID}", json={"subject": "Quote", "body": "Thanks"})
    assert (r.status_code, r.json()) == (200, {"id": DID, "subject": "Quote", "body": "Thanks", "edited_at": None})


def test_edit_draft_needs_both(env):
    assert env.client.put(f"/api/projects/{PID}/drafts/{DID}", json={"subject": "Quote"}).status_code == 422


def test_write_draft_from_edited_previous(env, fake, monkeypatch):
    env.talk(ONE_SHOT)
    _draft_fakes(monkeypatch)
    edited = {"subject": "Quote for the watch", "body": "Hi Alex, thanks ...",
              "original_subject": "Quote for your tracker", "original_body": "Thanks ...", "seeded": False}
    env.edited = {"en": edited}
    assert env.client.post(f"/api/projects/{PID}/drafts", json={"language": "en"}).status_code == 200
    assert env.client.post(f"/api/projects/{PID}/drafts", json={"language": "ja"}).status_code == 200
    assert previous_seen[-2:] == [edited, None]


def test_write_draft_from_seed(env, fake, monkeypatch):
    env.talk(ONE_SHOT)
    _draft_fakes(monkeypatch)
    seed = {"seed_subject": " Quote for Alex ", "seed_body": "  Hi Alex!\n先感谢他们来展位 \n"}
    assert env.client.post(f"/api/projects/{PID}/drafts", json={"language": "en", **seed}).status_code == 200
    assert previous_seen[-1] == {"subject": "Quote for Alex", "body": "Hi Alex!\n先感谢他们来展位",
                                 "original_subject": "", "original_body": "", "seeded": True}
    assert env.client.post(f"/api/projects/{PID}/drafts", json={"seed_subject": "Quote", "seed_body": "  "}).status_code == 200
    assert previous_seen[-1] is None
    edited = {"subject": "S", "body": "B", "original_subject": "S", "original_body": "A", "seeded": False}
    env.edited = {"en": edited}
    assert env.client.post(f"/api/projects/{PID}/drafts", json={"language": "en", **seed}).status_code == 200
    assert previous_seen[-1] == edited


def test_write_draft_defaults(env, fake, monkeypatch):
    env.talk(ONE_SHOT)
    calls = _draft_fakes(monkeypatch)
    assert env.client.post(f"/api/projects/{PID}/drafts", json={}).status_code == 200
    assert calls == [("en", "")]
    assert env.inserted[0][1:3] == ("en", "")


def test_write_draft_follows_page_version(env, fake, monkeypatch):
    env.talk(ONE_SHOT, "数量改成 800 台")
    _draft_fakes(monkeypatch)
    assert env.client.post(f"/api/projects/{PID}/drafts", json={}).json()["quote_version"] == 2
    assert env.inserted[0][0] == "q-2"


def test_write_draft_nothing_said(env, fake, monkeypatch):
    calls = _draft_fakes(monkeypatch)
    env.projects[PID] = {"status": "new", "agent_running": False, "checkpoint_id": None}
    r = env.client.post(f"/api/projects/{PID}/drafts", json={})
    assert (r.status_code, r.json()) == (409, {"detail": "nothing said yet"})
    assert env.client.post("/api/projects/7d8e9f0a-0000-0000-0000-000000000000/drafts", json={}).status_code == 404
    assert calls == [] and env.inserted == []


def test_write_draft_before_quote(env, fake, monkeypatch):
    calls = _draft_fakes(monkeypatch)
    env.talk("我要做个定位手表")
    r = env.client.post(f"/api/projects/{PID}/drafts", json={"language": "en"})
    assert r.status_code == 200 and r.json()["quote_version"] is None
    assert len(calls) == 1
    (row,) = env.inserted
    assert row[0] is None and row[1] == "en"


def test_write_draft_failed(env, fake, monkeypatch):
    env.talk(ONE_SHOT)
    calls = _draft_fakes(monkeypatch, draft_ok=False)
    r = env.client.post(f"/api/projects/{PID}/drafts", json={})
    assert (r.status_code, r.json()) == (502, {"detail": "draft failed"})
    assert calls == [("en", "")] and env.inserted == []


def test_run_config():
    assert run_config(PID) == {"configurable": {"thread_id": PID}, "recursion_limit": 50}
    assert run_config(PID, "1f0b4c31-7e2a-6d18-8003-9c4e2b7fa635") == {
        "configurable": {"thread_id": PID, "checkpoint_id": "1f0b4c31-7e2a-6d18-8003-9c4e2b7fa635"},
        "recursion_limit": 50,
    }


def test_customer_quote_keeps_customer_keys(monkeypatch):
    from db_fakes import quote_and_view

    _, view = quote_and_view(monkeypatch)
    out = page.customer_quote(view)
    o, s = out["options"][0], out["options"][0]["scenarios"][0]
    assert set(out) == {"archetype", "can_quote", "options", "gaps"}
    assert set(out["archetype"]) == {"key", "name"}
    assert set(o) == {"key", "model", "model_name", "why", "manual_reason", "assumed", "defaulted", "unresolved", "open_splits", "scenarios"}
    assert set(s) == {
        "quantity", "manual", "unit_price", "tier", "lines", "one_time", "total",
        "estimate_class", "range_estimated", "reference_unit_price",
    }
    assert set(s["tier"]) == {"note_names"}
    assert set(s["lines"][0]) == {"key", "name", "status", "partial", "status_name", "one_time", "unit_price_add", "unit_name", "estimated"}
    assert set(o["defaulted"][0]) == {"key", "name", "value", "value_name"}
    assert set(out["gaps"][0]) == {"key", "name", "criticality", "state"}


def test_message_prefix():
    assert page._message("Customer: 500 台") == {"speaker": "customer", "text": "500 台"}
    assert page._message("Sales: 先按 500 台报") == {"speaker": "user", "text": "先按 500 台报"}
    assert page._message("AI: 好的") == {"speaker": "ai", "text": "好的"}
    with pytest.raises(ValueError):
        page._message("系统: 好的")


def test_health(env):
    r = env.client.get("/health")
    assert (r.status_code, r.json()) == (200, {"status": "ok"})
    assert env.looked_up == []
