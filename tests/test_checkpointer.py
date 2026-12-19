from contextlib import contextmanager

from pricing.quote import OptionSpec
from quote_graph import graph
from quote_graph.graph import STATE_TYPES, make_checkpointer, postgres_checkpointer

SPEC = OptionSpec(key="A", model="NW-PT30", assume={"base_route": "white_label"}, why="公版直接贴牌出货最快")


def _check_serde(serde):
    assert serde._allowed_msgpack_modules == {(t.__module__, t.__name__) for t in STATE_TYPES}
    back = serde.loads_typed(serde.dumps_typed(SPEC))
    assert type(back) is OptionSpec and back == SPEC


def test_memory_checkpointer():
    _check_serde(make_checkpointer().serde)


def test_postgres_checkpointer(monkeypatch):
    opened = []

    @contextmanager
    def fake_connect(conn_string, **kwargs):
        opened.append((conn_string, kwargs))
        yield object()

    monkeypatch.setattr(graph.db, "connection_url", lambda direct=False: "direct-url" if direct else "pooled-url")
    monkeypatch.setattr(graph.Connection, "connect", fake_connect)
    with postgres_checkpointer() as saver:
        assert opened == [("direct-url", {"autocommit": True, "prepare_threshold": 0, "row_factory": graph.dict_row})]
        _check_serde(saver.serde)
