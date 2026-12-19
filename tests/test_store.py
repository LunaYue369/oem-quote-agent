import ast
from contextlib import contextmanager
from pathlib import Path

import pytest

from persistence import store
from quote_graph.graph import run_config

NODES_PY = Path(__file__).resolve().parent.parent / "quote_graph" / "nodes.py"
PID = "3f2a9c1e-7b4d-4c1a-9e2f-0a1b2c3d4e5f"
CONFIG = run_config(PID)


def test_project_id():
    assert store.project_id(CONFIG) == PID


def test_nodes_use_every_kind_once():
    calls = [
        node
        for node in ast.walk(ast.parse(NODES_PY.read_text(encoding="utf-8")))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "persist"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "store"
    ]
    assert all(isinstance(c.args[0], ast.Name) and c.args[0].id == "config" for c in calls)
    kinds = [c.args[1].value for c in calls]
    assert sorted(kinds) == sorted(store.KINDS)


@pytest.fixture
def written(monkeypatch):
    calls = {"rows": [], "connects": 0}

    class Conn:
        def cursor(self):
            return self

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    @contextmanager
    def fake_connect(direct=False, autocommit=False):
        assert not direct and not autocommit
        calls["connects"] += 1
        yield Conn()

    def fake_insert(cur, project_id, seq, speaker, kind, text, ask_round=None, quote_id=None, meta=None):
        assert quote_id is None
        calls["rows"].append((project_id, seq, speaker, kind, text, ask_round, meta))
        return True

    monkeypatch.setattr(store.db, "connect", fake_connect)
    monkeypatch.setattr(store.messages_db, "insert_message", fake_insert)
    return calls


@pytest.mark.parametrize(
    "kind, payload, rows",
    [
        ("first_message", {"seq": 1, "lines": [{"speaker": "customer", "text": "我要做个定位手表"}]},
         [(PID, 1, "customer", "first_message", "我要做个定位手表", None, None)]),
        ("product_reply", {"seq": 3, "lines": [{"speaker": "customer", "text": "想做个空气传感节点"}], "round": 1},
         [(PID, 3, "customer", "product_reply", "想做个空气传感节点", 1, None)]),
        ("gap_reply", {"seq": 5, "lines": [{"speaker": "customer", "text": "白牌，直接量产，500 台"},
                                           {"speaker": "user", "text": "交期客户没说，按 8 周算"}], "round": 1},
         [(PID, 5, "customer", "gap_reply", "白牌，直接量产，500 台", 1, None),
          (PID, 6, "user", "gap_reply", "交期客户没说，按 8 周算", 1, None)]),
        ("gap_reply", {"seq": 5, "lines": [{"speaker": "user", "text": "先按 500 台报"}], "round": 2},
         [(PID, 5, "user", "gap_reply", "先按 500 台报", 2, None)]),
        ("product_ask", {"seq": 2, "round": 1, "text": "我们目前主要做两类产品：..."},
         [(PID, 2, "ai", "product_ask", "我们目前主要做两类产品：...", 1, {})]),
        ("gap_ask", {"seq": 4, "keys": ["base_route", "quantity"], "round": 1, "text": "想先确认几件事：...", "notice": "这个产品不在..."},
         [(PID, 4, "ai", "gap_ask", "想先确认几件事：...", 1, {"keys": ["base_route", "quantity"], "notice": "这个产品不在..."})]),
        ("goodbye", {"seq": 6, "text": "好的，您的需求我们先记下了"},
         [(PID, 6, "ai", "goodbye", "好的，您的需求我们先记下了", None, {})]),
    ],
)
def test_message_only_kinds(written, kind, payload, rows):
    store.persist(CONFIG, kind, payload)
    assert written == {"rows": rows, "connects": 1}


def test_handlers_are_kinds():
    assert sorted(store.HANDLERS) == sorted(store.KINDS)


@pytest.fixture
def after_quote_calls(monkeypatch):
    calls = []
    state = {"message_id": "m-009"}

    @contextmanager
    def fake_connect(direct=False, autocommit=False):
        yield type("Conn", (), {"cursor": lambda self: self, "__enter__": lambda self: self, "__exit__": lambda self, *e: False})()

    def record(name, result):
        def fake(*args, **kwargs):
            calls.append((name, args[1:], kwargs))
            return result() if callable(result) else result
        return fake

    monkeypatch.setattr(store.db, "connect", fake_connect)
    monkeypatch.setattr(store.quotes_db, "latest_quote_id", record("latest_quote_id", "q-002"))
    monkeypatch.setattr(store.messages_db, "insert_message", record("insert_message", lambda: state["message_id"]))
    monkeypatch.setattr(store.quote_feedbacks_db, "insert_feedback", record("insert_feedback", "f-001"))
    monkeypatch.setattr(store.quotes_db, "mark_accepted", record("mark_accepted", 1))
    monkeypatch.setattr(store.questions_db, "insert_questions", record("insert_questions", None))
    return calls, state


FEEDBACK_PAYLOAD = {"seq": 9, "lines": [{"speaker": "customer", "text": "数量改成 800 台，交期多久"},
                                        {"speaker": "user", "text": "顺便按 1000 台也算一下"}],
                    "feedback_kind": "revise", "options": [], "failed": False, "revise_round": 2}


def test_write_quote_feedback(after_quote_calls):
    calls, _ = after_quote_calls
    store.persist(CONFIG, "quote_feedback", FEEDBACK_PAYLOAD)
    assert calls == [
        ("latest_quote_id", (PID,), {}),
        ("insert_message", (PID, 9, "customer", "quote_feedback", "数量改成 800 台，交期多久"), {"ask_round": None, "quote_id": "q-002"}),
        ("insert_message", (PID, 10, "user", "quote_feedback", "顺便按 1000 台也算一下"), {"ask_round": None, "quote_id": "q-002"}),
        ("insert_feedback", (PID, "m-009", "q-002", "revise", [], False, 2), {}),
    ]


def test_write_quote_feedback_rerun(after_quote_calls):
    calls, state = after_quote_calls
    state["message_id"] = None
    store.persist(CONFIG, "quote_feedback", FEEDBACK_PAYLOAD)
    assert [name for name, _, _ in calls] == ["latest_quote_id", "insert_message"]


ANSWERED = [{"text": "认证费为什么要这么多", "asked_by": "customer", "kind": "question", "answer": "认证费按每个目标市场收一笔", "handoff": False},
            {"text": "交期多久", "asked_by": "user", "kind": "question", "answer": "", "handoff": True}]


def test_write_clarify_answer(after_quote_calls):
    calls, _ = after_quote_calls
    store.persist(
        CONFIG,
        "answer_after_quote",
        {"seq": 8, "text": "1. 认证费为什么要这么多\n认证费按每个目标市场收一笔\n\n2. 交期多久\n需要你找工程师确认：交期多久",
         "handoff": True, "asks_which": False, "questions": ANSWERED},
    )
    assert calls == [
        ("latest_quote_id", (PID,), {}),
        ("insert_message", (PID, 8, "ai", "answer_after_quote", "1. 认证费为什么要这么多\n认证费按每个目标市场收一笔\n\n2. 交期多久\n需要你找工程师确认：交期多久"),
         {"ask_round": None, "quote_id": "q-002", "meta": {"handoff": True, "asks_which": False}}),
        ("insert_questions", (PID, "m-009", ANSWERED, "q-002"), {}),
    ]


def test_write_question_answer(after_quote_calls):
    calls, _ = after_quote_calls
    asked = [{"text": "最快几周能交", "asked_by": "customer", "kind": "question", "answer": "", "handoff": True}]
    store.persist(CONFIG, "answer_before_quote", {"seq": 4, "text": "需要你找工程师确认：最快几周能交", "handoff": True, "questions": asked})
    assert calls == [
        ("insert_message", (PID, 4, "ai", "answer_before_quote", "需要你找工程师确认：最快几周能交"),
         {"ask_round": None, "quote_id": None, "meta": {"handoff": True}}),
        ("insert_questions", (PID, "m-009", asked, None), {}),
    ]


def test_write_answer_rerun_skips_questions(after_quote_calls):
    calls, state = after_quote_calls
    state["message_id"] = None
    store.persist(CONFIG, "answer_before_quote", {"seq": 4, "text": "回答", "handoff": False,
                                                  "questions": [{**ANSWERED[0], "handoff": False}]})
    assert [name for name, _, _ in calls] == ["insert_message"]


def test_write_answer_without_questions(after_quote_calls):
    calls, _ = after_quote_calls
    store.persist(CONFIG, "answer_after_quote", {"seq": 8, "text": "客户接受的是 A 还是 B？", "handoff": False, "asks_which": True,
                                                 "questions": []})
    assert calls[-1] == ("insert_questions", (PID, "m-009", [], "q-002"), {})


def test_write_accept(after_quote_calls):
    calls, _ = after_quote_calls
    store.persist(CONFIG, "confirm_accept", {"seq": 10, "text": "好的，已记下你接受 A 和 B。", "options": ["A", "B"]})
    assert calls == [
        ("latest_quote_id", (PID,), {}),
        ("insert_message", (PID, 10, "ai", "confirm_accept", "好的，已记下你接受 A 和 B。"), {"quote_id": "q-002"}),
        ("mark_accepted", ("q-002", ["A", "B"]), {}),
    ]


def test_write_accept_rerun(after_quote_calls):
    calls, state = after_quote_calls
    state["message_id"] = None
    store.persist(CONFIG, "confirm_accept", {"seq": 10, "text": "好的，已记下你接受 A。", "options": ["A"]})
    assert [name for name, _, _ in calls] == ["latest_quote_id", "insert_message"]


QUOTE_PAYLOAD = {
    "seq": 9,
    "text": "报价：A 方案 NW-PT30，800 台 ...",
    "archetype_key": "gps_tracker",
    "answers": {"quantity": {"status": "answered", "value": 800}},
    "quote": "Quote(...)",
    "view": {"options": []},
    "notice": None,
    "specs_fallback": False,
}


@pytest.fixture
def quote_calls(written, monkeypatch):
    calls = []
    state = {"written_before": False}

    def record(name, result):
        def fake(*args):
            calls.append((name, args[1:]))
            return result() if callable(result) else result
        return fake

    monkeypatch.setattr(store.messages_db, "written_before", record("written_before", lambda: state["written_before"]))
    monkeypatch.setattr(store.quotes_db, "next_version", record("next_version", 2))
    monkeypatch.setattr(store.quotes_db, "latest_quote_id", record("latest_quote_id", "q-001"))
    monkeypatch.setattr(store.requirements_db, "insert_requirements", record("insert_requirements", "r-002"))
    monkeypatch.setattr(store.quotes_db, "insert_quote", record("insert_quote", "q-002"))
    monkeypatch.setattr(store.quote_options_db, "insert_options", record("insert_options", 2))
    monkeypatch.setattr(store.quote_feedbacks_db, "fill_resulted", record("fill_resulted", 1))
    monkeypatch.setattr(store.versions, "knowledge_version", lambda: "6f27d43")

    def fake_insert(cur, project_id, seq, speaker, kind, text, ask_round=None, quote_id=None, meta=None):
        calls.append(("insert_message", (project_id, seq, speaker, kind, text, ask_round, quote_id, meta)))
        return True

    monkeypatch.setattr(store.messages_db, "insert_message", fake_insert)
    return calls, state


def test_write_quote(written, quote_calls):
    calls, _ = quote_calls
    store.persist(CONFIG, "quote", QUOTE_PAYLOAD)
    assert written["connects"] == 1
    assert calls == [
        ("written_before", (PID, 9, "quote", "报价：A 方案 NW-PT30，800 台 ...")),
        ("next_version", (PID,)),
        ("latest_quote_id", (PID,)),
        ("insert_requirements", (PID, 2, "gps_tracker", {"quantity": {"status": "answered", "value": 800}})),
        ("insert_quote", (PID, 2, "r-002", "q-001", "Quote(...)", {"options": []}, None, False, "6f27d43")),
        ("insert_options", ("q-002", "Quote(...)")),
        ("insert_message", (PID, 9, "ai", "quote", "报价：A 方案 NW-PT30，800 台 ...", None, "q-002", None)),
        ("fill_resulted", (PID, "q-001", "q-002")),
    ]


def test_write_quote_rerun_skips(written, quote_calls):
    calls, state = quote_calls
    state["written_before"] = True
    store.persist(CONFIG, "quote", QUOTE_PAYLOAD)
    assert [name for name, _ in calls] == ["written_before"]


@pytest.mark.parametrize("bad", ["answer", "reply", "questions", "end"])
def test_unknown_kind(written, bad):
    with pytest.raises(ValueError, match="unknown write kind"):
        store.persist(CONFIG, bad, {"seq": 1, "text": "x"})
    assert written["connects"] == 0
