import pytest

from quote_graph import feedback, knowledge, llm
from quote_graph.state import FEEDBACK_KINDS
from tests.fake_llm import FakeClient, Reply

CONFIG = llm.load_config("feedback")
ARCHETYPE = knowledge.archetypes()["gps_tracker"]

VIEW = {
    "archetype": {"key": "gps_tracker", "name": "GPS trackers and finder tags"},
    "can_quote": True,
    "options": [
        {"key": "A", "model": "NW-PT30", "model_name": "Pet GPS Tracker", "why": "走 LTE-M、IP67 防水，公版直接贴牌",
         "manual_reason": None, "scenarios": []},
        {"key": "B", "model": None, "model_name": None, "why": "按客户描述的产品记下需求，交给工程师评估",
         "manual_reason": "不在现有公版范围内", "scenarios": []},
    ],
    "gaps": [],
}
MESSAGES = ["Sales: 我要做个定位手表，白牌，500 台", "AI: 报价：A 方案 NW-PT30，500 台 $38,000.00 到 $38,000.00"]


def _read(payload, message, user=""):
    payload = {**payload}
    if payload.get("kind") == "revise" and "changes" not in payload:
        payload["changes"] = [{"text": payload.pop("kind_evidence", ""), "type": "requirement"}]
    if "questions" in payload:
        payload["questions"] = [q if isinstance(q, dict) else {"text": q, "type": "question"} for q in payload["questions"]]
    client = FakeClient({"kind_evidence": "", "changes": [], "questions": [], "options": [], "price_changes": [], "engineer_requests": [], **payload})
    lines = [f"Customer: {message}", *([f"Sales: {user}"] if user else [])]
    turn = "\n".join(lines)
    fb = feedback.read_feedback(client, [*MESSAGES, *lines], turn, VIEW, ARCHETYPE, CONFIG)
    assert fb.pop("text") == turn
    return fb, client


def _q(text, asked_by="customer"):
    return {"text": text, "asked_by": asked_by}


def test_schema():
    schema = feedback.build_schema(["A", "B"])["schema"]
    assert schema["properties"]["kind"]["enum"] == ["clarify", "revise", "accept", "end"]
    assert FEEDBACK_KINDS == ("clarify", "revise", "accept", "end")
    change = schema["properties"]["changes"]["items"]
    assert change["required"] == ["text", "type"] and change["properties"]["type"]["enum"] == ["requirement", "option"]
    assert schema["properties"]["options"]["items"]["enum"] == ["A", "B"]
    assert schema["additionalProperties"] is False
    assert schema["required"] == ["kind", "kind_evidence", "changes", "questions", "options", "price_changes", "engineer_requests"]
    assert schema["properties"]["price_changes"] == {"type": "array", "items": {"type": "string"}}
    assert schema["properties"]["engineer_requests"] == {"type": "array", "items": {"type": "string"}}
    item = schema["properties"]["questions"]["items"]
    assert item["required"] == ["text", "type"] and item["additionalProperties"] is False
    assert item["properties"]["type"]["enum"] == ["question", "request"]


def test_prompt():
    _, client = _read({"kind": "clarify"}, "认证费为什么要这么多")
    system, user = client.calls[0]["messages"]
    assert system["content"] == feedback.SYSTEM_PROMPT
    text = user["content"]
    assert "- A: NW-PT30 (Pet GPS Tracker). 走 LTE-M、IP67 防水，公版直接贴牌" in text
    assert "- B: no matching base model. 按客户描述的产品记下需求，交给工程师评估" in text
    for f in ARCHETYPE["required_fields"]:
        assert f["label"] in text
    assert text.endswith("The turn to analyse: Customer: 认证费为什么要这么多") and MESSAGES[1] in text
    assert '"The turn to analyse" is sent by our salesperson' in system["content"]
    assert "Asking us to re-quote after a change is a request" in system["content"]
    assert "price_changes: spans that directly set a price or a discount" in system["content"]
    assert "they are not questions and not" in system["content"] and "A budget or target unit price is a requirement change" in system["content"]
    assert "if it touches an item in the requirement list it is a requirement" in system["content"]
    assert "'add a 5000 tier', 'no gift box, standard packaging'" in system["content"]
    assert "When unsure between requirement and option, use requirement" in system["content"]
    assert client.calls[0]["model"] == CONFIG.model


@pytest.mark.parametrize(
    "said, user, expect",
    [
        (["认证费为什么要这么多"], "", [_q("认证费为什么要这么多")]),
        (["认证费为什么要这么多", "模具费怎么来的"], "模具费怎么来的", [_q("认证费为什么要这么多"), _q("模具费怎么来的", "user")]),
        ([], "", [_q("认证费为什么要这么多")]),
        ([], "模具费怎么来的", [_q("认证费为什么要这么多"), _q("模具费怎么来的", "user")]),
        (["认证费的构成是什么"], "", [_q("认证费为什么要这么多")]),
    ],
)
def test_clarify_questions(said, user, expect):
    fb, _ = _read({"kind": "clarify", "questions": said}, "认证费为什么要这么多", user)
    assert fb == {"kind": "clarify", "questions": expect, "price_changes": [], "engineer_requests": [], "requirement_changes": [], "option_changes": [], "options": [], "failed": False}


def test_request_not_answered():
    message = "We'll do the ID ourselves. Can you re-quote with only structural engineering? And how long is EVT?"
    fb, _ = _read(
        {"kind": "revise", "kind_evidence": "We'll do the ID ourselves.",
         "questions": [{"text": "Can you re-quote with only structural engineering?", "type": "request"}, "how long is EVT?"]},
        message,
    )
    assert fb["kind"] == "revise" and fb["questions"] == [_q("how long is EVT?")]


def test_only_price_change():
    fb, _ = _read({"kind": "clarify", "price_changes": ["模具费按 8000 报"]}, "", "模具费按 8000 报")
    assert fb == {"kind": "clarify", "questions": [], "price_changes": [_q("模具费按 8000 报", "user")], "engineer_requests": [], "requirement_changes": [], "option_changes": [], "options": [],
                  "failed": False}


def test_price_change_evidence_downgrades_revise():
    fb, _ = _read({"kind": "revise", "kind_evidence": "模具费按 8000 报", "price_changes": ["模具费按 8000 报"]},
                  "", "模具费按 8000 报")
    assert fb["kind"] == "clarify" and fb["price_changes"] == [_q("模具费按 8000 报", "user")] and fb["questions"] == []
    fb, _ = _read({"kind": "revise", "kind_evidence": "九折", "price_changes": ["单价打个九折"]}, "单价打个九折")
    assert fb["kind"] == "clarify"


def test_revise_with_price_change():
    message = "数量改成 800 台，单价打个九折"
    fb, _ = _read({"kind": "revise", "kind_evidence": "数量改成 800 台", "price_changes": ["单价打个九折"]}, message)
    assert fb == {"kind": "revise", "questions": [], "price_changes": [_q("单价打个九折")], "engineer_requests": [], "requirement_changes": ["数量改成 800 台"],
                  "option_changes": [], "options": [], "failed": False}


def test_price_change_must_be_said_and_not_also_question():
    message = "模具费按 8000 报，认证要多久"
    fb, _ = _read({"kind": "clarify", "questions": ["模具费按 8000 报", "认证要多久"],
                   "price_changes": ["模具费按 8000 报", "单价改为九折"]}, message)
    assert fb["price_changes"] == [_q("模具费按 8000 报")] and fb["questions"] == [_q("认证要多久")]


def test_revise_with_question():
    fb, _ = _read(
        {"kind": "revise", "kind_evidence": "数量改 800 台", "questions": ["认证费怎么这么贵"]},
        "数量改 800 台，认证费怎么这么贵",
    )
    assert fb == {"kind": "revise", "questions": [_q("认证费怎么这么贵")], "price_changes": [], "engineer_requests": [], "requirement_changes": ["数量改 800 台"],
                  "option_changes": [], "options": [], "failed": False}


@pytest.mark.parametrize(
    "said, expect",
    [
        ([], []),
        (["认证费为什么贵"], []),
        ([" Why so  EXPENSIVE "], [_q("Why so  EXPENSIVE")]),
        (["Customer: why so expensive"], [_q("why so expensive")]),
    ],
)
def test_questions_must_be_said(said, expect):
    message = "change to 800 units, why so expensive"
    fb, _ = _read({"kind": "revise", "kind_evidence": "change to 800 units", "questions": said}, message)
    assert fb["kind"] == "revise" and fb["questions"] == expect


@pytest.mark.parametrize("kind", ["revise", "accept", "end"])
@pytest.mark.parametrize("evidence", ["", "就按 A 吧"])
def test_kind_needs_evidence(kind, evidence):
    fb, _ = _read({"kind": kind, "kind_evidence": evidence, "options": ["A"]}, "好的")
    assert fb == {"kind": "clarify", "questions": [_q("好的")], "price_changes": [], "engineer_requests": [], "requirement_changes": [], "option_changes": [], "options": [], "failed": False}


@pytest.mark.parametrize(
    "message, options, expect",
    [
        ("就按 A 吧", ["A"], ["A"]),
        ("B 和 A 都要", ["B", "A", "B"], ["A", "B"]),
        ("可以，下单", [], []),
    ],
)
def test_accept_options(message, options, expect):
    fb, _ = _read({"kind": "accept", "kind_evidence": message, "options": options}, message)
    assert fb["kind"] == "accept" and fb["options"] == expect and fb["questions"] == []


def test_options_only_for_accept():
    fb, _ = _read({"kind": "revise", "changes": [{"text": "只要 A 就行", "type": "option"}], "options": ["A"]}, "只要 A 就行")
    assert fb == {"kind": "revise", "questions": [], "price_changes": [], "engineer_requests": [], "requirement_changes": [], "option_changes": ["只要 A 就行"],
                  "options": [], "failed": False}


def _changes(*pairs):
    return [{"text": text, "type": kind} for text, kind in pairs]


@pytest.mark.parametrize(
    "message, changes, kind, requirement_changes, option_changes",
    [
        ("数量改成 800 台", _changes(("数量改成 800 台", "requirement")), "revise", ["数量改成 800 台"], []),
        ("不要礼盒了，用标准包装", _changes(("不要礼盒了，用标准包装", "requirement")), "revise", ["不要礼盒了，用标准包装"], []),
        ("再加一档 5000 台", _changes(("再加一档 5000 台", "requirement")), "revise", ["再加一档 5000 台"], []),
        ("PT20 也报一个", _changes(("PT20 也报一个", "option")), "revise", [], ["PT20 也报一个"]),
        ("换成 AT03，数量改成 500 台", _changes(("换成 AT03", "option"), ("数量改成 500 台", "requirement")),
         "revise", ["数量改成 500 台"], ["换成 AT03"]),
        ("固件你们做。认证你们办。六月先试点 20 台",
         _changes(("固件你们做", "requirement"), ("认证由你们办理", "requirement"), ("六月先试点 20 台", "requirement")),
         "revise", ["固件你们做", "六月先试点 20 台"], []),
        ("好的", _changes(("数量改成 800 台", "requirement")), "clarify", [], []),
        ("好的", [], "clarify", [], []),
    ],
)
def test_changes_are_kept_per_segment(message, changes, kind, requirement_changes, option_changes):
    fb, _ = _read({"kind": "revise", "changes": changes}, message)
    assert (fb["kind"], fb["requirement_changes"], fb["option_changes"]) == (kind, requirement_changes, option_changes)


def test_changes_ignored_unless_revise():
    fb, _ = _read({"kind": "accept", "kind_evidence": "就按 A 吧", "options": ["A"], "changes": _changes(("B 不用了", "option"))},
                  "就按 A 吧，B 不用了")
    assert fb["kind"] == "accept" and fb["requirement_changes"] == fb["option_changes"] == [] and fb["options"] == ["A"]


def test_end():
    fb, _ = _read({"kind": "end", "kind_evidence": "算了，不做了"}, "算了，不做了")
    assert fb == {"kind": "end", "questions": [], "price_changes": [], "engineer_requests": [], "requirement_changes": [], "option_changes": [], "options": [], "failed": False}


@pytest.mark.parametrize(
    "reply",
    [
        Reply(error=RuntimeError("connection reset")),
        Reply(content='{"kind": "acc', finish_reason="length"),
        Reply(content=None, refusal="不能回答"),
    ],
)
def test_call_failed_hands_over(reply, capsys):
    client = FakeClient(reply)
    turn = "Customer: 就按 A 吧\nSales: 先问下交期"
    fb = feedback.read_feedback(client, [*MESSAGES, *turn.split("\n")], turn, VIEW, ARCHETYPE, CONFIG)
    assert fb == {"kind": "clarify", "text": turn, "questions": [_q("就按 A 吧"), _q("先问下交期", "user")], "price_changes": [],
                  "engineer_requests": [], "requirement_changes": [], "option_changes": [], "options": [], "failed": True}
    assert "[feedback] model call failed" in capsys.readouterr().out
    assert len(client.calls) == 1


def test_only_engineer_request():
    fb, _ = _read({"kind": "clarify", "engineer_requests": ["能不能赶上三月中旬我们答不了，转工程师"]}, "", "能不能赶上三月中旬我们答不了，转工程师")
    assert fb["kind"] == "clarify" and fb["questions"] == []
    assert fb["engineer_requests"] == [_q("能不能赶上三月中旬我们答不了，转工程师", "user")]


def test_engineer_request_drops_overlapping_question_and_change():
    fb, _ = _read({"kind": "revise", "changes": [{"text": "赶上三月中旬", "type": "requirement"}],
                   "questions": [{"text": "能不能赶上三月中旬", "type": "question"}], "engineer_requests": ["能不能赶上三月中旬我们答不了，转工程师"]},
                  "", "能不能赶上三月中旬我们答不了，转工程师")
    assert fb["kind"] == "clarify" and fb["questions"] == [] and fb["requirement_changes"] == []
    assert fb["engineer_requests"] == [_q("能不能赶上三月中旬我们答不了，转工程师", "user")]


def test_engineer_request_only_from_sales_column():
    fb, _ = _read({"kind": "clarify", "engineer_requests": ["please check with your engineers"]}, "please check with your engineers")
    assert fb["engineer_requests"] == [] and fb["questions"] == [_q("please check with your engineers")]


def test_statement_is_not_a_question():
    fb, _ = _read({"kind": "revise", "kind_evidence": "数量改成 800 台", "questions": ["交期能赶上三月中旬"]}, "数量改成 800 台，交期能赶上三月中旬")
    assert fb["kind"] == "revise" and fb["questions"] == []
    fb, _ = _read({"kind": "clarify", "questions": ["模具费 17000 怎么来的", "这个先按 500 台报"]}, "好的", user="模具费 17000 怎么来的，这个先按 500 台报")
    assert fb["questions"] == [_q("模具费 17000 怎么来的", "user"), _q("这个先按 500 台报", "user")]
