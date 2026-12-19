import pytest

from quote_graph import knowledge, llm, pick
from tests.fake_llm import FakeClient

CONFIG = llm.load_config("pick")


def _pick(payload, message, current=None, messages=None, mentions=()):
    payload = {"intent": "continue", "intent_evidence": "", "questions": [], "quote_request": "", "price_changes": [], "engineer_requests": [],
               **payload}
    payload["questions"] = [q if isinstance(q, dict) else {"text": q, "type": "question"} for q in payload["questions"]]
    payload["questions"] = [{"info_request": "", **q} for q in payload["questions"]]
    client = FakeClient(payload)
    archetypes = knowledge.archetypes()
    picked, intent, questions, price_changes, engineer_requests, intent_text = pick.read_archetype(
        client, messages or [f"Sales: {message}"], message, archetypes, current, list(mentions), CONFIG
    )
    client.questions = questions
    client.price_changes = price_changes
    client.engineer_requests = engineer_requests
    client.intent_text = intent_text
    return picked, intent, client


def test_schema_only_allows_known_keys():
    schema = pick.build_schema(knowledge.archetypes())["schema"]
    assert schema["properties"]["archetype"]["enum"] == ["air_quality_monitor", "gps_tracker", "none", "unclear"]
    assert schema["additionalProperties"] is False
    assert schema["required"] == [
        "archetype", "evidence", "intent", "intent_evidence", "questions", "quote_request", "price_changes", "engineer_requests"
    ]
    assert schema["properties"]["questions"]["items"] == {
        "type": "object",
        "additionalProperties": False,
        "required": ["text", "type", "info_request"],
        "properties": {"text": {"type": "string"}, "type": {"type": "string", "enum": ["question", "quote_request"]},
                       "info_request": {"type": "string"}},
    }
    assert schema["properties"]["price_changes"] == {"type": "array", "items": {"type": "string"}}
    assert schema["properties"]["intent"]["enum"] == ["continue", "skip_rest", "end"]


def test_prompt_has_descriptions_and_conversation():
    lines = ["Sales: 我要做个定位手表", "AI: 想先确认这几项：Starting point", "Sales: 其实我要的是空气检测仪"]
    _, _, client = _pick({"archetype": "air_quality_monitor", "evidence": "空气检测仪"}, "其实我要的是空气检测仪", "gps_tracker", lines)
    system, user = client.calls[0]["messages"]
    assert system["role"] == "system" and "none" in system["content"] and "unclear" in system["content"]
    text = user["content"]
    for a in knowledge.archetypes().values():
        if a.get("fallback"):
            assert a["key"] not in text and a["description"] not in text
        else:
            assert a["description"] in text and a["scope"]["includes"] in text
    assert "Current archetype: gps_tracker" in text
    assert "\n".join(lines) in text
    assert text.endswith("The turn to analyse: 其实我要的是空气检测仪\n\nModels named in this turn: none")
    assert "required_fields" not in text and "base_route" not in text


@pytest.mark.parametrize(
    "payload, message, current, expect",
    [
        ({"archetype": "gps_tracker", "evidence": "定位手表"}, "我要做个定位手表", None, "gps_tracker"),
        ({"archetype": "gps_tracker", "evidence": "AI note taker"}, "We need an AI  Note Taker", None, "gps_tracker"),
        ({"archetype": "unclear", "evidence": ""}, "先做 500 台", "gps_tracker", "gps_tracker"),
        ({"archetype": "gps_tracker", "evidence": ""}, "先做 500 台", "gps_tracker", "gps_tracker"),
        ({"archetype": "unclear", "evidence": ""}, "你好，想问问价格", None, None),
        ({"archetype": "unclear", "evidence": ""}, "先做 500 台", "generic_hardware", "generic_hardware"),
        ({"archetype": "air_quality_monitor", "evidence": "空气检测仪"}, "其实我要的是空气检测仪", "gps_tracker", "air_quality_monitor"),
        ({"archetype": "none", "evidence": "智能手表"}, "你们能做智能手表吗", None, "generic_hardware"),
        ({"archetype": "none", "evidence": "智能手表"}, "其实是智能手表", "gps_tracker", "generic_hardware"),
        ({"archetype": "none", "evidence": ""}, "先做 500 台", "gps_tracker", "gps_tracker"),
        ({"archetype": "none", "evidence": ""}, "先做 500 台", "generic_hardware", "generic_hardware"),
        ({"archetype": "gps_tracker", "evidence": "定位手表"}, "其实就是个定位手表", "generic_hardware", "gps_tracker"),
        ({"archetype": "air_quality_monitor", "evidence": ""}, "先做 500 台", "gps_tracker", "gps_tracker"),
        ({"archetype": "air_quality_monitor", "evidence": "空气检测仪"}, "先做 500 台", "gps_tracker", "gps_tracker"),
        ({"archetype": "gps_tracker", "evidence": ""}, "你好，想问问价格", None, None),
    ],
)
def test_read_archetype(payload, message, current, expect):
    got, _, _ = _pick(payload, message, current)
    assert got == expect


def test_uses_pick_config():
    _, _, client = _pick({"archetype": "gps_tracker", "evidence": "定位手表"}, "我要做个定位手表")
    assert client.calls[0]["model"] == CONFIG.model


@pytest.mark.parametrize(
    "current, shown",
    [(None, "Current archetype: not set yet"), ("generic_hardware", "Current archetype: none (fits no archetype)"), ("air_quality_monitor", "Current archetype: air_quality_monitor")],
)
def test_prompt_current(current, shown):
    _, _, client = _pick({"archetype": "unclear", "evidence": ""}, "先做 500 台", current)
    assert shown in client.calls[0]["messages"][1]["content"]


@pytest.mark.parametrize(
    "intent, said, message, current, expect_intent, expect_picked",
    [
        ("continue", "", "先做 500 台", "gps_tracker", "continue", "gps_tracker"),
        ("skip_rest", "剩下的你们看着办", "500 台，剩下的你们看着办", "gps_tracker", "skip_rest", "gps_tracker"),
        ("skip_rest", "你们推荐吧", "你们推荐吧", None, "skip_rest", None),
        ("end", "不需要了", "算了，不需要了", "gps_tracker", "end", "gps_tracker"),
        ("end", "不需要了", "先做 500 台", "gps_tracker", "continue", "gps_tracker"),
        ("skip_rest", "", "先做 500 台", "gps_tracker", "continue", "gps_tracker"),
        ("end", "no longer needed", "OK, No  longer needed, thanks", "gps_tracker", "end", "gps_tracker"),
    ],
)
def test_read_intent(intent, said, message, current, expect_intent, expect_picked):
    payload = {"archetype": "unclear", "evidence": "", "intent": intent, "intent_evidence": said}
    picked, got, client = _pick(payload, message, current)
    assert got == expect_intent and picked == expect_picked
    assert client.intent_text == (said if expect_intent != "continue" else "")


def test_prompt_explains_intent():
    assert "skip_rest" in pick.SYSTEM_PROMPT and "end" in pick.SYSTEM_PROMPT
    assert "answers the item just asked: continue" in pick.SYSTEM_PROMPT


def test_intent_constants_match_type():
    assert pick.INTENTS == (pick.CONTINUE, pick.SKIP_REST, pick.END)


@pytest.mark.parametrize(
    "message, mentions, shown",
    [
        ("我要做个定位手表", [], ["Models named in this turn: none"]),
        ("要 NW-AQ10 那种", [("NW-AQ10", "Desktop Air Quality Monitor", "air_quality_monitor")],
         ["Models named in this turn:", "- NW-AQ10 (Desktop Air Quality Monitor): owned by air_quality_monitor"]),
        ("NW-CAM03_WIFI 能贴牌吗", [("NW-CAM03_WIFI", "Trail Camera", None)],
         ["- NW-CAM03_WIFI (Trail Camera): owned by no archetype"]),
    ],
)
def test_prompt_mentions(message, mentions, shown):
    _, _, client = _pick({"archetype": "unclear", "evidence": ""}, message, "gps_tracker", mentions=mentions)
    system, user = client.calls[0]["messages"]
    assert '8. "Models named in this turn"' in system["content"]
    for line in shown:
        assert line in user["content"]


def test_model_named_evidence():
    picked, _, _ = _pick(
        {"archetype": "air_quality_monitor", "evidence": "NW-AQ10"}, "要 NW-AQ10 那种", "gps_tracker",
        mentions=[("NW-AQ10", "Desktop Air Quality Monitor", "air_quality_monitor")],
    )
    assert picked == "air_quality_monitor"


def test_prompt_says_sales_sends_it():
    assert '"The turn to analyse" is sent by our salesperson' in pick.SYSTEM_PROMPT


@pytest.mark.parametrize(
    "message, said, expect",
    [
        ("白牌，500 台", [], []),
        ("你们 PT30 支持 LTE-M 吗", ["你们 PT30 支持 LTE-M 吗"], ["你们 PT30 支持 LTE-M 吗"]),
        ("500 台，认证要多久", [" 认证要多久 "], ["认证要多久"]),
        ("500 units, how long  is certification?", ["How long is certification?"], ["How long is certification?"]),
        ("PT30 能连网吗", ["PT30 是否支持 LTE-M"], []),
        ("Customer: 认证要多久\nSales: 模具费怎么来的", ["认证要多久", "模具费怎么来的"], ["认证要多久", "模具费怎么来的"]),
        ("Customer: 认证要多久\nSales: 模具费怎么来的", ["认证要多久", "模具费是多少"], ["认证要多久"]),
        ("Customer: 认证要多久", ["Customer: 认证要多久"], ["Customer: 认证要多久"]),
    ],
)
def test_questions(message, said, expect):
    _, _, client = _pick({"archetype": "unclear", "evidence": "", "questions": said}, message, "gps_tracker")
    assert client.questions == expect


def test_quote_request_type_dropped():
    message = "Customer: Please give unit-price tiers at 100 / 500 / 2,000 pcs. What is the MOQ?"
    said = [
        {"text": "Please give unit-price tiers at 100 / 500 / 2,000 pcs", "type": "quote_request"},
        {"text": "What is the MOQ?", "type": "question"},
    ]
    _, _, client = _pick({"archetype": "unclear", "evidence": "", "questions": said}, message, "gps_tracker")
    assert client.questions == ["What is the MOQ?"]
    _, _, client = _pick({"archetype": "unclear", "evidence": "", "questions": said[:1]}, message, "gps_tracker")
    assert client.questions == []


@pytest.mark.parametrize(
    "said, expect",
    [
        ([{"text": "请按 300/3000 台报价，含包装；另请提供打样周期和保修政策。", "type": "quote_request",
           "info_request": "另请提供打样周期和保修政策。"}], ["另请提供打样周期和保修政策"]),
        ([{"text": "请按 300/3000 台报价，含包装", "type": "quote_request", "info_request": ""}], []),
        ([{"text": "请按 300/3000 台报价，含包装", "type": "quote_request", "info_request": ""},
          {"text": "另请提供打样周期和保修政策", "type": "quote_request", "info_request": "另请提供打样周期和保修政策"}],
         ["另请提供打样周期和保修政策"]),
        ([{"text": "另请提供打样周期和保修政策", "type": "question", "info_request": ""},
          {"text": "请按 300/3000 台报价，含包装；另请提供打样周期和保修政策。", "type": "quote_request",
           "info_request": "另请提供打样周期和保修政策"}], ["另请提供打样周期和保修政策"]),
        ([{"text": "请按 300/3000 台报价，含包装；另请提供打样周期和保修政策。", "type": "quote_request",
           "info_request": "客户想知道打样要多久"}], []),
        ([{"text": "另请提供打样周期和保修政策", "type": "question", "info_request": "请按 300/3000 台报价"}], ["另请提供打样周期和保修政策"]),
    ],
)
def test_info_request_inside_quote_request(said, expect):
    message = "Customer: 请按 300/3000 台报价，含包装；另请提供打样周期和保修政策。"
    _, _, client = _pick({"archetype": "unclear", "evidence": "", "questions": said}, message, "gps_tracker")
    assert client.questions == expect


def test_numbered_list_marked_quote_request():
    message = (
        "Customer: Full turnkey quote: tooling, PCBA, 100% test and pack-out.\nPlease return:\n"
        "1. Unit prices at 100 / 500 / 2,000 / 10,000 pcs and 50,000 indicative.\n"
        "2. Itemized NRE and tooling. Quote charging puck separately.\n"
        "3. EVT sample cost and fastest date; EVT -> DVT -> PVT -> MP schedule.\n"
        "4. Explicit inclusions/exclusions per phase.\n"
        "5. MOQ, payment terms and top three DFM risks."
    )
    said = [
        {"text": "Please return:\n1. Unit prices at 100 / 500 / 2,000 / 10,000 pcs and 50,000 indicative.", "type": "quote_request"},
        {"text": "2. Itemized NRE and tooling. Quote charging puck separately", "type": "quote_request"},
        {"text": "3. EVT sample cost and fastest date; EVT -> DVT -> PVT -> MP schedule.", "type": "quote_request"},
        {"text": "4. Explicit inclusions/exclusions per phase.", "type": "quote_request"},
        {"text": "5. MOQ, payment terms and top three DFM risks.", "type": "quote_request"},
    ]
    payload = {"archetype": "unclear", "evidence": "", "questions": said, "quote_request": message.split("\n", 1)[1]}
    _, _, client = _pick(payload, message, "gps_tracker")
    assert client.questions == [
        "Itemized NRE and tooling. Quote charging puck separately",
        "EVT sample cost and fastest date; EVT -> DVT -> PVT -> MP schedule",
        "Explicit inclusions/exclusions per phase",
        "MOQ, payment terms and top three DFM risks",
    ]


@pytest.mark.parametrize(
    "message, said, quote_request, expect",
    [
        ("Customer: 你好，想问问价格", "想问问价格", "想问问价格", []),
        ("Customer: 帮我报个价。另外付款条款和保修政策", "付款条款和保修政策", "帮我报个价", ["付款条款和保修政策"]),
        ("Customer: 帮我报个价，100% test and pack-out included or not", "100% test and pack-out included or not", "帮我报个价",
         ["100% test and pack-out included or not"]),
        ("Customer: 请按 300/3000 台报价，含包装", "请按 300/3000 台报价，含包装", "", []),
        ("Customer: 帮我报个价。另外付款条款和保修政策", "客户想知道付款和保修", "帮我报个价", []),
    ],
)
def test_quote_request_without_info_request(message, said, quote_request, expect):
    payload = {"archetype": "unclear", "evidence": "", "questions": [{"text": said, "type": "quote_request"}], "quote_request": quote_request}
    _, _, client = _pick(payload, message, "gps_tracker")
    assert client.questions == expect


@pytest.mark.parametrize(
    "text, expect",
    [
        ("1. Unit prices at 100 / 500 / 2,000 pcs", True),
        ("请按 300/3000 台报价，含包装", True),
        ("5. MOQ, payment terms and top three DFM risks", False),
        ("（4）各阶段包含和不包含什么", False),
        ("100% test and pack-out", False),
        ("12) 2,000 units", True),
    ],
)
def test_names_quantities(text, expect):
    assert pick._names_quantities(text) is expect


def test_product_in_quote_request_can_switch():
    message = "Customer: 请报空气检测仪 100/500/2000 台的价"
    said = [{"text": "请报空气检测仪 100/500/2000 台的价", "type": "quote_request"}]
    picked, _, _ = _pick({"archetype": "air_quality_monitor", "evidence": "空气检测仪", "questions": said}, message, "gps_tracker")
    assert picked == "air_quality_monitor"


@pytest.mark.parametrize(
    "payload, message, current, expect",
    [
        ({"archetype": "gps_tracker", "evidence": "PT30", "questions": ["PT30 支持 LTE-M 吗"]},
         "PT30 支持 LTE-M 吗", "air_quality_monitor", "air_quality_monitor"),
        ({"archetype": "air_quality_monitor", "evidence": "空气检测仪", "questions": ["你们也做空气检测仪吗"]},
         "你们也做空气检测仪吗", "gps_tracker", "gps_tracker"),
        ({"archetype": "gps_tracker", "evidence": "定位器", "questions": ["你们也做定位器吗"]},
         "你们也做定位器吗", "generic_hardware", "generic_hardware"),
        ({"archetype": "air_quality_monitor", "evidence": "空气检测仪", "questions": ["空气检测仪交期多久"]},
         "其实我要空气检测仪，空气检测仪交期多久", "gps_tracker", "air_quality_monitor"),
        ({"archetype": "air_quality_monitor", "evidence": "空气检测仪", "questions": ["交期多久"]},
         "其实我要的是空气检测仪，交期多久", "gps_tracker", "air_quality_monitor"),
        ({"archetype": "air_quality_monitor", "evidence": "空气检测仪", "questions": ["认证要多久", "你们也做空气检测仪吗"]},
         "Customer: 认证要多久\nSales: 你们也做空气检测仪吗", "gps_tracker", "gps_tracker"),
        ({"archetype": "gps_tracker", "evidence": "定位器", "questions": ["你们能做定位器吗"]},
         "你们能做定位器吗", None, "gps_tracker"),
        ({"archetype": "none", "evidence": "智能手表", "questions": ["你们能做智能手表吗"]},
         "你们能做智能手表吗", None, "generic_hardware"),
    ],
)
def test_product_in_question_not_switched(payload, message, current, expect):
    picked, _, client = _pick(payload, message, current)
    assert picked == expect
    assert client.questions == payload["questions"]


@pytest.mark.parametrize(
    "message, said, quote_request, expect",
    [
        ("Could you quote this? Also, do you have a watch model?", ["Could you quote this? Also, do you have a watch model?"],
         "Could you quote this?", ["Also, do you have a watch model?"]),
        ("Two mics. Could you quote this?", ["Could you quote this?"], "Could you quote this?", []),
        ("帮我报个价，认证要多久", ["认证要多久"], "帮我报个价", ["认证要多久"]),
        ("认证要多久", ["认证要多久"], "", ["认证要多久"]),
    ],
)
def test_quote_request_removed(message, said, quote_request, expect):
    _, _, client = _pick({"archetype": "unclear", "evidence": "", "questions": said, "quote_request": quote_request}, message, "gps_tracker")
    assert client.questions == expect


@pytest.mark.parametrize(
    "message, said, questions, expect, expect_questions",
    [
        ("500 台", [], [], [], []),
        ("500 台，单价给他打个九折", [" 单价给他打个九折 "], [], ["单价给他打个九折"], []),
        ("Customer: 模具费要 8000\nSales: 单价打个九折", ["模具费要 8000", "单价打个九折"], [], ["模具费要 8000", "单价打个九折"], []),
        ("模具费按 8000 报", ["模具费改为 8000 美元"], [], [], []),
        ("模具费按 8000 报，认证要多久", ["模具费按 8000 报"], ["模具费按 8000 报", "认证要多久"], ["模具费按 8000 报"], ["认证要多久"]),
        ("Sales: 模具费按 8000 报", ["Sales: 模具费按 8000 报"], [], ["Sales: 模具费按 8000 报"], []),
    ],
)
def test_price_changes(message, said, questions, expect, expect_questions):
    _, _, client = _pick({"archetype": "unclear", "evidence": "", "questions": questions, "price_changes": said}, message, "gps_tracker")
    assert client.price_changes == expect and client.questions == expect_questions


def test_prompt_explains_price_changes():
    _, _, client = _pick({"archetype": "unclear", "evidence": ""}, "模具费按 8000 报", "gps_tracker")
    system = client.calls[0]["messages"][0]["content"]
    assert "price_changes: spans that directly set a price or a discount" in system
    assert "Asking whether it can be cheaper" in system and "A budget or target unit price is a requirement" in system
    assert "price_changes and engineer_requests" in system


def test_prompt_explains_engineer_requests():
    _, _, client = _pick({"archetype": "unclear", "evidence": ""}, "能不能赶上三月中旬我们答不了，转工程师", "gps_tracker")
    system = client.calls[0]["messages"][0]["content"]
    assert 'engineer_requests: look only at "Sales: "' in system
    assert "A customer asking us to check with our engineers is a customer question" in system


@pytest.mark.parametrize(
    "questions, said, expect_questions, expect_requests",
    [
        ([], ["能不能赶上三月中旬我们答不了，转工程师"], [], ["能不能赶上三月中旬我们答不了，转工程师"]),
        (["能不能赶上三月中旬"], ["能不能赶上三月中旬我们答不了，转工程师"], [], ["能不能赶上三月中旬我们答不了，转工程师"]),
        (["认证要多久"], ["能不能赶上三月中旬我们答不了，转工程师"], ["认证要多久"], ["能不能赶上三月中旬我们答不了，转工程师"]),
        ([], ["交期是否满足三月中旬需工程师确认"], [], []),
    ],
)
def test_engineer_requests(questions, said, expect_questions, expect_requests):
    message = "认证要多久，能不能赶上三月中旬我们答不了，转工程师"
    _, _, client = _pick({"archetype": "unclear", "evidence": "", "questions": questions, "engineer_requests": said},
                         message, "gps_tracker")
    assert client.questions == expect_questions
    assert client.engineer_requests == expect_requests


def test_engineer_request_same_as_price_change():
    message = "单价按九折报，转工程师"
    _, _, client = _pick({"archetype": "unclear", "evidence": "", "price_changes": [message], "engineer_requests": [message]},
                         message, "gps_tracker")
    assert client.price_changes == [message] and client.engineer_requests == []


def test_prompt_explains_question_not_switch():
    _, _, client = _pick({"archetype": "unclear", "evidence": ""}, "先做 500 台", "gps_tracker")
    system = client.calls[0]["messages"][0]["content"]
    assert "When an archetype is already set and the customer only asks about our other products or models" in system
    assert "the model only appears in a question to us, rule 3 applies: unclear" in system
    assert "asking to change something" in system
    assert "because the program issues the quote anyway" in system
    assert "questions the salesperson asks you" in system and "the salesperson asking for" in system and "copy the whole sentence including the lead-in" in system

