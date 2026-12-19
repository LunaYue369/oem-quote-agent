import datetime
import re

import pytest

from pricing.quote import OptionSpec, assemble_quote
from quote_graph import fixed_text, knowledge, llm, phrase
from quote_graph.quote_view import quote_view
from tests.fake_llm import FakeClient, Reply

CONFIG = llm.load_config("phrase")
TRACKER = knowledge.archetypes()["gps_tracker"]
KEYS = ["base_route", "stage", "quantity"]
PRODUCTS = ["air_quality_monitor", "gps_tracker"]


def _payload(keys, intro="还缺这几项才能报价：", closing="", question=lambda k: f"客户的 {k} 怎么定？", example="客户要直接贴牌，先打样，500 台左右"):
    return {
        "intro": intro,
        "items": [{"key": k, "question": question(k)} for k in keys],
        "closing": closing,
        "example": example,
    }


def _en_payload(keys, example="White label, samples first, around 500 units"):
    return _payload(keys, intro="Before we quote:", question=lambda k: f"How about {k}?", example=example)


def _ask(*replies, keys=KEYS, messages=None):
    client = FakeClient(*replies)
    text, _ = phrase.ask_fields(client, messages or ["Sales: 我要做个定位手表"], TRACKER, keys, [], None, "zh", CONFIG)
    return text, client


def test_schema_limits_keys():
    schema = phrase.build_schema(KEYS)
    item = schema["schema"]["properties"]["items"]["items"]
    assert schema["strict"] is True and schema["schema"]["required"] == ["intro", "items", "closing", "example"]
    assert item["properties"]["key"]["enum"] == KEYS and item["additionalProperties"] is False


def test_example_returned():
    client = FakeClient(_payload(KEYS, example=" 客户要直接贴牌，先打样，500 台左右 "))
    _, example = phrase.ask_fields(client, ["Sales: 我要做个定位手表"], TRACKER, KEYS, [], None, "zh", CONFIG)
    assert example == "例：客户要直接贴牌，先打样，500 台左右"
    client = FakeClient(_payload(PRODUCTS, example="想做一款给宠物用的定位设备，能看实时位置"))
    _, example = phrase.ask_product(client, ["Sales: 你好，想问问价格"], knowledge.archetypes(), None, CONFIG)
    assert example == "例：想做一款给宠物用的定位设备，能看实时位置"
    assert "9. example is one sample of how the salesperson might answer this round" in phrase.SYSTEM_PROMPT


@pytest.mark.parametrize(
    "language, raw, example",
    [
        ("zh", "直接贴牌，500 台", "例：直接贴牌，500 台"),
        ("zh", "例：直接贴牌，500 台", "例：直接贴牌，500 台"),
        ("zh", "比如直接贴牌，500 台", "例：直接贴牌，500 台"),
        ("en", "White label, 500 units", "e.g. White label, 500 units"),
        ("en", "e.g. White label, 500 units", "e.g. White label, 500 units"),
        ("es", "Example: White label, 500 units", "e.g. White label, 500 units"),
    ],
)
def test_example_prefix(language, raw, example):
    if language == "zh":
        messages, payload = ["Sales: 我要做个定位手表"], _payload(KEYS, example=raw)
    else:
        messages, payload = ["Sales: I need a tracking watch"], _en_payload(KEYS, example=raw)
    client = FakeClient(payload)
    assert phrase.ask_fields(client, messages, TRACKER, KEYS, [], None, language, CONFIG)[1] == example


@pytest.mark.parametrize(
    "language, example, problem",
    [
        ("zh", "  ", "example is empty"),
        ("zh", "贴牌，500 台，单价 $30 以内", "the example reply contains a price or currency"),
        ("zh", "White label, 500 units", "the required language is zh, but the text has no Chinese characters"),
        ("en", "直接贴牌，500 台", "the required language is en; the text must not contain Chinese"),
    ],
)
def test_bad_example_dropped(language, example, problem, capsys):
    if language == "zh":
        messages, payload, start = ["Sales: 我要做个定位手表"], _payload(KEYS, example=example), "还缺这几项才能报价：\n1. 客户的 base_route"
    else:
        messages, payload, start = ["Sales: I need a tracking watch"], _en_payload(KEYS, example=example), "Before we quote:"
    client = FakeClient(payload)
    text, got = phrase.ask_fields(client, messages, TRACKER, KEYS, [], None, language, CONFIG)
    assert text.startswith(start) and got is None
    assert len(client.calls) == 1
    out = capsys.readouterr().out
    assert "[phrase] example reply dropped: " in out and problem in out


def test_example_none_when_fallback():
    bad = Reply(error=RuntimeError("网络断了"))
    assert phrase.ask_fields(FakeClient(bad), ["Sales: hi"], TRACKER, KEYS, [], None, "zh", CONFIG)[1] is None
    assert phrase.ask_product(FakeClient(bad), ["Sales: hi"], knowledge.archetypes(), "zh", CONFIG)[1] is None


def test_field_prompt():
    lines = ["Sales: 我要做个定位手表", "AI: ...", "Sales: 500 台左右"]
    _, client = _ask(_payload(KEYS), messages=lines)
    system, user = client.calls[0]["messages"]
    assert system["content"] == phrase.SYSTEM_PROMPT
    text = user["content"]
    assert text.startswith("Case: ask requirements") and TRACKER["name"] in text
    assert "- base_route: Starting point (single choice)" in text and "White label (stock model with the customer's logo, colour and packaging only)" in text
    assert "white_label" not in text and "mass_production" not in text
    assert "\n".join(lines) in text
    assert text.endswith("Written for the salesperson, in this language: 中文 (language code zh)")
    assert "firmware_owner" not in text


def test_asked_again_marked():
    client = FakeClient(_payload(KEYS))
    phrase.ask_fields(client, ["Sales: 我要做个定位手表", "AI: ...", "Sales: 客户要印自己的 logo"], TRACKER, KEYS, ["base_route"], None, "zh", CONFIG)
    text = client.calls[0]["messages"][1]["content"]
    assert text.count("Asked last round, still not answered clearly") == 1
    block = text[text.index("- base_route"):text.index("- stage")]
    assert "Asked last round, still not answered clearly" in block
    _, client = _ask(_payload(KEYS))
    assert "Asked last round" not in client.calls[0]["messages"][1]["content"]


def test_first_reply_marked():
    _, client = _ask(_payload(KEYS), messages=["Sales: 我要做个定位手表"])
    assert "This is the first reply in this project.\n\nConversation:\nSales: 我要做个定位手表" in client.calls[0]["messages"][1]["content"]
    _, client = _ask(_payload(KEYS), messages=["Sales: 我要做个定位手表", "AI: ...", "Sales: 500 台左右"])
    assert "This is the first reply in this project" not in client.calls[0]["messages"][1]["content"]
    client = FakeClient(_payload(PRODUCTS))
    phrase.ask_product(client, ["Sales: 你好，想问问价格"], knowledge.archetypes(), "zh", CONFIG)
    assert "This is the first reply in this project.\n\nConversation:" in client.calls[0]["messages"][1]["content"]
    client = FakeClient(_payload(PRODUCTS))
    phrase.ask_product(client, ["Sales: 你好", "AI: ...", "Sales: 想问问价格"], knowledge.archetypes(), "zh", CONFIG)
    assert "This is the first reply in this project" not in client.calls[0]["messages"][1]["content"]


def test_product_prompt():
    client = FakeClient(_payload(PRODUCTS))
    phrase.ask_product(client, ["Sales: 你好，想问问价格"], knowledge.archetypes(), "zh", CONFIG)
    text = client.calls[0]["messages"][1]["content"]
    assert text.startswith("Case: ask product")
    for key in PRODUCTS:
        assert f"- {key}: " in text and knowledge.archetypes()[key]["description"] in text
    assert "generic_hardware" not in text
    assert client.calls[0]["response_format"]["json_schema"]["schema"]["properties"]["items"]["items"]["properties"]["key"]["enum"] == PRODUCTS


def test_assembles_with_numbers():
    text, client = _ask(_payload(KEYS, closing="给个大概也可以。"))
    assert text == "还缺这几项才能报价：\n1. 客户的 base_route 怎么定？\n2. 客户的 stage 怎么定？（没回答先按「量产」算）\n3. 客户的 quantity 怎么定？（没回答先按「500 ~ 5,000 台」算）\n给个大概也可以。"
    assert len(client.calls) == 1 and client.calls[0]["model"] == CONFIG.model


def test_unanswered_notes():
    keys = ["base_route", "quantity", "target_markets", "certification_owner", "water_resistance", "timeline", "industrial_design_owner"]
    assert phrase._unanswered_notes(TRACKER, keys, "zh") == {
        "quantity": "（没回答先按「500 ~ 5,000 台」算）",
        "target_markets": "（没回答认证费先按「美国」估一个参考价，不计入总价）",
        "certification_owner": "（没回答先按「Acme 办」算）",
        "water_resistance": "（没回答先按「IP67」算）",
        "industrial_design_owner": "（没回答先按「Acme 做」算）",
    }
    assert phrase._unanswered_notes(TRACKER, ["target_markets"], "en") == {
        "target_markets": " (if not answered, certification is estimated for United States as a reference only, not included in the total)"
    }
    monitor = knowledge.archetypes()["air_quality_monitor"]
    assert list(phrase._unanswered_notes(monitor, ["system_composition", "base_route", "readings_mode"], "zh")) == ["readings_mode"]
    text, client = _ask(_payload(["target_markets", "timeline"]), keys=["target_markets", "timeline"])
    assert text == "还缺这几项才能报价：\n1. 客户的 target_markets 怎么定？（没回答认证费先按「美国」估一个参考价，不计入总价）\n2. 客户的 timeline 怎么定？"
    assert "没回答先按" not in client.calls[0]["messages"][0]["content"] + client.calls[0]["messages"][1]["content"]


def test_empty_intro_and_closing_dropped():
    text, _ = _ask(_payload(KEYS, intro="", closing="  "))
    assert text == "1. 客户的 base_route 怎么定？\n2. 客户的 stage 怎么定？（没回答先按「量产」算）\n3. 客户的 quantity 怎么定？（没回答先按「500 ~ 5,000 台」算）"


@pytest.mark.parametrize(
    "bad, problem",
    [
        (_payload(["base_route", "quantity"]), "item keys must be exactly"),
        (_payload(["stage", "base_route", "quantity"]), "item keys must be exactly"),
        (_payload(["base_route", "stage", "stage", "quantity"]), "item keys must be exactly"),
        (_payload(KEYS, question=lambda k: " " if k == "stage" else "问"), "question of stage is empty"),
        (_payload(KEYS, closing="贴牌起步费大约 $300。"), "a price or currency"),
        (_payload(KEYS, intro="公版大约 70 美元一台，"), "a price or currency"),
    ],
)
def test_bad_then_fixed(bad, problem):
    text, client = _ask(bad, _payload(KEYS))
    assert len(client.calls) == 2
    retry = client.calls[1]["messages"]
    assert retry[-2]["role"] == "assistant" and retry[-1]["role"] == "user" and problem in retry[-1]["content"]
    assert text.startswith("还缺这几项才能报价：\n1. 客户的 base_route")


def test_bad_twice_falls_back(capsys):
    bad = _payload(["base_route"])
    text, client = _ask(bad, bad)
    assert len(client.calls) == 2
    assert text == "还缺这几项才能报价，你知道的直接告诉我，不知道的需要问客户：\n1. 开发方式：现成产品原样采购；公版贴牌；公版小改；基于公版重新设计；全新开发\n2. 项目阶段：打样；工程样机；量产（没回答先按「量产」算）\n3. 数量（没回答先按「500 ~ 5,000 台」算）"
    assert "[phrase] falling back to fixed wording" in capsys.readouterr().out


def test_call_failed_falls_back(capsys):
    text, client = _ask(Reply(error=RuntimeError("网络断了")))
    assert len(client.calls) == 1
    assert text == "还缺这几项才能报价，你知道的直接告诉我，不知道的需要问客户：\n1. 开发方式：现成产品原样采购；公版贴牌；公版小改；基于公版重新设计；全新开发\n2. 项目阶段：打样；工程样机；量产（没回答先按「量产」算）\n3. 数量（没回答先按「500 ~ 5,000 台」算）"
    assert "request failed" in capsys.readouterr().out


def test_product_falls_back():
    client = FakeClient(Reply(finish_reason="length", content="{"))
    text, example = phrase.ask_product(client, ["Sales: 你好"], knowledge.archetypes(), "zh", CONFIG)
    assert text == "客户想做的是什么产品？我们现有 空气质量检测仪、GPS 定位器；都不像的话按通用硬件记。"
    assert example is None
    assert knowledge.archetypes()["generic_hardware"]["name"] not in text


def test_goodbye():
    client = FakeClient({"text": " 好的，这个询价先停在这里。 "})
    lines = ["Sales: 我要做个定位器", "AI: ...", "Sales: 算了，不需要了"]
    assert phrase.say_goodbye(client, lines, "zh", CONFIG) == "好的，这个询价先停在这里。"
    system, user = client.calls[0]["messages"]
    assert system["content"] == phrase.GOODBYE_PROMPT and system["content"].startswith(phrase.SALES_ROLE)
    assert "\n".join(lines) in user["content"] and user["content"].endswith("Written for the salesperson, in this language: 中文 (language code zh)")
    client = FakeClient({"text": "Sure, noted."}, {"text": "好的，已记下。"})
    assert phrase.say_goodbye(client, lines, "zh", CONFIG) == "好的，已记下。"
    assert "the required language is zh, but the text has no Chinese characters" in client.calls[1]["messages"][-1]["content"]


@pytest.mark.parametrize("bad", ["  ", "好的。下次有 $50 的优惠。"])
def test_goodbye_bad_then_fallback(bad, capsys):
    client = FakeClient({"text": bad}, {"text": bad})
    assert phrase.say_goodbye(client, ["Sales: 算了"], "zh", CONFIG) == fixed_text.text("goodbye", "zh")
    assert len(client.calls) == 2
    assert "[phrase] falling back to fixed wording" in capsys.readouterr().out


PRESENT_CONFIG = llm.load_config("present")
VIEW = {
    "archetype": {"key": "air_quality_monitor", "name": "空气质量检测仪"},
    "can_quote": True,
    "options": [
        {"key": "A", "model": "NW-AQ10", "model_name": "Desktop Air Quality Monitor", "why": "按单机空气检测仪里的 NW-AQ10 拟的参考方案",
         "manual_reason": None, "reference_only": False, "scenarios": [],
         "assumed": [{"key": "system_composition", "label": "系统组成", "value_label": "单机空气检测仪"}]},
        {"key": "B", "model": "NW-SN03", "model_name": "AI Open Wearable Stereo", "why": "主机加传感节点",
         "manual_reason": "主机加传感节点没有主机的公版，整套要工程师评估后人工报价", "reference_only": True, "scenarios": [], "assumed": []},
    ],
    "gaps": [
        {"key": "timeline", "label": "这一阶段要几周交", "why": "交期决定要不要加急", "criticality": "important",
         "state": "not_asked"},
        {"key": "quantity", "label": "数量", "why": "单价随数量分档", "criticality": "blocking", "state": "unknown"},
        {"key": "target_markets", "label": "卖到哪些市场", "why": "每个市场一套认证", "criticality": "important",
         "state": "not_asked"},
        {"key": "packaging", "label": "包装要求", "why": None, "criticality": "optional", "state": "not_asked"},
    ],
}
PRESENT_MESSAGES = ["Sales: Customer needs an air quality monitor, around 500 units", "AI: 报价：A 方案 NW-AQ10，500 台 $49,500.00 到 $49,500.00",
                    "Sales: ok"]


def _present_payload(intro="按客户的需求拟了 2 个方案，价钱和明细在下面的报价卡片里。", closing="还缺数量和交期，问到客户以后报价会更准。",
                     note_a="单机空气检测仪；系统组成是替客户假设的单机，要跟客户确认。", keys=("A", "B")):
    notes = {"A": note_a, "B": "主机加传感节点，要找工程师人工报价。"}
    return {"intro": intro, "options": [{"key": k, "note": notes[k]} for k in keys], "closing": closing}


def _present(*replies, messages=PRESENT_MESSAGES, notice=None, delegated=False):
    client = FakeClient(*replies)
    return phrase.present_quote(client, messages, VIEW, notice, delegated, "zh", PRESENT_CONFIG), client


def test_present_writes_summary():
    text, client = _present(_present_payload())
    assert text == ("按客户的需求拟了 2 个方案，价钱和明细在下面的报价卡片里。\n"
                    "A. NW-AQ10: 单机空气检测仪；系统组成是替客户假设的单机，要跟客户确认。\n"
                    "B. 参考 NW-SN03（只是最接近的现有产品，不是方案本身）: 主机加传感节点，要找工程师人工报价。\n"
                    "还缺数量和交期，问到客户以后报价会更准。")
    system, user = client.calls[0]["messages"]
    assert system["content"] == phrase.PRESENT_PROMPT and system["content"].startswith(phrase.SALES_ROLE)
    user = user["content"]
    assert "- A: NW-AQ10 (Desktop Air Quality Monitor)\n  Why: 按单机空气检测仪里的 NW-AQ10 拟的参考方案\n  Assumed for the customer: 系统组成=单机空气检测仪" in user
    assert "  Reason for manual quote: none" in user in user
    assert ("- B: not based on an existing base model; the closest existing product is NW-SN03 (AI Open Wearable Stereo), for reference only, not the option itself\n"
            "  Why: 主机加传感节点\n  Assumed for the customer: none\n  Reason for manual quote: ") in user
    assert user.startswith("This quote has 2 option(s), in this order:")
    assert "Most important missing information:\n- 数量 (why we ask: 单价随数量分档)\n- 这一阶段要几周交 (why we ask: 交期决定要不要加急)" in user
    assert "卖到哪些市场" not in user and "包装要求" not in user
    assert user.endswith("Written for the salesperson, in this language: 中文 (language code zh)")
    item = client.calls[0]["response_format"]["json_schema"]["schema"]["properties"]["options"]["items"]
    assert item["properties"]["key"]["enum"] == ["A", "B"] and item["required"] == ["key", "note"]


def test_present_allows_numbers_in_option_names():
    text, client = _present(_present_payload(note_a="单机空气检测仪；客户点名要做 UN38.3，要跟客户确认。"))
    assert text is not None and "UN38.3" in text and len(client.calls) == 1


@pytest.mark.parametrize(
    "bad, problem",
    [
        (_present_payload(keys=("A",)), "option keys must be exactly ['A', 'B']"),
        (_present_payload(note_a=" "), "note of A is empty"),
        (_present_payload(intro=""), "intro is empty"),
        (_present_payload(note_a="大约 $99 一台。"), "a price or currency appears"),
        (_present_payload(note_a="30 天能交。"), "customer's words: ['30']"),
        (_present_payload(note_a="一共 49 千左右。"), "customer's words: ['49']"),
        ({**_present_payload(intro="Here are two options.", closing=""),
          "options": [{"key": "A", "note": "Option A"}, {"key": "B", "note": "Option B"}]},
         "the required language is zh, but the text has no Chinese characters"),
    ],
)
def test_present_retry_then_ok(bad, problem):
    text, client = _present(bad, _present_payload())
    assert text is not None and len(client.calls) == 2
    assert problem in client.calls[1]["messages"][-1]["content"]


def test_present_allows_customer_numbers():
    text, _ = _present(_present_payload(note_a="NW-AQ10 单机就能用，对得上客户说的 500 台。"))
    assert text is not None


def test_present_gives_up():
    assert _present(_present_payload(intro=""), _present_payload(intro=""))[0] is None
    assert _present(Reply(error=RuntimeError("网络断了")))[0] is None


NOTICE = "客户提到的 NW-CAM03_WIFI 是价目表上的现成产品：原样购买或贴牌按价目表报，要改动的需要你找工程师评估。"


def test_ask_fields_notice_shown_not_rewritten():
    client = FakeClient(_payload(KEYS))
    text, _ = phrase.ask_fields(client, ["Sales: Can I buy NW-CAM03_WIFI?"], TRACKER, KEYS, [], NOTICE, "zh", CONFIG)
    assert text.startswith("还缺这几项才能报价：")
    schema = client.calls[0]["response_format"]["json_schema"]["schema"]
    assert schema["required"] == ["intro", "items", "closing", "example"]
    assert f"Notice already sent to the salesperson earlier in this turn: {NOTICE}\n\nThis is the first reply in this project.\n\nConversation:" in client.calls[0]["messages"][1]["content"]
    assert '7. When the user message has "Notice already sent to the salesperson earlier in this turn"' in phrase.SYSTEM_PROMPT


def test_present_notice_shown_not_rewritten():
    notice = NOTICE.replace("NW-CAM03_WIFI", "NW-PLG02")
    text, client = _present(_present_payload(note_a="跟 NW-PLG02 不是一类。"), notice=notice)
    assert text is not None and len(client.calls) == 1
    assert "notice" not in client.calls[0]["response_format"]["json_schema"]["schema"]["properties"]
    assert f"Notice already sent to the salesperson earlier in this turn: {notice}\n\nConversation:" in client.calls[0]["messages"][1]["content"]


def test_present_delegated():
    _, client = _present(_present_payload(), delegated=True)
    user = client.calls[0]["messages"][1]["content"]
    assert "The customer has said the unstated items are left to us" in user and "Most important missing information" not in user
    assert "Do not ask about any item" in phrase.PRESENT_PROMPT


ANSWER_CONFIG = llm.load_config("answer")
RULES = knowledge.rules_file()


def _answer_view():
    a = lambda v: {"status": "answered", "value": v}  # noqa: E731
    answers = {"stage": a("mass_production"), "quantity": a(500), "target_markets": a(["us"]), "certification_owner": a("acme")}
    specs = [OptionSpec("A", "NW-PT30", {"base_route": "white_label"}, "PT30 走 LTE-M、IP67 防水，公版直接贴牌")]
    quote = assemble_quote(TRACKER, answers, specs, knowledge.catalog(), RULES, "zh")
    return quote_view(quote, TRACKER, answers, knowledge.catalog(), RULES, "zh")


ANSWER_VIEW = _answer_view()
ANSWER_MESSAGES = ["Sales: 定位器，量产 500 台，卖美国", "AI: 报价：A 方案 NW-PT30，500 台 $32,160.00 到 $63,200.00",
                   "Sales: 认证费为什么要这么多"]


def _joined(answered):
    return phrase.answers_text(answered, "zh"), any(q["handoff"] for q in answered)


def _answer(*replies, question="认证费为什么要这么多", changing=False, messages=ANSWER_MESSAGES):
    client = FakeClient(*replies)
    result = phrase.clarify_quote_feedback_questions(
        client, messages, [{"text": question, "asked_by": "customer"}], ANSWER_VIEW, TRACKER, RULES, knowledge.catalog(),
        changing, "zh", ANSWER_CONFIG,
    )
    return _joined(result), client


def _answer_payload(text="认证费按每个目标市场收一笔，美国 $4,200，以正式报价为准。", needs_engineer=False, commitment=False):
    return {"q1": {"commitment": commitment, "text": text, "needs_engineer": needs_engineer}}


def test_clarify_material():
    (text, handoff), client = _answer(_answer_payload())
    assert (text, handoff) == ("认证费按每个目标市场收一笔，美国 $4,200，以正式报价为准。", False)
    system, user = client.calls[0]["messages"]
    assert system["content"] == phrase.ANSWER_PROMPT and system["content"].startswith(phrase.SALES_ROLE)
    assert phrase.ANSWER_RULES in system["content"]
    user = user["content"]
    assert "- A: NW-PT30 (Pet GPS Tracker)\n  Spec text: Connectivity:" in user
    assert "  Assumed in this option: Starting point=White label (stock model" in user
    assert "    Certification: 已算, one-time USD 4200.00 to 4200.00 (includes estimates)" in user
    assert "USD 0.80 added per unit (already inside the unit price above, not charged again) (includes estimates)" in user
    assert "plus USD 0.80 per unit (added into the unit price)" in user
    assert "- Certification: a one-time fee per target market, United States USD 4200, European Union USD 6500" in user
    assert ("; when the customer names certification items, markets are ignored and each item is charged by its market: FCC counts as United States, CE / RED counts as European Union, RoHS / REACH counts as European Union; "
            "BQB (Bluetooth), UN38.3 (battery transport), Other certifications (only when the customer names one not listed above, for example PTCRB or TELEC) have no separate price, are left out and marked to be confirmed"
            "; not charged when the customer handles certification or adds none") in user
    assert "- Expedite fee: unit price +12% when the requested weeks are fewer than the normal weeks; normal weeks: " in user
    assert "Internal pricing parameters (internal, do not pass to the customer):\n- Unit cost: without a real cost, estimated at 65% of the list unit price (estimate)" in user
    assert "- Margin floor: 22%; the quote is flagged when below it (estimate)" in user and "- Exchange rate: 1 USD = 7.20 CNY" in user
    sections = [*RULES["rules"], RULES["unit_cost"], RULES["margin_floor"], RULES["estimate_classes"], RULES["fx"]]
    for r in sections:
        for b in r["basis"]:
            assert f"  Source ({phrase.SOURCE_NAMES[b['source']]}): {b.get('quote') or b['reason']}" in user
    assert "  Source (reference case, a first offer that never closed): Tooling $17,000" in user
    assert "Requirements the customer has not confirmed:\n- Starting point (why we ask: " in user
    assert user.endswith("Questions in this message:\nq1 | 认证费为什么要这么多\nWritten for the salesperson, in this language: 中文 (language code zh)")
    schema = client.calls[0]["response_format"]["json_schema"]
    assert schema["name"] == "clarify_quote_feedback_questions" and schema["schema"]["required"] == ["q1"]
    assert client.calls[0]["model"] == ANSWER_CONFIG.model


def _scenario_material(key, answers, model, with_prices=True):
    a = lambda v: {"status": "answered", "value": v}  # noqa: E731
    answers = {k: a(v) for k, v in answers.items()}
    archetype = knowledge.archetypes()[key]
    quote = assemble_quote(archetype, answers, [OptionSpec("A", model, {}, "")], knowledge.catalog(), RULES, "zh")
    view = quote_view(quote, archetype, answers, knowledge.catalog(), RULES, "zh")
    return [line for s in view["options"][0]["scenarios"] for line in phrase._scenario_lines(s, with_prices)]


WHITE_LABEL = {"base_route": "white_label", "target_markets": ["us"], "certification_owner": "none"}


def test_material_says_which_price_list_tier_the_price_came_from():
    exact = _scenario_material("gps_tracker", {**WHITE_LABEL, "quantity": 500}, "NW-PT30")
    assert exact[0].startswith("  500 units: unit price USD 31.30 to 31.30")
    assert exact[1] == "    List price inside the unit price: USD 30.50, taken from the '500 pcs' tier of the price list (price list dated 2026-06-30)"
    assert exact[2].startswith("    Certification: ")
    between = _scenario_material("gps_tracker", {**WHITE_LABEL, "quantity": 300}, "NW-PT30")
    assert between[1:3] == [
        "    List price inside the unit price: USD 35.50, taken from the '200 pcs' tier of the price list (price list dated 2026-06-30)",
        "    The price list has no 300-unit tier: 300 units falls between the '200 pcs' and '500 pcs' tiers, below the '500 pcs' tier, so the reached '200 pcs' tier applies",
    ]
    above = _scenario_material("gps_tracker", {**WHITE_LABEL, "quantity": 10000}, "CX216_MD")
    assert above[1:3] == [
        "    List price inside the unit price: USD 12.00, taken from the '5,000 pcs' tier of the price list (price list dated 2026-10-15)",
        "    10000 units exceeds the largest tier of the price list, so the '5,000 pcs' tier applies; there is no basis for a larger-volume price, which needs separate confirmation",
    ]
    missing = _scenario_material("air_quality_monitor", {**WHITE_LABEL, "quantity": 300, "system_composition": "single_unit"}, "NW-AQ10")
    assert missing[1:4] == [
        "    List price inside the unit price: USD 68.00, taken from the 'Sample (1-50 pcs)' tier of the price list (price list dated 2026-10-15)",
        "    The price list has no 300-unit tier: 300 units falls between the '200 pcs' and '500 pcs' tiers, below the '500 pcs' tier, so the reached '200 pcs' tier applies",
        "    The '200 pcs' tier is empty in the price list, so the 'Sample (1-50 pcs)' tier price is used; the real price for this tier needs separate confirmation",
    ]
    no_prices = _scenario_material("gps_tracker", {**WHITE_LABEL, "quantity": 300}, "NW-PT30", with_prices=False)
    assert no_prices[:2] == ["  300 units", "    List price inside the unit price taken from the '200 pcs' tier of the price list (price list dated 2026-06-30)"]
    assert "35.50" not in "\n".join(no_prices)


def test_material_says_which_tier_the_reference_price_came_from():
    lines = _scenario_material("gps_tracker", {"base_route": "new_design", "quantity": [100, 10000]}, "CX216_MD")
    assert lines[:3] == [
        "  100 units: manual quote, reference unit price USD 21.00",
        "    Reference unit price taken from the 'Sample (1-50 pcs)' tier of the price list (price list dated 2026-10-15)",
        "    The price list has no 100-unit tier: 100 units falls between the 'Sample (1-50 pcs)' and '200 pcs' tiers, below the '200 pcs' tier, so the reached 'Sample (1-50 pcs)' tier applies",
    ]
    at = lines.index("  10000 units: manual quote, reference unit price USD 12.00")
    assert lines[at + 1 : at + 3] == [
        "    Reference unit price taken from the '5,000 pcs' tier of the price list (price list dated 2026-10-15)",
        "    10000 units exceeds the largest tier of the price list, so the '5,000 pcs' tier applies; there is no basis for a larger-volume price, which needs separate confirmation",
    ]
    assert _scenario_material("gps_tracker", {"base_route": "new_design", "quantity": 100}, "CX216_MD", with_prices=False) == [
        "  100 units: manual quote"
    ]


def test_material_for_quotes_saved_before_tier_details():
    old_priced = {"quantity": 300, "manual": False, "unit_price": {"low": "106.00", "high": "106.00"},
                  "one_time": {"low": "210.00", "high": "450.00"}, "total": {"low": "32010.00", "high": "32250.00"},
                  "estimate_class": None, "range_estimated": False, "lines": [],
                  "tier": {"reached": "q200", "priced": "q200", "notes": ["台数在两档之间，按已经达到的那一档报"], "note_names": []}}
    assert phrase._scenario_lines(old_priced, True)[1:] == ["    台数在两档之间，按已经达到的那一档报"]
    old_manual = {"quantity": 100, "manual": True, "reference_unit_price": "172.00", "tier": None, "lines": []}
    assert phrase._scenario_lines(old_manual, True) == ["  100 units: manual quote, reference unit price USD 172.00"]


def test_answer_changing_has_no_prices():
    _, client = _answer(_answer_payload(), changing=True, question="认证费怎么这么贵")
    user = client.calls[0]["messages"][1]["content"]
    assert "    Certification: 已算 (includes estimates)" in user and ", total " not in user and "32160" not in user
    assert user.endswith("This message also changes the requirements or options; the quote is about to be recomputed\nQuestions in this message:\nq1 | 认证费怎么这么贵\nWritten for the salesperson, in this language: 中文 (language code zh)")
    assert "United States USD 4200" in user


def test_numbers_normalized():
    assert phrase._numbers("认证费 $4,200，每台加 1.00 美元，加 12%，单价 53.90") == {"4200", "1", "12", "53.9"}


@pytest.mark.parametrize(
    "bad, problem",
    [
        (_answer_payload("认证费加贴牌起步费一共 $5,400。"), "['5400']"),
        (_answer_payload("  "), "q1: text is empty"),
    ],
)
def test_answer_bad_then_fixed(bad, problem):
    (text, handoff), client = _answer(bad, _answer_payload())
    assert handoff is False and text.startswith("认证费按每个目标市场")
    assert problem in client.calls[1]["messages"][-1]["content"]


def test_answer_allows_customer_numbers():
    messages = [*ANSWER_MESSAGES[:2], "Sales: 800 台的话认证费也一样吗"]
    (text, _), client = _answer(_answer_payload("800 台认证费也是每个市场一笔。"), messages=messages)
    assert len(client.calls) == 1 and text == "800 台认证费也是每个市场一笔。"


def test_answer_needs_engineer():
    (text, handoff), _ = _answer(_answer_payload("材料里没有交期的信息。", needs_engineer=True), question="交期多久")
    assert (text, handoff) == ("材料里没有交期的信息。\n需要你找工程师确认：交期多久", True)


def test_answer_commitment_always_hands_off():
    said = "价目表最小一档是 500 台，这不是起订量，起订量要工程师确认后才能答复客户。"
    (text, handoff), client = _answer(_answer_payload(said, needs_engineer=False, commitment=True), question="最小起订量是多少")
    assert (text, handoff) == (said + "\n需要你找工程师确认：最小起订量是多少", True)
    one = client.calls[0]["response_format"]["json_schema"]["schema"]["properties"]["q1"]
    assert one["required"] == ["commitment", "text", "needs_engineer"] and list(one["properties"]) == one["required"]
    system = client.calls[0]["messages"][0]["content"]
    for word in ("minimum order quantity", "lead time", "payment terms", "warranty", "validity"):
        assert word in system
    (text, handoff), client = _question(_answer_payload(said, needs_engineer=False, commitment=True), question="最小起订量是多少")
    assert handoff is True and text.endswith("需要你找工程师确认：最小起订量是多少")
    assert "minimum order quantity" in client.calls[0]["messages"][0]["content"]
    assert _answer(_answer_payload("材料里没有交期的信息。", needs_engineer=True, commitment=True), question="交期多久")[0][1] is True
    assert _answer(_answer_payload())[0][1] is False


def test_answer_gives_up(capsys):
    bad = _answer_payload("一共 $5,400。")
    (text, handoff), client = _answer(bad, bad)
    assert (text, handoff) == ("需要你找工程师确认：认证费为什么要这么多", True) and len(client.calls) == 2
    (text, handoff), _ = _answer(Reply(error=RuntimeError("timeout")))
    assert (text, handoff) == ("需要你找工程师确认：认证费为什么要这么多", True)
    assert "[phrase] falling back to fixed wording" in capsys.readouterr().out


def _aq(text, answer, handoff, asked_by="customer"):
    return {"text": text, "asked_by": asked_by, "kind": "question", "answer": answer, "handoff": handoff}


@pytest.mark.parametrize(
    "answered, text",
    [
        ([_aq("认证费为什么要这么多", "认证费按每个目标市场收一笔。", False)], "认证费按每个目标市场收一笔。"),
        ([_aq("最快几周能交", "材料里没有交期的信息。", True)], "材料里没有交期的信息。\n需要你找工程师确认：最快几周能交"),
        ([_aq("最快几周能交", "", True)], "需要你找工程师确认：最快几周能交"),
        ([_aq("认证要多久", "认证一般几周。", False), _aq("能便宜点吗", "价钱按价目表算。", True, "user")],
         "1. 认证要多久\n认证一般几周。\n\n2. 能便宜点吗\n价钱按价目表算。\n需要你找工程师确认：能便宜点吗"),
        ([_aq("ID 交给第三方\n只报结构", "", True)], "需要你找工程师确认：ID 交给第三方 只报结构"),
    ],
)
def test_answers_text(answered, text):
    assert phrase.answers_text(answered, "zh") == text


def test_price_change_answers():
    changes = [{"text": "模具费按 8000 报", "asked_by": "user"}, {"text": "单价打个九折", "asked_by": "customer"}]
    answer = fixed_text.text("price_change", "zh")
    assert phrase.price_change_answers(changes, "zh") == [{**changes[0], "kind": "price_change", "answer": answer, "handoff": True},
                                                          {**changes[1], "kind": "price_change", "answer": answer, "handoff": True}]
    assert phrase.price_change_answers([], "zh") == []
    assert phrase.answers_text(phrase.price_change_answers(changes[:1], "zh"), "zh") == f"{answer}\n需要你找工程师确认：模具费按 8000 报"


def test_answer_several_questions():
    questions = [{"text": "认证费为什么要这么多", "asked_by": "customer"}, {"text": "交期多久", "asked_by": "user"}]
    payload = {"q1": {"commitment": False, "text": "认证费按每个目标市场收一笔。", "needs_engineer": False},
               "q2": {"commitment": True, "text": "材料里没有交期的信息。", "needs_engineer": True}}
    client = FakeClient(payload)
    result = phrase.clarify_quote_feedback_questions(
        client, ANSWER_MESSAGES, questions, ANSWER_VIEW, TRACKER, RULES, knowledge.catalog(), False, "zh", ANSWER_CONFIG
    )
    assert result == [_aq("认证费为什么要这么多", "认证费按每个目标市场收一笔。", False),
                      _aq("交期多久", "材料里没有交期的信息。", True, "user")]
    assert client.calls[0]["response_format"]["json_schema"]["schema"]["required"] == ["q1", "q2"]
    user = client.calls[0]["messages"][1]["content"]
    assert "Questions in this message:\nq1 | 认证费为什么要这么多\nq2 | 交期多久\n" in user
    assert "'customer'" not in user and "asked_by" not in user


def test_answer_several_one_bad(capsys):
    questions = [{"text": "认证费为什么要这么多", "asked_by": "customer"}, {"text": "交期多久", "asked_by": "customer"}]
    bad = {"q1": {"commitment": False, "text": "认证费按每个目标市场收一笔。", "needs_engineer": False},
           "q2": {"commitment": True, "text": " ", "needs_engineer": True}}
    client = FakeClient(bad, bad)
    result = phrase.clarify_quote_feedback_questions(
        client, ANSWER_MESSAGES, questions, ANSWER_VIEW, TRACKER, RULES, knowledge.catalog(), False, "zh", ANSWER_CONFIG
    )
    assert "\n- q2: text is empty" in client.calls[1]["messages"][-1]["content"]
    assert result == [_aq("认证费为什么要这么多", "", True), _aq("交期多久", "", True)]
    client = FakeClient({"q1": bad["q1"]}, {"q1": bad["q1"]})
    phrase.clarify_quote_feedback_questions(
        client, ANSWER_MESSAGES, questions, ANSWER_VIEW, TRACKER, RULES, knowledge.catalog(), False, "zh", ANSWER_CONFIG
    )
    assert client.calls[1]["messages"][-1]["content"].endswith("- q2 is missing")


@pytest.mark.parametrize(
    "today, tail",
    [
        ((2026, 10, 4), "valid for 45 days (estimate)"),
        ((2026, 10, 16), "valid for 45 days (estimate)"),
        ((2026, 10, 17), "valid for 45 days and now expired: treat it as a rough level only; if the salesperson asks about the rate, say it has expired and needs reconfirming (estimate)"),
        ((2027, 1, 1), "valid for 45 days and now expired: treat it as a rough level only; if the salesperson asks about the rate, say it has expired and needs reconfirming (estimate)"),
    ],
)
def test_fx_line_says_when_expired(monkeypatch, today, tail):
    monkeypatch.setattr(phrase, "_today", lambda: datetime.date(*today))
    line = next(ln for ln in phrase._internal_lines(RULES) if ln.startswith("- Exchange rate"))
    assert line == "- Exchange rate: 1 USD = 7.20 CNY, recorded on 2026-09-01, " + tail


def test_internal_lines(monkeypatch):
    monkeypatch.setattr(phrase, "_today", lambda: datetime.date(2026, 10, 16))
    lines = phrase._internal_lines(RULES)
    heads = [line for line in lines if not line.startswith("  Source")]
    assert heads == [
        "Internal pricing parameters (internal, do not pass to the customer):",
        "- Unit cost: without a real cost, estimated at 65% of the list unit price (estimate)",
        "- Margin floor: 22%; the quote is flagged when below it (estimate)",
        "- Quote range: required information missing: -30% / +50%; required complete, important missing: -20% / +30%; "
        "mostly complete, with customisation: -10% / +15% (estimate)",
        "- Exchange rate: 1 USD = 7.20 CNY, recorded on 2026-09-01, valid for 45 days (estimate)",
    ]
    i = lines.index(heads[-1])
    assert lines[i + 1] == "  Source (partner RFQ sheet): Rough total from the partner so far: about CNY 480,000, not itemised."
    real = {**RULES, "margin_floor": {**RULES["margin_floor"], "basis": [{"source": "judgment", "reason": "产品负责人 定的"}]}}
    assert "- Margin floor: 22%; the quote is flagged when below it" in phrase._internal_lines(real)


@pytest.mark.parametrize(
    "basis, line",
    [
        ({"source": "reference_case", "quote": "Tooling $17,000"}, "  Source (reference case, a first offer that never closed): Tooling $17,000"),
        ({"source": "judgment", "reason": "小改沿用公版结构"}, "  Source (our judgement): 小改沿用公版结构"),
        ({"source": "estimate", "params": ["x"], "reason": "按常见价估"}, "  Source (our estimate): 按常见价估"),
    ],
)
def test_basis_lines(basis, line):
    assert phrase._basis_lines([basis]) == [line]


def test_every_source_named():
    sections = [*RULES["rules"], RULES["unit_cost"], RULES["margin_floor"], RULES["estimate_classes"], RULES["fx"]]
    assert {b["source"] for r in sections for b in r["basis"]} <= set(phrase.SOURCE_NAMES)


QUESTION_MESSAGES = ["Sales: 想做个定位手表", "AI: 想先确认几件事：...", "Sales: 500 台，PT30 支持 LTE-M 吗"]


def _question(*replies, archetype_key="gps_tracker", answers=None, named=(), question="PT30 支持 LTE-M 吗",
              messages=QUESTION_MESSAGES):
    client = FakeClient(*replies)
    answers = {"quantity": {"status": "answered", "value": 500}} if answers is None else answers
    result = phrase.answer_question(
        client, messages, [{"text": question, "asked_by": "customer"}], knowledge.archetypes(), archetype_key, answers,
        knowledge.catalog(), RULES, list(named), "zh", ANSWER_CONFIG,
    )
    return _joined(result), client


def test_question_material_tracker():
    (text, handoff), client = _question(_answer_payload("NW-PT30 支持 WiFi。"))
    assert (text, handoff) == ("NW-PT30 支持 WiFi。", False)
    system, user = client.calls[0]["messages"]
    assert system["content"] == phrase.QUESTION_PROMPT
    user = user["content"]
    assert f"- {knowledge.archetypes()['air_quality_monitor']['name']}: " in user
    assert f"Product the customer wants: {TRACKER['name']}" in user
    assert "Requirements stated so far:\n- Quantity: 500\n" in user
    assert "- NW-PT30 (Pet GPS Tracker)\n  Spec text: Connectivity:" in user
    assert "  List unit price: 1-50 units 44.00; 200 units 35.50; 500 units 30.50; 1000 units 27.50; 2000 units 26.00; 5000 units 24.50" in user
    assert "NW-AQ10" not in user
    assert "Pricing method (used when the quote is issued):\n- " in user and "this quote" not in user
    assert "\n".join(phrase._internal_lines(RULES)) in user
    assert system["content"].startswith(phrase.SALES_ROLE) and phrase.ANSWER_RULES in system["content"]
    assert user.endswith("Questions in this message:\nq1 | PT30 支持 LTE-M 吗\nWritten for the salesperson, in this language: 中文 (language code zh)")
    assert client.calls[0]["response_format"]["json_schema"]["name"] == "answer_question"


def test_question_material_no_product():
    _, client = _question(_answer_payload("我们主要做 空气质量检测仪和 GPS 定位器。"), archetype_key=None, answers={},
                          question="你们都做哪些产品", messages=["Sales: 你们都做哪些产品"])
    user = client.calls[0]["messages"][1]["content"]
    assert "Product the customer wants: not stated yet" in user and "Requirements stated so far: none yet" in user
    assert "Base models on our price list (model and name only):\n- NW-TAG01 (" in user and "Spec text" not in user
    _, client = _question(_answer_payload("NW-AQ10 可以。"), archetype_key=None, answers={}, named=["NW-AQ10"],
                          question="AQ10 多少钱", messages=["Sales: AQ10 多少钱"])
    user = client.calls[0]["messages"][1]["content"]
    assert "- NW-AQ10 (Desktop Air Quality Monitor)" in user and "List unit price: 1-50 units 68.00; 500 units 49.00; " in user
    assert "NW-TAG01" not in user


def test_question_invented_number_gives_up(capsys):
    bad = _answer_payload("贴牌后大概 76.9 美元一台。")
    (text, handoff), client = _question(bad, bad, question="PT30 多少钱")
    assert (text, handoff) == ("需要你找工程师确认：PT30 多少钱", True) and len(client.calls) == 2
    assert "['76.9']" in client.calls[1]["messages"][-1]["content"]
    (text, handoff), client = _question(_answer_payload("公版原样 500 台是 30.50 美元一台，贴牌、认证另算。"), question="PT30 多少钱")
    assert handoff is False and len(client.calls) == 1


def test_question_needs_engineer():
    (text, handoff), _ = _question(_answer_payload("材料里没有交期的信息。", needs_engineer=True), question="最快几周能交")
    assert (text, handoff) == ("材料里没有交期的信息。\n需要你找工程师确认：最快几周能交", True)

ACCEPT_MESSAGES = ["Sales: Customer needs an air quality monitor, around 500 units", "AI: 按客户的需求拟了 2 个方案 ...", "Sales: 客户说可以，下单"]


def _say(text):
    return {"text": text}


def test_ask_which_option():
    client = FakeClient(_say("客户接受的是 A（NW-AQ10）还是 B（NW-SN03）？也可以两个都要。"))
    text = phrase.ask_which_option(client, ACCEPT_MESSAGES, VIEW, "zh", CONFIG)
    assert text.startswith("客户接受的是")
    system, user = client.calls[0]["messages"]
    assert system["content"] == phrase.WHICH_PROMPT and system["content"].startswith(phrase.SALES_ROLE)
    user = user["content"]
    assert "- A: NW-AQ10 (Desktop Air Quality Monitor)" in user and "manual quote: yes, reason: 主机加传感节点没有主机的公版" in user
    assert user.endswith("Written for the salesperson, in this language: 中文 (language code zh)")


@pytest.mark.parametrize(
    "bad, problem",
    [
        (_say("客户要的是 A（NW-AQ10）吗？"), "B (NW-SN03) must be mentioned"),
        (_say("A（NW-AQ10）$99，还是 B（NW-SN03）？"), "a price or currency appears"),
        (_say(" "), "text is empty"),
    ],
)
def test_ask_which_option_retry_and_fallback(bad, problem, capsys):
    client = FakeClient(bad, bad)
    assert phrase.ask_which_option(client, ACCEPT_MESSAGES, VIEW, "zh", CONFIG) == phrase.which_option_fallback(VIEW, "zh")
    assert problem in client.calls[1]["messages"][-1]["content"]
    assert phrase.which_option_fallback(VIEW, "zh") == "客户接受的是哪个方案？A（NW-AQ10）、B（NW-SN03），也可以几个都要。"


def test_confirm_accept():
    client = FakeClient(_say("已记下客户接受 A（NW-AQ10）。这是即时估价，正式报价需要你找工程师出。"))
    text = phrase.confirm_accept(client, ACCEPT_MESSAGES, VIEW, ["A"], "zh", CONFIG)
    assert text.startswith("已记下客户接受")
    system, user = client.calls[0]["messages"]
    assert system["content"] == phrase.ACCEPT_PROMPT and system["content"].startswith(phrase.SALES_ROLE)
    user = user["content"]
    assert "- A: NW-AQ10" in user and "NW-SN03" not in user
    assert user.endswith("Written for the salesperson, in this language: 中文 (language code zh)")
    assert "(all of these options are priced and none needs a manual quote; do not mention manual quotes)" in user
    client = FakeClient(_say("已记下 A（NW-AQ10）和 B（NW-SN03），B 的价钱要工程师评估后补上。"))
    phrase.confirm_accept(client, ACCEPT_MESSAGES, VIEW, ["A", "B"], "zh", CONFIG)
    assert "do not mention manual quotes" not in client.calls[0]["messages"][1]["content"]


@pytest.mark.parametrize(
    "bad, problem",
    [
        (_say("已记下 A（NW-AQ10），30 天能交。"), "['30']"),
        (_say("好的，记下了。"), "A (NW-AQ10) must be mentioned"),
    ],
)
def test_confirm_accept_retry_and_fallback(bad, problem):
    client = FakeClient(bad, bad)
    assert phrase.confirm_accept(client, ACCEPT_MESSAGES, VIEW, ["A"], "zh", CONFIG) == phrase.accept_fallback(VIEW, ["A"], "zh")
    assert problem in client.calls[1]["messages"][-1]["content"]
    assert phrase.accept_fallback(VIEW, ["A", "B"], "zh") == (
        "已记下客户接受的方案：A（NW-AQ10）、B（NW-SN03）。这是即时估价，正式报价需要你找工程师出。"
    )


@pytest.mark.parametrize(
    "language, text, problem",
    [
        ("zh", "Here are two options.", "but the text has no Chinese characters"),
        ("zh", "按您的需求拟了 2 个方案，NW-PT30 ...", None),
        ("zh-Hant", "按您的需求擬了 2 個方案", None),
        (None, "Here you go.", "but the text has no Chinese characters"),
        ("en", "已记下 A（NW-AQ10）", "the text must not contain Chinese, Japanese or Korean"),
        ("en", "Noted A (NW-AQ10).", None),
        ("es", "Hemos preparado 2 opciones.", None),
        ("en", "Hemos preparado 2 opciones.", None),
        ("ja", "2つのプランをご用意しました。", None),
        ("ja", "按您的需求拟了 2 个方案", "but the text has no kana"),
        ("ko", "두 가지 방안을 준비했습니다.", None),
        ("ko", "Here are two options.", "but the text has no Hangul"),
    ],
)
def test_language_problems(language, text, problem):
    problems = phrase.language_problems(text, language)
    assert (problems == []) if problem is None else (problem in problems[0])


@pytest.mark.parametrize(
    "language, line",
    [
        ("es", "Write in this language: Español (language code es)"),
        ("zh-Hant", "Write in this language: 繁体中文 (language code zh-Hant)"),
        ("sv", "Write in this language: language code sv"),
        (None, "Write in this language: 中文 (language code zh)"),
    ],
)
def test_language_line(language, line):
    assert phrase.language_line(language) == line


def test_sales_line():
    assert phrase.sales_line(fixed_text.SALES_LANGUAGE) == "Written for the salesperson, in this language: 中文 (language code zh)"
    assert phrase.sales_line("en") == "Written for the salesperson, in this language: English (language code en)"


def test_language_from_argument_not_last_line():
    messages = ["Sales: We need a tracking watch", "AI: How many units?", "Sales: 500"]
    client = FakeClient(_payload(KEYS, intro="Still needed for a quote:", question=lambda k: f"How about {k}?", example="White label, 500 units"))
    text, example = phrase.ask_fields(client, messages, TRACKER, KEYS, [], None, "en", CONFIG)
    assert client.calls[0]["messages"][1]["content"].endswith("Written for the salesperson, in this language: English (language code en)")
    assert text.startswith("Still needed for a quote:") and example == "e.g. White label, 500 units"
    client = FakeClient(_payload(KEYS), _payload(KEYS, intro="Still needed for a quote:", question=lambda k: f"How about {k}?",
                                                example="White label"))
    text, _ = phrase.ask_fields(client, messages, TRACKER, KEYS, [], None, "en", CONFIG)
    assert len(client.calls) == 2 and text.startswith("Still needed for a quote:")
    assert "the required language is en; the text must not contain Chinese" in client.calls[1]["messages"][-1]["content"]


@pytest.mark.parametrize("language", ["en", "es", "ja"])
def test_fallbacks_follow_language(language):
    bad = Reply(error=RuntimeError("connection reset"))
    text, _ = phrase.ask_fields(FakeClient(bad, bad), ["Sales: hi"], TRACKER, KEYS, [], None, language, CONFIG)
    assert text == "These are still needed for a quote. Tell me what you know; ask the customer for the rest:\n1. Development type: Off-the-shelf; White label; Minor customization; Major redesign; New design\n2. Project stage: Samples; Engineering prototype; Mass production (if not answered, we will assume: Mass production)\n3. Quantity (if not answered, we will assume: 500 ~ 5,000 units)"
    text, _ = phrase.ask_product(FakeClient(bad, bad), ["Sales: hi"], knowledge.archetypes(), language, CONFIG)
    assert text.startswith("What product does the customer want to make? Our current lines are Air Quality Monitor, GPS Tracker")
    assert phrase.say_goodbye(FakeClient(bad, bad), ["Sales: bye"], language, CONFIG) == fixed_text.TEXTS["goodbye"]["en"]
    assert phrase.which_option_fallback(VIEW, language) == (
        "Which option did the customer accept? A (NW-AQ10), B (NW-SN03). It can be more than one."
    )
    assert phrase.accept_fallback(VIEW, ["A"], language).startswith("Recorded the option the customer accepted: A (NW-AQ10).")
    for t in (phrase.which_option_fallback(VIEW, language), phrase.accept_fallback(VIEW, ["A"], language)):
        assert not re.search(r"[\u4e00-\u9fff]", t)


@pytest.mark.parametrize(
    "text, found",
    [
        ("大约 $99 一台", True),
        ("单价 30 美元", True),
        ("the USD price", True),
        ("USD500", True),
        ("500usd", True),
        ("about 200 RMB", True),
        ("Wir bestätigen dies ausdrücklich.", False),
        ("a soft armband", False),
        ("价钱要工程师确认后再报", False),
    ],
)
def test_price_pattern(text, found):
    assert bool(phrase.PRICE_PATTERN.search(text)) is found


def test_tier_notes_lists_priced_quantities_for_named_models():
    messages = ["Customer: We would like to start with the NW-AT03 or NW-AT05 tracker and the NW-KW01 watch"]
    assert phrase._tier_notes(messages, ["quantity", "timeline"], "zh") == {
        "quantity": "（NW-AT03、NW-AT05、NW-KW01 价目表上有价的台数：样品 1–50 台、200 台、500 台、1,000 台、2,000 台、5,000 台）"
    }
    assert phrase._tier_notes(messages, ["quantity"], "en")["quantity"].startswith(
        " (list prices for NW-AT03, NW-AT05, NW-KW01 exist at: samples 1–50, 200 units, 500 units"
    )
    assert phrase._tier_notes(messages, ["timeline"], "zh") == {}
    assert phrase._tier_notes(["Customer: 想做个定位器"], ["quantity"], "zh") == {}
    assert phrase._tier_notes(["AI: 推荐 NW-AT03"], ["quantity"], "zh") == {}


def test_bundle_note():
    view = {"options": [{"key": "A", "model": "NW-AT03"}, {"key": "B", "model": "NW-AT05"}, {"key": "C", "model": "NW-KW01"}],
            "bundle": {"groups": [["A", "B"], ["C"]], "scenarios": []}}
    assert phrase.bundle_groups(view, "zh") == "方案 A（NW-AT03）或方案 B（NW-AT05）挑一个，加上方案 C（NW-KW01）"
    assert phrase.bundle_groups(view, "en") == "one of Option A (NW-AT03) or Option B (NW-AT05), plus Option C (NW-KW01)"
    assert phrase.bundle_note(view, "zh").startswith("客户要几样一起买：方案 A（NW-AT03）或方案 B（NW-AT05）挑一个，加上方案 C（NW-KW01），")
    assert phrase.bundle_note({**view, "bundle": None}, "zh") is None
    assert phrase.bundle_note({"options": view["options"]}, "zh") is None
