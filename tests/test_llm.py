import pytest

from quote_graph import llm
from tests.fake_llm import FakeClient, Reply

SCHEMA = {"name": "t", "strict": True, "schema": {"type": "object"}}
MESSAGES = [{"role": "user", "content": "你好"}]


def test_load_config():
    pick = llm.load_config("pick")
    assert pick == llm.LLMConfig(model="gpt-4.1", max_tokens=800, temperature=0.0, request_timeout_seconds=30.0)
    assert llm.load_config("analyze").model == "gpt-4.1"
    assert llm.load_config("phrase").model == "gpt-4.1"


def test_call_json_sends_config():
    client = FakeClient({"ok": True})
    config = llm.load_config("pick")
    assert llm.call_json(client, MESSAGES, SCHEMA, config) == {"ok": True}
    sent = client.calls[0]
    assert sent["model"] == "gpt-4.1" and sent["messages"] == MESSAGES
    assert sent["response_format"] == {"type": "json_schema", "json_schema": SCHEMA}
    assert (sent["max_tokens"], sent["temperature"], sent["timeout"]) == (800, 0.0, 30.0)


@pytest.mark.parametrize(
    "reply, expect",
    [
        (Reply(error=ConnectionError("断网了")), "request failed: ConnectionError"),
        (Reply({"ok": True}, finish_reason="length"), "truncated"),
        (Reply(content=None, refusal="不能回答"), "model refused"),
        (Reply(content=None), "returned no content"),
        (Reply(content='{"ok": '), "not valid JSON"),
        (Reply(content="[]"), "not an object"),
    ],
)
def test_call_json_failures(reply, expect):
    with pytest.raises(llm.LLMCallFailed, match=expect):
        llm.call_json(FakeClient(reply), MESSAGES, SCHEMA, llm.load_config("pick"))


def test_env_file_key(tmp_path, monkeypatch):
    monkeypatch.setattr(llm, "ROOT", tmp_path)
    assert llm._env_file_key() is None
    (tmp_path / ".env").write_text('# 注释\nDATABASE_URL=x\nOPENAI_API_KEY="sk-test"\n', encoding="utf-8")
    assert llm._env_file_key() == "sk-test"
    (tmp_path / ".env").write_text("DATABASE_URL=x\n", encoding="utf-8")
    assert llm._env_file_key() is None


def test_conftest_blocks_real_client():
    with pytest.raises(RuntimeError, match="conftest"):
        llm.build_llm_client()
