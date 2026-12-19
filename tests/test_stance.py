import pytest

from quote_graph import llm, stance
from tests.fake_llm import FakeClient, Reply

CONFIG = llm.load_config("stance")
MESSAGES = [
    "Customer: 想做个定位器，就用 pt30",
    "AI: 报价：A 方案 NW-PT30，500 台 $38,000.00",
    "Sales: 不要 pt30 了，换 pt20",
]
MODELS = ["NW-PT20", "NW-PT30"]
GOOD = {
    "NW-PT20": {"stance": "want", "evidence": "换 pt20"},
    "NW-PT30": {"stance": "exclude", "evidence": "不要 pt30 了"},
}


def test_schema_requires_every_model():
    schema = stance.build_schema(MODELS)["schema"]
    assert schema["required"] == MODELS and list(schema["properties"]) == MODELS
    assert schema["additionalProperties"] is False
    one = schema["properties"]["NW-PT30"]
    assert one["required"] == ["stance", "evidence"] and one["additionalProperties"] is False
    assert one["properties"]["stance"]["enum"] == ["want", "exclude", "mention"]


def test_prompt():
    client = FakeClient(GOOD)
    stance.read_stances(client, MESSAGES, MODELS, CONFIG)
    system, user = client.calls[0]["messages"]
    assert system["content"] == stance.SYSTEM_PROMPT
    assert '"Sales: " is our own salesperson' in system["content"] and 'record what "Sales: " says' in system["content"]
    assert "the final decision counts" in system["content"]
    text = user["content"]
    assert text.startswith("Models named:\n- NW-PT20 (") and "\n- NW-PT30 (Pet GPS Tracker)" in text
    assert text.endswith("Conversation:\n" + "\n".join(MESSAGES))
    assert client.calls[0]["model"] == CONFIG.model


def test_no_models_no_call():
    client = FakeClient()
    assert stance.read_stances(client, MESSAGES, [], CONFIG) == {}
    assert client.calls == []


@pytest.mark.parametrize(
    "messages, payload, expect",
    [
        (["Customer: 就用 pt30 做"], {"NW-PT30": {"stance": "want", "evidence": "就用 pt30 做"}}, {"NW-PT30": "want"}),
        (["Customer: 想做个定位器", "Sales: PT30 就别推了"], {"NW-PT30": {"stance": "exclude", "evidence": "PT30 就别推了"}},
         {"NW-PT30": "exclude"}),
        (["Sales: PT30 支持 LTE-M 吗"], {"NW-PT30": {"stance": "mention", "evidence": "pt30  支持 LTE-M 吗"}}, {"NW-PT30": "mention"}),
        (["Customer: 想做个定位器", "Sales: PT30 就别推了"], {"NW-PT30": {"stance": "exclude", "evidence": "Sales: PT30 就别推了"}},
         {"NW-PT30": "exclude"}),
        (MESSAGES, GOOD, {"NW-PT20": "want", "NW-PT30": "exclude"}),
    ],
)
def test_reads_stances(messages, payload, expect):
    models = list(payload)
    client = FakeClient(payload)
    result = stance.read_stances(client, messages, models, CONFIG)
    assert result == expect and list(result) == models
    assert len(client.calls) == 1


@pytest.mark.parametrize(
    "bad, problem",
    [
        ({"stance": "want", "evidence": "AI: 报价：A 方案 NW-PT30"}, "evidence for NW-PT30 'AI: 报价：A 方案 NW-PT30' is not in what the customer or sales said"),
        ({"stance": "exclude", "evidence": " "}, "evidence for NW-PT30 is empty"),
        ({"stance": "want", "evidence": "A 方案 NW-PT30"}, "evidence for NW-PT30 'A 方案 NW-PT30' is not in what the customer or sales said"),
        ({"stance": "exclude", "evidence": "PT30 太贵了"}, "evidence for NW-PT30 'PT30 太贵了' is not in what the customer or sales said"),
        ({"stance": "exclude", "evidence": "不要"}, "evidence for NW-PT30 '不要' does not mention NW-PT30"),
        ({"stance": "exclude", "evidence": "换 pt20"}, "evidence for NW-PT30 '换 pt20' does not mention NW-PT30"),
    ],
)
def test_retry_with_problems(bad, problem):
    client = FakeClient({**GOOD, "NW-PT30": bad}, GOOD)
    assert stance.read_stances(client, MESSAGES, MODELS, CONFIG) == {"NW-PT20": "want", "NW-PT30": "exclude"}
    assert len(client.calls) == 2
    retry = client.calls[1]["messages"]
    assert retry[:2] == client.calls[0]["messages"]
    assert retry[2]["role"] == "assistant" and bad["evidence"] in retry[2]["content"]
    assert retry[3] == {"role": "user", "content": f"The reply above has these problems. Answer again in full:\n- {problem}"}


def test_missing_model_is_a_problem():
    client = FakeClient({"NW-PT20": GOOD["NW-PT20"]}, GOOD)
    assert stance.read_stances(client, MESSAGES, MODELS, CONFIG) == {"NW-PT20": "want", "NW-PT30": "exclude"}
    assert client.calls[1]["messages"][3]["content"].endswith("- NW-PT30 is missing")


def test_two_bad_answers_all_mention(capsys):
    bad = {**GOOD, "NW-PT30": {"stance": "exclude", "evidence": "不要"}}
    client = FakeClient(bad, bad)
    assert stance.read_stances(client, MESSAGES, MODELS, CONFIG) == {"NW-PT20": "mention", "NW-PT30": "mention"}
    assert len(client.calls) == 2
    assert "[stance] treating all as mention: evidence for NW-PT30 '不要' does not mention NW-PT30" in capsys.readouterr().out


@pytest.mark.parametrize(
    "replies",
    [
        [Reply(error=RuntimeError("connection reset"))],
        [Reply(content='{"NW-PT20": {"sta', finish_reason="length")],
        [Reply(content=None, refusal="不能回答")],
        [{**GOOD, "NW-PT30": {"stance": "exclude", "evidence": "不要"}}, Reply(error=RuntimeError("timeout"))],
    ],
)
def test_call_failed_all_mention(replies, capsys):
    client = FakeClient(*replies)
    assert stance.read_stances(client, MESSAGES, MODELS, CONFIG) == {"NW-PT20": "mention", "NW-PT30": "mention"}
    assert len(client.calls) == len(replies)
    assert "[stance] treating all as mention: " in capsys.readouterr().out


def test_bundle_problems():
    messages = ["Customer: We would like 100 NW-AT03 or NW-AT05 trackers and 50 NW-KW01 watches", "AI: NW-KW01 报价……"]
    models = ["NW-AT03", "NW-AT05", "NW-KW01"]

    def group(ms, qty=None, quote=""):
        return {"models": ms, "quantity": qty, "quantity_evidence": quote}
    good = {"groups": [group(["NW-AT03", "NW-AT05"], 100, "100 NW-AT03"), group(["NW-KW01"], 50, "50 NW-KW01 watches")],
            "evidence": "Customer: NW-AT05 trackers and 50 NW-KW01 watches"}
    assert stance._bundle_problems(good, messages, models) == []
    assert "NW-AT05 must be in exactly one group, found in 0" in stance._bundle_problems(
        {**good, "groups": [group(["NW-AT03"]), group(["NW-KW01"])]}, messages, models)
    assert stance._bundle_problems({**good, "evidence": "NW-KW01 报价"}, messages, models) == [
        "evidence 'NW-KW01 报价' is not in what the customer or sales said"]
    assert stance._bundle_problems({**good, "evidence": "50 NW-KW01 watches"}, messages, models) == [
        "with two or more groups, evidence '50 NW-KW01 watches' must mention models from different groups"]
    bad = {**good, "groups": [group(["NW-AT03", "NW-AT05"], 200, "100 NW-AT03"), good["groups"][1]]}
    assert stance._bundle_problems(bad, messages, models) == ["quantity 200 of group 1 must appear in quantity_evidence '100 NW-AT03'"]
    bad = {**good, "groups": [group(["NW-AT03", "NW-AT05"], 100, "100 trackers"), good["groups"][1]]}
    assert stance._bundle_problems(bad, messages, models) == ["quantity_evidence of group 1 '100 trackers' is not in what the customer or sales said"]
    bad = {**good, "groups": [group(["NW-AT03", "NW-AT05"], 0, "100 NW-AT03"), good["groups"][1]]}
    assert stance._bundle_problems(bad, messages, models) == ["quantity of group 1 must be greater than 0, got 0"]
    two = ["Customer: We would like the NW-AT03 or NW-AT05 tracker", "Sales: 产品形态：磁吸盒，加 NW-KW01 手表"]
    two_lines = {"groups": [group(["NW-AT03", "NW-AT05"]), group(["NW-KW01"])],
                 "evidence": "Customer: We would like the NW-AT03 or NW-AT05 tracker\nSales: 加 NW-KW01 手表"}
    assert stance._bundle_problems(two_lines, two, models) == []
    assert stance._bundle_problems({**two_lines, "evidence": "Customer: NW-AT03 tracker\nSales: 加 NW-KW02 手表"}, two, models) != []
    assert stance._bundle_problems({"groups": [group(models)], "evidence": "50 NW-KW01 watches"}, messages, models) == []
