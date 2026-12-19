import pytest
from langgraph.types import Command, StateSnapshot

from api.run_status import status_after_run
from quote_graph.graph import build_graph, make_checkpointer, run_config
from quote_graph.state import initial_state
from test_graph import ONE_SHOT, PROJECT, Fake


@pytest.fixture
def fake(monkeypatch):
    f = Fake()
    f.install(monkeypatch)
    return f


def _run(*lines):
    g = build_graph(make_checkpointer())
    g.invoke(initial_state({"customer": lines[0], "user": ""}), run_config(PROJECT))
    for line in lines[1:]:
        g.invoke(Command(resume={"customer": line, "user": ""}), run_config(PROJECT))
    last = g.get_state(run_config(PROJECT)).config["configurable"]["checkpoint_id"]
    return g.get_state(run_config(PROJECT, last))


@pytest.mark.parametrize(
    "lines, status",
    [
        (("你好，想问问价格",), "wait_product"),
        (("我要做个定位手表",), "wait_gap_reply"),
        ((ONE_SHOT,), "wait_quote_feedback"),
        (("算了，不需要了",), "ended"),
        (("我要做个定位手表", "算了，不需要了"), "ended"),
        ((ONE_SHOT, "算了，不需要了"), "ended"),
        ((ONE_SHOT, "就按 A 吧"), "accepted"),
    ],
)
def test_status_after_run(fake, lines, status):
    assert status_after_run(_run(*lines)) == status


def _snapshot(values, next=(), interrupts=()):
    return StateSnapshot(values, next, {}, None, None, None, (), interrupts)


def test_mid_run_raises():
    with pytest.raises(ValueError, match="without an interrupt"):
        status_after_run(_snapshot({}, next=("pick_archetype",)))


def test_unknown_end_raises():
    values = {"quote_feedback": None, "ai_message": None}
    with pytest.raises(ValueError, match="END"):
        status_after_run(_snapshot(values))
