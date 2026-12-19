import contextlib
import itertools
import json

import pytest

from persistence import db, projects_db
from quote_graph import graph
from quote_graph.graph import build_graph, run_config
from test_api import Heron_ORG, PID, TITLE, Env, fake  # noqa: F401  fake 是 fixture，pytest 按名字找
from test_graph import ONE_SHOT


class LockEnv(Env):

    def __init__(self, monkeypatch):
        super().__init__(monkeypatch)
        self.locks = {}
        self.runs = {}
        self.retries = {}
        self.renewed = 0
        self.steal_at = None
        ticket = itertools.count(1)

        class FakeConn:
            def cursor(self):
                return contextlib.nullcontext(None)

        @contextlib.contextmanager
        def fake_connect(**kwargs):
            before = dict(self.locks), dict(self.runs)
            try:
                yield FakeConn()
            except Exception:
                self.locks, self.runs = before
                raise

        def take_lock(cur, pid, run_id, run_reply):
            if pid not in self.projects or self.locks.get(pid) is not None or pid in self.runs:
                return None
            self.locks[pid] = next(ticket)
            self.runs[pid] = (run_id, run_reply)
            return self.locks[pid]

        def take_retry_lock(cur, pid):
            if pid not in self.projects or self.locks.get(pid) is not None or pid not in self.runs:
                return None
            self.locks[pid] = next(ticket)
            self.retries[pid] = self.retries.get(pid, 0) + 1
            return (self.locks[pid], *self.runs[pid])

        def release_lock(cur, pid, locked_at):
            if self.locks.get(pid) != locked_at:
                return False
            self.locks[pid] = None
            return True

        def renew_lock(cur, pid, locked_at):
            self.renewed += 1
            if self.renewed == self.steal_at:
                self.locks[pid] = next(ticket)
            if self.locks.get(pid) != locked_at:
                return None
            self.locks[pid] = next(ticket)
            return self.locks[pid]

        def finish_run(cur, pid, status, locked_at, checkpoint_id):
            if self.locks.get(pid) != locked_at:
                return False
            self.projects[pid].update(status=status, checkpoint_id=checkpoint_id)
            self.locks[pid] = None
            self.runs.pop(pid, None)
            self.retries.pop(pid, None)
            return True

        def get_project(cur, pid):
            if pid not in self.projects:
                return None
            running = self.locks.get(pid) is not None
            return {
                "title": TITLE,
                "org": Heron_ORG,
                **self.projects[pid],
                "agent_running": running,
                "needs_retry": pid in self.runs and not running,
                "run_reply": self.runs[pid][1] if pid in self.runs else None,
                "retry_count": self.retries.get(pid, 0),
            }

        monkeypatch.setattr(db, "connect", fake_connect)
        monkeypatch.setattr(projects_db, "take_lock", take_lock)
        monkeypatch.setattr(projects_db, "take_retry_lock", take_retry_lock)
        monkeypatch.setattr(projects_db, "release_lock", release_lock)
        monkeypatch.setattr(projects_db, "renew_lock", renew_lock)
        monkeypatch.setattr(projects_db, "finish_run", finish_run)
        monkeypatch.setattr(projects_db, "get_project", get_project)
        self.projects[PID] = {"status": "new", "agent_running": False, "checkpoint_id": None}

    def send(self, customer, user=""):
        response = self.client.post(f"/api/projects/{PID}/messages", json={"customer": customer, "user": user})
        return self._read(response)

    def retry(self):
        return self._read(self.client.post(f"/api/projects/{PID}/retry"))

    @staticmethod
    def _read(response):
        if response.status_code != 200:
            return response.status_code, response.json()
        events = []
        for block in response.text.strip().split("\n\n"):
            name, data = block.split("\n")
            events.append((name.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
        return 200, events


@pytest.fixture
def env(monkeypatch, request):
    e = LockEnv(monkeypatch)
    if "fake" in request.fixturenames:
        e.fake = request.getfixturevalue("fake")
    return e


def test_first_message(env, fake):
    code, events = env.send("我要做个定位手表")
    assert code == 200
    names = [name for name, _ in events]
    assert names[-1] == "done" and set(names[:-1]) == {"progress"}
    tips = [data["text"] for name, data in events if name == "progress"]
    assert tips == ["正在看你发的内容…", "正在写回复…"]
    done = events[-1][1]
    assert done["status"] == "wait_gap_reply" and done["agent_running"] is False
    assert [m["speaker"] for m in done["messages"]] == ["customer", "ai"]
    assert env.projects[PID]["status"] == "wait_gap_reply" and env.locks[PID] is None
    assert done == env.client.get(f"/api/projects/{PID}").json()


def test_resume_to_quote(env, fake):
    env.send("我要做个定位手表")
    code, events = env.send("白牌，直接量产，500 台")
    assert events[-1][1]["status"] == "wait_gap_reply"
    recorded = env.projects[PID]["checkpoint_id"]
    env.drafts = [{"id": "d-1", "quote_version": 1, "language": "en"}]
    code, events = env.send("固件我们自己的")
    tips = [data["text"] for name, data in events if name == "progress"]
    assert "正在挑选合适的方案…" in tips and tips[-1] == "正在整理报价…"
    done = events[-1][1]
    assert done["status"] == "wait_quote_feedback" and done["quote"] is not None
    assert env.projects[PID]["checkpoint_id"] != recorded
    assert [m["speaker"] for m in done["messages"]] == ["customer", "ai"] * 3
    assert done["quote_meta"] is not None and done["quote_meta"]["version"] == 1
    assert done["drafts"] == env.drafts
    assert done == env.client.get(f"/api/projects/{PID}").json()


ENGLISH = "We want a tracking watch, white label, mass production, 500 units, our own firmware, indoor positioning too"


def test_progress_in_sales_language(env, fake):
    code, events = env.send(ENGLISH)
    tips = [data["text"] for name, data in events if name == "progress"]
    assert tips == ["正在看你发的内容…", "正在挑选合适的方案…", "正在整理报价…"]


def test_accept_closes(env, fake):
    env.send(ONE_SHOT)
    code, events = env.send("就按 A 吧")
    assert events[-1][1]["status"] == "accepted"
    assert env.send("再改一下") == (409, {"detail": "project closed"})
    assert env.locks[PID] is None


def test_busy(env, fake):
    env.locks[PID] = 99
    assert env.send("我要做个定位手表") == (409, {"detail": "agent running"})
    assert env.locks[PID] == 99 and env.projects[PID]["checkpoint_id"] is None


@pytest.mark.parametrize("pid", ["7d8e9f0a-0000-0000-0000-000000000000", "abc"])
def test_not_found(env, pid):
    response = env.client.post(f"/api/projects/{pid}/messages", json={"customer": "hi", "user": ""})
    assert response.status_code == 404


def test_empty_message(env):
    assert env.send("   ", " ") == (422, {"detail": "empty message"})
    assert env.locks.get(PID) is None


def test_only_user_column(env, fake):
    code, events = env.send("", "我要做个定位手表")
    assert code == 200
    assert events[-1][1]["messages"][0] == {"speaker": "user", "text": "我要做个定位手表", "handoff": False}


def test_lock_stolen_mid_run(env, fake):
    env.steal_at = 3
    code, events = env.send("我要做个定位手表")
    assert events[-1] == ("stopped", {})
    assert env.renewed == 3
    assert env.projects[PID]["status"] == "new" and env.projects[PID]["checkpoint_id"] is None
    snapshot = build_graph(env.saver).get_state(run_config(PID))
    assert snapshot.next == ("extract_answers",)


def test_lock_stolen_at_finish(env, fake, monkeypatch):
    real = projects_db.finish_run

    def stolen(cur, pid, status, locked_at, checkpoint_id):
        env.locks[pid] = -1
        return real(cur, pid, status, locked_at, checkpoint_id)

    monkeypatch.setattr(projects_db, "finish_run", stolen)
    code, events = env.send("我要做个定位手表")
    assert events[-1] == ("stopped", {})
    assert env.projects[PID]["status"] == "new"


def test_resume_from_recorded(env, fake):
    env.send("我要做个定位手表")
    recorded = env.projects[PID]["checkpoint_id"]
    branch_from = {"configurable": {"thread_id": PID, "checkpoint_ns": "", "checkpoint_id": recorded}}
    build_graph(env.saver).update_state(branch_from, {"messages": ["Customer: 旁枝里的一句"]}, as_node="save_gap_reply")
    code, events = env.send("白牌，直接量产，500 台")
    texts = [m["text"] for m in events[-1][1]["messages"]]
    assert "旁枝里的一句" not in texts and texts[2] == "白牌，直接量产，500 台"


@pytest.mark.parametrize("body", [{}, {"text": "我要做个定位手表"}, {"customer": "我要做个定位手表"}])
def test_both_columns_required(env, body):
    response = env.client.post(f"/api/projects/{PID}/messages", json=body)
    assert response.status_code == 422 and env.locks.get(PID) is None


def _fail_once(real):
    calls = []

    def wrapped(*args):
        calls.append(args)
        if len(calls) == 1:
            raise TimeoutError("模型超时")
        return real(*args)

    return wrapped


def test_crash_then_retry_first_message(env, fake):
    fake.extract_answers = _fail_once(fake.extract_answers)
    code, events = env.send("我要做个定位手表")
    assert events[-1] == ("failed", {})
    assert env.locks[PID] is None and env.runs[PID][1] == {"customer": "我要做个定位手表", "user": ""}
    assert env.projects[PID]["status"] == "new" and env.projects[PID]["checkpoint_id"] is None
    run_id = env.runs[PID][0]
    history = list(build_graph(env.saver).get_state_history(run_config(PID)))
    assert history and {h.metadata["run_id"] for h in history} == {run_id}
    page = env.client.get(f"/api/projects/{PID}").json()
    assert page["needs_retry"] is True and page["run_reply"] == {"customer": "我要做个定位手表", "user": ""} and page["agent_running"] is False
    assert env.send("白牌，直接量产，500 台") == (409, {"detail": "retry required"})
    picks = len(fake.pick_calls)
    code, events = env.retry()
    done = events[-1][1]
    assert events[-1][0] == "done" and done["status"] == "wait_gap_reply"
    assert done["needs_retry"] is False and done["run_reply"] is None
    assert len(fake.pick_calls) == picks
    assert [m["speaker"] for m in done["messages"]] == ["customer", "ai"]
    assert PID not in env.runs and env.locks[PID] is None
    assert done == env.client.get(f"/api/projects/{PID}").json()


def test_crash_then_retry_to_quote(env, fake):
    env.send("我要做个定位手表")
    env.send("白牌，直接量产，500 台")
    before = env.projects[PID]["checkpoint_id"]
    fake.generate_options = _fail_once(fake.generate_options)
    code, events = env.send("固件我们自己的")
    assert events[-1] == ("failed", {})
    assert env.projects[PID]["checkpoint_id"] == before and env.projects[PID]["status"] == "wait_gap_reply"
    understood = len(fake.understand_calls)
    code, events = env.retry()
    done = events[-1][1]
    assert done["status"] == "wait_quote_feedback" and done["quote"] is not None
    assert len(fake.understand_calls) == understood
    texts = [m["text"] for m in done["messages"]]
    assert texts.count("固件我们自己的") == 1
    assert [m["speaker"] for m in done["messages"]] == ["customer", "ai"] * 3
    code, events = env.send("就按 A 吧")
    assert events[-1][1]["status"] == "accepted"


def test_retry_without_checkpoint_of_run(env, fake, monkeypatch):
    env.send("我要做个定位手表")
    connected = graph.postgres_checkpointer
    monkeypatch.setattr(graph, "postgres_checkpointer", _fail_once(connected))
    code, events = env.send("白牌，直接量产，500 台")
    assert events[-1] == ("failed", {})
    assert list(build_graph(env.saver).get_state_history(run_config(PID), filter={"run_id": env.runs[PID][0]})) == []
    code, events = env.retry()
    done = events[-1][1]
    assert done["status"] == "wait_gap_reply"
    assert [m["text"] for m in done["messages"]][2] == "白牌，直接量产，500 台"
    assert [m["speaker"] for m in done["messages"]] == ["customer", "ai"] * 2


def test_crash_lock_not_released(env, fake, monkeypatch):
    fake.extract_answers = _fail_once(fake.extract_answers)

    def broken(cur, pid, locked_at):
        raise ConnectionError("连不上库")

    monkeypatch.setattr(projects_db, "release_lock", broken)
    code, events = env.send("我要做个定位手表")
    assert events[-1] == ("failed", {})
    page = env.client.get(f"/api/projects/{PID}").json()
    assert page["agent_running"] is True and page["needs_retry"] is False
    assert env.retry() == (409, {"detail": "agent running"})
    env.locks[PID] = None
    assert env.client.get(f"/api/projects/{PID}").json()["needs_retry"] is True
    code, events = env.retry()
    assert events[-1][1]["status"] == "wait_gap_reply"


def test_retry_rejected(env, fake):
    assert env.retry() == (409, {"detail": "nothing to retry"})
    env.send("我要做个定位手表")
    assert env.retry() == (409, {"detail": "nothing to retry"})
    assert env.locks[PID] is None
    env.locks[PID], env.runs[PID] = 99, ("9b2d7e41-3c5a-4f80-a1e6-2d7c9f0b5a13", "白牌，直接量产，500 台")
    assert env.retry() == (409, {"detail": "agent running"})
    assert env.locks[PID] == 99


@pytest.mark.parametrize("pid", ["7d8e9f0a-0000-0000-0000-000000000000", "abc"])
def test_retry_not_found(env, pid):
    response = env.client.post(f"/api/projects/{pid}/retry")
    assert response.status_code == 404


def test_retry_count(env, fake):
    calls = []
    real = fake.extract_answers

    def broken_four_times(*args):
        calls.append(args)
        if len(calls) <= 4:
            raise TimeoutError("模型超时")
        return real(*args)

    fake.extract_answers = broken_four_times
    assert env.send("我要做个定位手表")[1][-1] == ("failed", {})
    assert env.client.get(f"/api/projects/{PID}").json()["retry_count"] == 0
    for count in (1, 2, 3):
        assert env.retry()[1][-1] == ("failed", {})
        page = env.client.get(f"/api/projects/{PID}").json()
        assert page["needs_retry"] is True and page["retry_count"] == count
    done = env.retry()[1][-1][1]
    assert done["status"] == "wait_gap_reply" and done["retry_count"] == 0
    assert env.client.get(f"/api/projects/{PID}").json()["retry_count"] == 0
