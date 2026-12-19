import copy

import pytest

from fake_llm import FakeClient, Reply
from intake.gaps import compute_gaps
from pricing.quote import OptionSpec, assemble_quote
from quote_graph import knowledge, llm, reply_draft
from quote_graph.quote_view import quote_view

ARCHETYPES = knowledge.archetypes()
CATALOG = knowledge.catalog()
RULES = knowledge.rules_file()
CONFIG = llm.LLMConfig(model="gpt-4.1", max_tokens=2000, temperature=0, request_timeout_seconds=60)


def _a(value):
    return {"status": "answered", "value": value}


ANSWERS = {
    "certification_owner": _a("acme"),
    "industrial_design_owner": _a("acme_design"),
    "base_route": {"status": "unknown"},
    "stage": _a("mass_production"),
    "quantity": {"status": "unknown"},
    "firmware_owner": _a("customer_firmware"), "software_owner": _a("customer_software"),
    "target_markets": _a(["us"]),
    "connectivity": _a("lte_m"),
    "timeline": _a(7),
    "form_factor": _a("项圈夹扣式"),
    "water_resistance": _a("ip67"),
    "positioning": _a("gnss_wifi_lbs"),
    "runtime": _a("一整天"),
    "target_unit_price": _a("越便宜越好"),
    "key_components": _a("STM32U5"),
    "enclosure": _a("用公版外壳"),
    "sample_quantity": _a(10),
}
SPECS = [
    OptionSpec("A", "NW-PT30", {"base_route": "white_label"}, "要自己联网上报位置，PT30 走 LTE-M、IP67 防水，公版直接贴牌出货最快"),
    OptionSpec("B", "NW-PT30C", {"base_route": "minor_change"}, "PT30C 用 u-blox 定位模块，还带活动监测，在公版上小改外观"),
]
MESSAGES = [
    "Customer: We need a pet tracker that reports on its own, for the US, in 6 weeks. Do you have one that is waterproof?",
    "AI: 有，NW-PT30 是 IP67 防水。\n还缺这几项才能报价，你知道的直接告诉我，不知道的需要问客户。\n1. ...",
    "Customer: Firmware is ours. What would tooling cost?",
    "AI: 全新开发的模具费按公司定价办法是 17000 美元，参考了 Heron 首轮开价。\n需要你找工程师确认：What would tooling cost?",
    "Sales: 这个数是怎么来的？",
    "AI: 出处是 Heron 首轮开价，没成交。这是公司内部定价参数，不要直接转给客户。\n需要你找工程师确认：这个数是怎么来的？",
]
ASKED = [
    {"seq": 2, "text": "Do you have one that is waterproof?", "asked_by": "customer", "kind": "question", "answer": "有，NW-PT30 是 IP67 防水。", "handoff": False},
    {"seq": 4, "text": "What would tooling cost?", "asked_by": "customer", "kind": "question",
     "answer": "全新开发的模具费按公司定价办法是 17000 美元，参考了 Heron 首轮开价。", "handoff": True},
    {"seq": 6, "text": "这个数是怎么来的？", "asked_by": "user", "kind": "question", "answer": "出处是 Heron 首轮开价，没成交。", "handoff": True},
]


def _state(**over):
    quote = assemble_quote(ARCHETYPES["gps_tracker"], ANSWERS, SPECS, CATALOG, RULES, "zh")
    state = {
        "messages": MESSAGES,
        "asked_questions": ASKED,
        "quote": quote,
        "quoted_archetype_key": "gps_tracker",
        "quoted_answers": ANSWERS,
        "answers": ANSWERS,
        "archetype_key": "gps_tracker",
        "gaps": None,
        "quote_feedback": None,
        "intent": "continue",
        "stopped_asking": False,
        "skip_said_by": None,
    }
    return {**state, **over}


def _view():
    return quote_view(_state()["quote"], ARCHETYPES["gps_tracker"], ANSWERS, CATALOG, RULES, "zh")


GOOD = {
    "subject": "Your quote for the pet tracker",
    "opening": "Thank you for your inquiry. We prepared 2 options for you; our engineers will confirm pricing and send a formal quote.",
    "answers": [{"id": "a0", "reply": "Yes, the NW-PT30 is waterproof."}],
    "confirm_later": [{"id": "h0", "reply": "We'll confirm the tooling cost with our engineers and get back to you."}],
    "asks_intro": "To make the quote more accurate, could you tell us:",
    "asks": [
        {"key": "base_route", "question": "Would you like white label, a minor change, a major change, or a new design?"},
        {"key": "quantity", "question": "Roughly how many units do you need?"},
    ],
    "optional_intro": "If it's convenient, these would also help, but feel free to skip them:",
    "optional_asks": [{"key": "packaging", "question": "Do you need custom packaging?"}],
    "customer_unknown": [],
    "scope_intro": "This quote is based on the following understanding; please tell us if anything differs:",
    "scope": [
        {"key": "stage", "note": "Stage: mass production"},
        {"key": "firmware_owner", "note": "Firmware: developed by you; we handle flashing and production-line testing"},
        {"key": "software_owner", "note": "App, backend and cloud software: developed by you"},
        {"key": "industrial_design_owner", "note": "Industrial design: by us"},
        {"key": "certification_owner", "note": "Certification: arranged by us"},
        {"key": "target_markets", "note": "Markets: United States"},
    ],
    "closing": "We look forward to your feedback.",
    "price_words": {
        "option": "Option", "units": "units", "total": "Total",
        "unit_price": "unit price", "one_time": "one-time fees",
        "estimate_note": "These are estimates; our engineers' formal quote will prevail.",
        "manual_note": "Pricing to follow after our engineers' review.",
        "reference_only": "closest existing product, for reference only",
        "price_tier": "price tier applied",
        "above_tier_note": "For quantities above our largest price tier, that tier's price is used; larger volumes will be quoted after confirmation.",
        "empty_tier_note": "Where a quantity tier has no price yet, the next smaller tier's price is used; the actual price will follow.",
        "sample_range_note": "Your quantity is above our sample range but below our first volume tier, so sample pricing is shown; the price for your quantity will follow.",
        "certification_reference": "Certification, if required (not included in the totals above)",
        "bundle_total": "Combined total (one item from each group)",
        "bundle_quantity_note": "The combined total assumes the same quantity of each item; let us know if you need different quantities.",
    },
    "suggestions": {
        "customer_unanswered": {"found": True, "quote": "in 6 weeks", "advice": "客户说 6 周要货，信里没有回应",
                                "instruction": "说明交期要等工程师确认后回复"},
        "plan_unconfirmed": {"found": False, "quote": "", "advice": "", "instruction": ""},
        "sales_unsaid": {"found": False, "quote": "", "advice": "", "instruction": ""},
    },
}


SCOPE = [s["key"] for s in GOOD["scope"]]
NO_SCOPE = {"scope_intro": "", "scope": []}


def _with(**over):
    return {**copy.deepcopy(GOOD), **over}


def _check(payload, state=None, language="en", previous_text=""):
    state = state or _state()
    view = _view()
    keys, optional = reply_draft.asked_keys(state, view)
    lines = reply_draft.phrase._field_lines(ARCHETYPES["gps_tracker"], keys + optional, [])
    answered, confirm = reply_draft.customer_questions(state)
    return reply_draft._check_draft(
        payload, state["messages"], view, lines, answered, confirm, keys, optional, [], SCOPE, False, language, previous_text
    )


def test_writes_draft():
    client = FakeClient(GOOD)
    draft = reply_draft.reply_draft(client, _state(), "en", "", CONFIG, None)
    assert len(client.calls) == 1
    assert draft == {
        "subject": "Your quote for the pet tracker",
        "body": "Thank you for your inquiry. We prepared 2 options for you; our engineers will confirm pricing and send a formal quote.\n\n"
        "Option A · NW-PT30\n"
        "- 500 units: Total US$20,300 (unit price US$31.30; one-time fees US$4,650)\n"
        "- 5,000 units: Total US$131,150 (unit price US$25.30; one-time fees US$4,650)\n\n"
        "Option B · NW-PT30C\n"
        "- 500 units: Total US$21,550 (unit price US$33.80; one-time fees US$4,650)\n"
        "- 5,000 units: Total US$143,650 (unit price US$27.80; one-time fees US$4,650)\n\n"
        "These are estimates; our engineers' formal quote will prevail.\n\n"
        "This quote is based on the following understanding; please tell us if anything differs:\n"
        "- Stage: mass production\n"
        "- Firmware: developed by you; we handle flashing and production-line testing\n"
        "- App, backend and cloud software: developed by you\n"
        "- Industrial design: by us\n"
        "- Certification: arranged by us\n"
        "- Markets: United States\n\n"
        "Yes, the NW-PT30 is waterproof.\n\n"
        "We'll confirm the tooling cost with our engineers and get back to you.\n\n"
        "To make the quote more accurate, could you tell us:\n"
        "1. Would you like white label, a minor change, a major change, or a new design?\n"
        "2. Roughly how many units do you need?\n\n"
        "If it's convenient, these would also help, but feel free to skip them:\n"
        "3. Do you need custom packaging?\n\n"
        "We look forward to your feedback.",
        "note": {
            "answered": ["Do you have one that is waterproof?"],
            "confirm": ["What would tooling cost?"],
            "confirm_sales": [],
            "asks": ["Starting point", "Quantity"],
            "optional_asks": ["Packaging requirements"],
            "customer_unknown": [],
            "scope": ["How far this round goes", "Who does the device firmware", "Who does the software outside the device (phone app, backend, cloud)",
                      "Who does the industrial design (ID)", "Who handles certification", "Countries or regions where it will be sold"],
            "prices": {"priced": ["A", "B"], "manual": []},
            "left_out": ["这个数是怎么来的？"],
            "suggestions": [{"quote": "in 6 weeks", "advice": "客户说 6 周要货，信里没有回应", "instruction": "说明交期要等工程师确认后回复"}],
            "lost_edits": [],
            "taken_as_instructions": [],
            "seed": None,
            "components": False,
        },
    }
    assert "6 周要货" not in draft["body"]
    user = client.calls[0]["messages"][1]["content"]
    assert user.startswith("Conversation:\n" + MESSAGES[0])
    assert "Drafted options (2 in total, in this order):\n- A: NW-PT30" in user and "  Why this option: 要自己联网上报位置" in user
    assert "Information to ask the customer:\n- base_route: " in user and "\n- quantity: " in user
    assert "Information that is optional:\n- packaging: " in user
    assert ("Questions the customer asked that the AI has answered:\na0 | Do you have one that is waterproof?\n  AI answer: 有，NW-PT30 是 IP67 防水。\n\n"
            "Questions the customer asked that need an engineer:\nh0 | What would tooling cost?\n\n"
            "Things the salesperson wants handed to an engineer (worded for colleagues):\nnone\n\n") in user
    assert "| 这个数是怎么来的？" not in user
    assert "Current stage: the quote has been issued; waiting for the customer to review it" in user and user.endswith("Write in this language: English (language code en)")
    assert "\nSalesperson's requests for this email: none\n" in user
    props = client.calls[0]["response_format"]["json_schema"]["schema"]["properties"]
    assert props["answers"]["items"]["properties"]["id"]["enum"] == ["a0"]
    assert props["confirm_later"]["items"]["properties"]["id"]["enum"] == ["h0"]
    assert props["asks"]["items"]["properties"]["key"]["enum"] == ["base_route", "quantity"]
    assert props["optional_asks"]["items"]["properties"]["key"]["enum"] == ["packaging"]
    assert props["suggestions"]["required"] == ["customer_unanswered", "plan_unconfirmed", "sales_unsaid"]
    assert props["suggestions"]["properties"]["sales_unsaid"]["required"] == ["found", "quote", "advice", "instruction"]


def _tip(quote="in 6 weeks", advice="客户说 6 周要货，信里没有回应", instruction="说明交期要等工程师确认后回复", found=True):
    return {"found": found, "quote": quote, "advice": advice, "instruction": instruction}


def _tips(**over):
    return {**{k: _tip("", "", "", found=False) for k in reply_draft.SUGGESTION_SPOTS}, **over}


def _noted(suggestions, state=None):
    client = FakeClient(_with(suggestions=suggestions))
    return reply_draft.reply_draft(client, state or _state(), "en", "", CONFIG, None)["note"]["suggestions"]


def test_draft_note_suggestions():
    inside = _tip(advice="模具费 17000 美元是内部的数，信里没写", instruction="不用改")
    assert _check(_with(suggestions=_tips(customer_unanswered=inside))) == []
    assert _noted(_tips()) == []
    plan = _tip(quote="PT30C 用 u-blox 定位模块", advice="方案 B 的定位模块不一样，信里没说明", instruction="说明方案 B 的定位模块不一样")
    sales = _tip(quote="这个数是 怎么来的", advice=" 销售问过这个数的来历 ", instruction="不用写进信里")
    assert _noted(_tips(sales_unsaid=sales, plan_unconfirmed=plan, customer_unanswered=_tip(quote="IN 6  WEEKS"))) == [
        {"quote": "IN 6  WEEKS", "advice": "客户说 6 周要货，信里没有回应", "instruction": "说明交期要等工程师确认后回复"},
        {"quote": "PT30C 用 u-blox 定位模块", "advice": "方案 B 的定位模块不一样，信里没说明", "instruction": "说明方案 B 的定位模块不一样"},
        {"quote": "这个数是 怎么来的", "advice": "销售问过这个数的来历", "instruction": "不用写进信里"},
    ]
    for bad in (_tip(found=False), _tip(instruction=" "), _tip(advice="Mention the lead time."),
                _tip(advice="納期について記載してもよい。"), _tip(instruction="납기를 안내해 주세요.")):
        assert _noted(_tips(customer_unanswered=bad, sales_unsaid=_tip())) == [
            {"quote": "in 6 weeks", "advice": "客户说 6 周要货，信里没有回应", "instruction": "说明交期要等工程师确认后回复"}]
    for quote in (" ", "客户要得急", "参考了 Heron 首轮开价"):
        assert _noted(_tips(customer_unanswered=_tip(quote=quote))) == [
            {"quote": "", "advice": "客户说 6 周要货，信里没有回应", "instruction": "说明交期要等工程师确认后回复"}]
    assert len(_noted(_tips(customer_unanswered=_tip(advice="信里没提 EVT 的安排")))) == 1


def test_draft_note_cases():
    asked = [*ASKED, {"seq": 8, "text": "这个数是 怎么来的？", "asked_by": "user", "kind": "question", "answer": "……", "handoff": True}]
    client = FakeClient(GOOD)
    assert reply_draft.reply_draft(client, _state(asked_questions=asked), "en", "", CONFIG, None)["note"]["left_out"] == ["这个数是怎么来的？"]
    client = FakeClient(_with(asks=[], asks_intro="", optional_asks=[], optional_intro="", **NO_SCOPE))
    note = reply_draft.reply_draft(client, _state(intent="end"), "en", "", CONFIG, None)["note"]
    assert note["prices"] is None and note["asks"] == [] and note["optional_asks"] == []
    client = FakeClient(_with(opening="Thank you for your inquiry.", **NO_SCOPE))
    note = reply_draft.reply_draft(client, _before_quote(), "en", "", CONFIG, None)["note"]
    assert note["prices"] is None and note["asks"] == ["Starting point", "Quantity"] and note["optional_asks"] == ["Packaging requirements"]
    good = _with(**NO_SCOPE, opening="Thank you for reaching out.", asks=[{"key": "product", "question": "What would you like to build?"}],
                 optional_intro="", optional_asks=[])
    note = reply_draft.reply_draft(FakeClient(good), _before_quote(archetype_key=None, gaps=None), "en", "", CONFIG, None)["note"]
    assert note["asks"] == ["What product the customer wants"] and note["optional_asks"] == []
    assert reply_draft.draft_note(_state(), None, [], [], [], [], [], (["A"], ["B"]), _tips(), "")["prices"] == {"priced": ["A"], "manual": ["B"]}


def _logged(seq, text, asked_by, handoff, kind="question"):
    return {"seq": seq, "text": text, "asked_by": asked_by, "kind": kind, "answer": f"回答 {seq}", "handoff": handoff}


def test_customer_questions():
    answered, confirm = reply_draft.customer_questions(_state())
    assert [q["text"] for q in answered] == ["Do you have one that is waterproof?"]
    assert [q["text"] for q in confirm] == ["What would tooling cost?"]
    asked = [_logged(2, "Lead time?", "customer", True), _logged(4, "MOQ?", "customer", False), _logged(8, "lead  time?", "customer", False)]
    answered, confirm = reply_draft.customer_questions(_state(asked_questions=asked))
    assert [(q["text"], q["seq"]) for q in answered] == [("lead  time?", 8), ("MOQ?", 4)] and confirm == []
    assert reply_draft.customer_questions(_state(asked_questions=[_logged(2, "模具费怎么来的", "user", True)])) == ([], [])
    assert reply_draft.customer_questions(_state(asked_questions=[])) == ([], [])
    asked = [_logged(2, "能不能赶上三月中旬我们答不了，转工程师", "user", True, "engineer_request"), _logged(4, "Lead time?", "customer", True),
             _logged(6, "单价打九折", "user", True, "price_change"), _logged(8, "能不能赶上三月中旬我们答不了，转工程师", "user", True, "engineer_request")]
    answered, confirm = reply_draft.customer_questions(_state(asked_questions=asked))
    assert answered == [] and [(q["text"], q["seq"]) for q in confirm] == [("Lead time?", 4), ("能不能赶上三月中旬我们答不了，转工程师", 8)]


def test_engineer_request_in_draft():
    asked = [*ASKED, _logged(8, "能不能赶上三月中旬我们答不了，转工程师", "user", True, "engineer_request")]
    good = _with(confirm_later=[{"id": "h0", "reply": "We'll confirm the tooling cost with our engineers and get back to you."},
                                {"id": "h1", "reply": "We'll confirm with our engineers whether delivery by mid-March is possible."}])
    client = FakeClient(good)
    draft = reply_draft.reply_draft(client, _state(asked_questions=asked), "en", "", CONFIG, None)
    user = client.calls[0]["messages"][1]["content"]
    assert ("Questions the customer asked that need an engineer:\nh0 | What would tooling cost?\n\n"
            "Things the salesperson wants handed to an engineer (worded for colleagues):\nh1 | 能不能赶上三月中旬我们答不了，转工程师\n\n") in user
    props = client.calls[0]["response_format"]["json_schema"]["schema"]["properties"]
    assert props["confirm_later"]["items"]["properties"]["id"]["enum"] == ["h0", "h1"]
    assert "mid-March" in draft["body"]
    note = draft["note"]
    assert note["confirm"] == ["What would tooling cost?"] and note["confirm_sales"] == ["能不能赶上三月中旬我们答不了，转工程师"]
    assert note["left_out"] == ["这个数是怎么来的？"]
    assert "Leave out internal wording such as" in client.calls[0]["messages"][0]["content"]


def test_engineer_request_may_be_empty():
    asked = [*ASKED, _logged(8, "这个转工程师吧", "user", True, "engineer_request")]
    good = _with(confirm_later=[{"id": "h0", "reply": "We'll confirm the tooling cost with our engineers and get back to you."},
                                {"id": "h1", "reply": ""}])
    client = FakeClient(good)
    draft = reply_draft.reply_draft(client, _state(asked_questions=asked), "en", "", CONFIG, None)
    assert len(client.calls) == 1 and "\n\n\n" not in draft["body"]
    assert draft["note"]["confirm_sales"] == ["这个转工程师吧"]
    bad = _with(confirm_later=[{"id": "h0", "reply": ""}, {"id": "h1", "reply": "We'll check with our engineers."}])
    client = FakeClient(bad, bad)
    assert reply_draft.reply_draft(client, _state(asked_questions=asked), "en", "", CONFIG, None) is None


def test_stage_and_asks():
    view = _view()
    cases = [
        (_state(), "the quote has been issued; waiting for the customer to review it", (["base_route", "quantity"], ["packaging"])),
        (_state(quote_feedback={"kind": "accept", "options": ["A", "B"]}), "the customer accepted option A, B", ([], [])),
        (_state(quote_feedback={"kind": "end", "options": []}), "the customer said they will not proceed for now", ([], [])),
        (_state(intent="end"), "the customer said they will not proceed for now", ([], [])),
        (_state(stopped_asking=True, skip_said_by="customer"), "the quote has been issued; the customer left the unstated items to us; waiting for the customer to review it", ([], [])),
        (_state(stopped_asking=True, skip_said_by="user"), "the quote has been issued; waiting for the customer to review it", (["base_route", "quantity"], ["packaging"])),
        (_state(stopped_asking=True), "the quote has been issued; waiting for the customer to review it", (["base_route", "quantity"], ["packaging"])),
    ]
    old = _state(stopped_asking=True)
    del old["skip_said_by"]
    assert reply_draft._stage(old) == "waiting"
    for state, line, keys in cases:
        assert (reply_draft._stage_line(state), reply_draft.asked_keys(state, view)) == (line, keys)


def test_asks_all_three_levels():
    gaps = [{"key": "runtime", "criticality": "important"}, {"key": "packaging", "criticality": "optional"},
            {"key": "base_route", "criticality": "blocking"}, {"key": "water_resistance", "criticality": "important"},
            {"key": "quantity", "criticality": "blocking"}, {"key": "enclosure", "criticality": "optional"}]
    assert reply_draft.asked_keys(_state(), {"gaps": gaps}) == (["base_route", "quantity", "runtime", "water_resistance"], ["packaging", "enclosure"])
    assert reply_draft.asked_keys(_state(), {"gaps": gaps[1:2]}) == ([], ["packaging"])
    assert reply_draft.asked_keys(_state(), {"gaps": []}) == ([], [])


def test_asks_are_capped():
    def gap(key, level):
        return {"key": key, "criticality": level}

    gaps = [gap("quantity", "blocking"), gap("firmware_owner", "blocking"), gap("form_factor", "important"),
            gap("certification_owner", "important"), gap("connectivity", "important"), gap("water_resistance", "important"),
            gap("runtime", "important"), gap("key_components", "optional"), gap("enclosure", "optional"),
            gap("packaging", "optional"), gap("target_unit_price", "optional")]
    must, optional = reply_draft.asked_keys(_state(), {"gaps": gaps})
    assert must == ["quantity", "firmware_owner", "certification_owner", "form_factor", "connectivity"]
    assert optional == ["key_components", "enclosure", "packaging"]
    assert (reply_draft.MAX_IMPORTANT_ASKS, reply_draft.MAX_OPTIONAL_ASKS) == (3, 3)


def test_logo_method_is_part_of_the_scope():
    tracker = ARCHETYPES["gps_tracker"]
    assert "logo_method" not in reply_draft.scope_keys_of(tracker, ANSWERS)
    answers = {**ANSWERS, "logo_method": _a("laser-engraved")}
    keys = reply_draft.scope_keys_of(tracker, answers)
    assert keys[-1] == "logo_method"
    assert reply_draft._scope_lines(tracker, answers, keys)[-1] == "- logo_method: How the logo is applied = laser-engraved"


def test_greeting_rule_in_prompt():
    assert "greeting and no signature; the salesperson adds them" in reply_draft.DRAFT_PROMPT
    assert "asks for a greeting (e.g. 'open with Hi Daniel'), write it on" in reply_draft.DRAFT_PROMPT


def test_certification_owner_asked_in_main_list():
    answers = {k: v for k, v in ANSWERS.items() if k != "certification_owner"}
    gaps = compute_gaps(ARCHETYPES["gps_tracker"], answers)
    view = {"gaps": [{"key": g.key, "criticality": g.criticality} for g in gaps.gaps]}
    assert reply_draft.asked_keys(_state(), view) == (["base_route", "quantity", "certification_owner"], ["packaging"])


def test_industrial_design_owner_asked_in_main_list():
    answers = {**{k: v for k, v in ANSWERS.items() if k != "industrial_design_owner"}, "base_route": _a("new_design")}
    gaps = compute_gaps(ARCHETYPES["gps_tracker"], answers)
    view = {"gaps": [{"key": g.key, "criticality": g.criticality} for g in gaps.gaps]}
    assert reply_draft.asked_keys(_state(), view) == (["quantity", "industrial_design_owner"], ["packaging"])
    gaps = compute_gaps(ARCHETYPES["gps_tracker"], {**answers, "base_route": _a("white_label")})
    view = {"gaps": [{"key": g.key, "criticality": g.criticality} for g in gaps.gaps]}
    assert reply_draft.asked_keys(_state(), view) == (["quantity"], ["packaging"])


def test_optional_check_and_numbering():
    assert _check(_with(optional_asks=[])) == ["keys of optional_asks must be exactly ['packaging'] in this order, got []"]
    assert _check(_with(optional_intro=" ")) == ["optional_intro is empty"]
    assert _check(_with(optional_asks=[{"key": "packaging", "question": ""}])) == ["question of packaging in optional_asks is empty"]
    assert _check(_with(optional_intro="These won't change the USD price, feel free to skip:")) == ["a price or currency appears; prices follow in a formal quote once engineers confirm and must not appear in the draft"]
    assert _check(_with(optional_asks=[{"key": "packaging", "question": "Custom packaging adds USD cost; do you need it?"}])) == [
        "a price or currency appears; prices follow in a formal quote once engineers confirm and must not appear in the draft"]
    body = reply_draft.assemble_body(_with(asks=[], asks_intro=""), "")
    assert "If it's convenient, these would also help, but feel free to skip them:\n1. Do you need custom packaging?" in body


def test_instructions_passed_and_rules_still_checked():
    client = FakeClient(GOOD)
    reply_draft.reply_draft(client, _state(), "en", "  写短一点，语气正式一点 ", CONFIG, None)
    system, user = client.calls[0]["messages"]
    assert "\nSalesperson's requests for this email: 写短一点，语气正式一点\n\nWrite in this language: English (language code en)" in user["content"]
    assert "Where it conflicts with the rules above, the rules win" in system["content"]
    leak = _with(closing="As requested, tooling is about 17000.")
    client = FakeClient(leak, leak)
    assert reply_draft.reply_draft(client, _state(), "en", "把模具费 17000 告诉客户", CONFIG, None) is None


def _scenario(quantity, manual, estimated=True, flags=(), priced=None, lines=()):
    money = None if manual else {"low": "1000.00", "high": "1200.00"}
    low, high = priced or (quantity, quantity)
    tier = None if manual else {"flags": list(flags), "priced_qty": {"min": low, "max": high}}
    return {"quantity": quantity, "manual": manual, "total": money, "unit_price": None if manual else {"low": "2.00", "high": "2.00"},
            "one_time": None, "range_estimated": estimated, "tier": tier, "lines": list(lines)}


def test_price_block_cases():
    words = GOOD["price_words"]
    view = {"options": [
        {"key": "A", "model": "NW-PT30", "reference_only": False,
         "scenarios": [_scenario(500, False, estimated=False), _scenario(5000, True)]},
        {"key": "B", "model": None, "reference_only": False, "scenarios": [_scenario(500, True)]},
    ]}
    assert reply_draft.price_plan(view) == (["A"], ["B"])
    assert reply_draft.price_block(view, words, "en") == (
        "Option A · NW-PT30\n- 500 units: Total US$1,000 – US$1,200 (unit price US$2)\n"
        "- 5,000 units: Pricing to follow after our engineers' review.\n\n"
        "Option B: Pricing to follow after our engineers' review."
    )
    assert "- 500 units：Total US$1,000 – US$1,200（unit price US$2）" in reply_draft.price_block(view, words, "zh")
    manual = {"options": [view["options"][1]]}
    assert reply_draft.price_plan(manual) == ([], ["B"])
    assert reply_draft.price_block(manual, words, "en") == "Option B: Pricing to follow after our engineers' review."
    assert reply_draft.price_block(manual, words, "ja") == "Option B：Pricing to follow after our engineers' review."
    reference = {"options": [
        {"key": "A", "model": "CX216_MD", "reference_only": True, "scenarios": [_scenario(500, True)]},
    ]}
    assert reply_draft.price_block(reference, words, "en") == (
        "Option A · CX216_MD (closest existing product, for reference only): Pricing to follow after our engineers' review."
    )
    assert reply_draft.price_block(reference, words, "zh").startswith(
        "Option A · CX216_MD（closest existing product, for reference only）："
    )


def test_price_block_says_which_tier_was_used():
    words = GOOD["price_words"]
    above, empty = words["above_tier_note"], words["empty_tier_note"]

    def block(*scenarios, language="en"):
        view = {"options": [{"key": "A", "model": "NW-PT30", "reference_only": False, "scenarios": list(scenarios)}]}
        return reply_draft.price_block(view, words, language)

    assert block(_scenario(500, False, estimated=False)) == "Option A · NW-PT30\n- 500 units: Total US$1,000 – US$1,200 (unit price US$2)"
    assert block(_scenario(300, False, estimated=False, flags=["between_tiers"], priced=(200, 200))) == (
        "Option A · NW-PT30\n- 300 units: Total US$1,000 – US$1,200 (unit price US$2; price tier applied: 200 units)"
    )
    assert block(_scenario(10000, False, estimated=False, flags=["above_max_tier"], priced=(5000, 5000))) == (
        "Option A · NW-PT30\n- 10,000 units: Total US$1,000 – US$1,200 (unit price US$2; price tier applied: 5,000 units)\n\n" + above
    )
    assert block(_scenario(300, False, estimated=False, flags=["between_tiers", "tier_price_missing"], priced=(1, 50))) == (
        "Option A · NW-PT30\n- 300 units: Total US$1,000 – US$1,200 (unit price US$2; price tier applied: 1–50 units)\n\n" + empty
    )
    assert block(_scenario(100, False, estimated=False, flags=["between_tiers", "beyond_sample_range"], priced=(1, 50))) == (
        "Option A · NW-PT30\n- 100 units: Total US$1,000 – US$1,200 (unit price US$2; price tier applied: 1–50 units)\n\n"
        + words["sample_range_note"]
    )
    both = block(_scenario(8000, False, flags=["above_max_tier"], priced=(5000, 5000)),
                 _scenario(10000, False, flags=["above_max_tier"], priced=(5000, 5000)))
    assert both.endswith(f"\n\n{above}\n\n{words['estimate_note']}") and both.count(above) == 1
    assert "（unit price US$2；price tier applied：200 units）" in block(
        _scenario(300, False, flags=["between_tiers"], priced=(200, 200)), language="zh")
    old = {**_scenario(300, False, estimated=False), "tier": {"reached": "q200", "priced": "q200", "notes": [], "note_names": []}}
    assert block(old) == "Option A · NW-PT30\n- 300 units: Total US$1,000 – US$1,200 (unit price US$2)"


def test_price_block_certification_reference():
    words = GOOD["price_words"]
    cert = {"key": "certification", "status": "reference", "estimated": True, "one_time": {"low": "4200.00", "high": "4200.00"}}
    view = {"options": [{"key": "A", "model": "NW-AT03", "reference_only": False,
                         "scenarios": [_scenario(200, False, estimated=False, lines=[cert]),
                                       _scenario(500, False, estimated=False, lines=[cert])]}]}
    block = reply_draft.price_block(view, words, "en")
    assert block.count("- Certification, if required (not included in the totals above): US$4,200") == 1
    assert block.endswith("US$4,200\n\n" + words["estimate_note"])
    priced = {**cert, "status": "priced"}
    view["options"][0]["scenarios"] = [_scenario(200, False, estimated=False, lines=[priced])]
    assert "Certification, if required" not in reply_draft.price_block(view, words, "en")


def test_price_block_estimate_note_when_any_line_is_estimated():
    words = GOOD["price_words"]

    def block(lines):
        view = {"options": [{"key": "A", "model": "NW-PT30", "reference_only": False,
                             "scenarios": [_scenario(500, False, estimated=False, lines=lines)]}]}
        return reply_draft.price_block(view, words, "en")

    assert block([{"status": "priced", "estimated": True}]).endswith("\n\n" + words["estimate_note"])
    assert words["estimate_note"] not in block([{"status": "priced", "estimated": False}])
    assert words["estimate_note"] not in block([{"status": "not_applicable", "estimated": True}])


def test_no_prices_when_ended():
    client = FakeClient(_with(asks=[], asks_intro="", optional_asks=[], optional_intro="", **NO_SCOPE))
    draft = reply_draft.reply_draft(client, _state(intent="end"), "en", "", CONFIG, None)
    assert "US$" not in draft["body"] and "Option A · NW-PT30" not in draft["body"]
    assert "How prices are listed: this email lists no prices" in client.calls[0]["messages"][1]["content"]
    client = FakeClient(GOOD)
    reply_draft.reply_draft(client, _state(), "en", "", CONFIG, None)
    assert "How prices are listed: the program lists estimated prices for option A, B" in client.calls[0]["messages"][1]["content"]


def test_price_words_checked():
    words = {**GOOD["price_words"], "manual_note": " "}
    assert _check(_with(price_words=words)) == ["manual_note in price_words is empty"]
    words = {**GOOD["price_words"], "estimate_note": "Valid for 37 days."}
    assert _check(_with(price_words=words)) == ["numbers that are not in the material: ['37']"]
    words = {**GOOD["price_words"], "reference_only": "closest existing product (for reference only)"}
    assert _check(_with(price_words=words)) == ["reference_only in price_words must not contain parentheses; the program puts it in parentheses"]
    words = {**GOOD["price_words"], "total": "合计"}
    assert _check(_with(price_words=words)) == ["the required language is en; the text must not contain Chinese, Japanese or Korean"]


def test_no_asks_when_accepted():
    state = _state(quote_feedback={"kind": "accept", "options": ["A"]})
    payload = _with(asks=[], asks_intro="", optional_asks=[], optional_intro="", closing="We'll arrange the next steps for option A.")
    client = FakeClient(payload)
    draft = reply_draft.reply_draft(client, state, "en", "", CONFIG, None)
    assert "could you tell us" not in draft["body"] and draft["body"].endswith("We'll arrange the next steps for option A.")
    assert "Information to ask the customer:\nnone\n" in client.calls[0]["messages"][1]["content"]
    assert "Information that is optional:\nnone\n" in client.calls[0]["messages"][1]["content"]
    assert _check(_with(asks=[], optional_asks=[]), state) == ["there is no information to ask, so asks_intro must be an empty string", "there is no optional information, so optional_intro must be an empty string"]


def test_check_problems():
    assert _check(GOOD) == []
    assert _check(_with(answers=[], confirm_later=[*GOOD["confirm_later"], {"id": "h1", "reply": "x"}], asks=GOOD["asks"][::-1])) == [
        "ids of answers must be exactly ['a0'] in this order, got []",
        "ids of confirm_later must be exactly ['h0'] in this order, got ['h0', 'h1']",
        "keys of asks must be exactly ['base_route', 'quantity'] in this order, got ['quantity', 'base_route']",
    ]
    empty = {"answers": [{"id": "a0", "reply": " "}], "confirm_later": [{"id": "h0", "reply": ""}]}
    assert _check(_with(subject=" ", asks_intro="", **empty)) == ["subject is empty", "asks_intro is empty", "reply of a0 is empty", "reply of h0 is empty"]
    state = _state(asked_questions=[ASKED[2]])
    assert _check(_with(answers=[], confirm_later=[]), state) == []


def test_check_internal_info():
    leak = [{"id": "h0", "reply": "Tooling is about $17000, based on what Heron was quoted."}]
    assert _check(_with(confirm_later=leak)) == [
        "a price or currency appears; prices follow in a formal quote once engineers confirm and must not appear in the draft", "numbers that are not in the material: ['17000']", "names of internal sources appear: ['Heron']"
    ]
    assert _check(_with(closing="We noted the 6-week target for the 2 options; NW-PT30 fits.")) == []
    assert _check(_with(closing="Please let us know how long it should run on 1 charge.")) == []
    assert _check(_with(closing="It should run 12 hours on 1 charge.")) == ["numbers that are not in the material: ['12']"]
    state = _state(messages=["Customer: This is Heron. Do you have one that is waterproof?", *MESSAGES[1:]])
    assert _check(_with(closing="Thanks, Heron team."), state) == []


def test_check_language():
    assert _check(_with(closing="期待您的回复。")) == ["the required language is en; the text must not contain Chinese, Japanese or Korean"]
    assert _check(GOOD, language="ja") == ["the required language is ja, but the text has no kana"]


def test_retry_then_ok():
    leak = _with(closing="Tooling is around 17000.")
    client = FakeClient(leak, GOOD)
    assert reply_draft.reply_draft(client, _state(), "en", "", CONFIG, None)["subject"] == GOOD["subject"]
    assert len(client.calls) == 2
    assert "- numbers that are not in the material: ['17000']" in client.calls[1]["messages"][-1]["content"]


def test_fails_twice_returns_none():
    leak = _with(closing="Tooling is around 17000.")
    client = FakeClient(leak, leak)
    assert reply_draft.reply_draft(client, _state(), "en", "", CONFIG, None) is None and len(client.calls) == 2


def test_llm_error_returns_none():
    assert reply_draft.reply_draft(FakeClient(Reply(error=RuntimeError("timeout"))), _state(), "en", "", CONFIG, None) is None


def test_edit_lines_cases():
    original = ("Thank you for your inquiry. We prepared two options.\n\nWe'll confirm the tooling cost.\n\n"
                "Could you tell us:\n1. How many units?\n2. Which color?\n3. Any packaging needs?\n\nBest regards.")
    edited = ("Thank you very much for your inquiry. We prepared two options.\n\nWe'll confirm the tooling cost.\n\n"
              "Could you tell us:\n1. Which color?\n2. Any packaging needs?\n\nSee you at CES.\n\nBest regards.")
    previous = {"subject": "Quote for the watch", "body": edited, "original_subject": "Quote for your tracker", "original_body": original, "seeded": False}
    assert reply_draft._edit_lines(previous) == [
        "- subject changed: 'Quote for your tracker' became 'Quote for the watch'",
        "- e0 changed: 'Thank you for your inquiry.' became 'Thank you very much for your inquiry.'",
        "- deleted: 'How many units?'",
        "- e1 added: 'See you at CES.'",
    ]
    assert reply_draft._sales_sentences(previous) == ["Thank you very much for your inquiry.", "See you at CES."]
    previous = {"subject": "S", "body": "Hi.\n\nWe will be at CES in Las Vegas.", "original_subject": "S",
                "original_body": "Hi.\n\n1. Any packaging needs?", "seeded": False}
    assert reply_draft._edit_lines(previous) == ["- deleted: 'Any packaging needs?'", "- e0 added: 'We will be at CES in Las Vegas.'"]
    previous = {"subject": "S", "body": "One line now.\n\nBye.", "original_subject": "S", "original_body": "First.\nSecond.\n\nBye.", "seeded": False}
    assert reply_draft._edit_lines(previous) == ["- deleted: 'First.'", "- deleted: 'Second.'", "- e0 added: 'One line now.'"]
    same = {"subject": "S ", "body": "First. \n\n\nBye.", "original_subject": "S", "original_body": "First.\n\nBye.", "seeded": False}
    assert reply_draft._edit_lines(same) == [] and reply_draft._sales_sentences(same) == []
    assert "what you wrote last time):\n(no differences found)\n\n" in reply_draft._revision_text(same, "")


def test_rewrite_puts_back_lost_edits(capsys):
    original = reply_draft.reply_draft(FakeClient(GOOD), _state(), "en", "", CONFIG, None)
    mine = "Looking forward to your reply, Alex."
    booth = "We'll be at CES, come say hi."
    edited = original["body"].replace("We look forward to your feedback.", booth + "\n\n" + mine)
    previous = {"subject": original["subject"], "body": edited, "original_subject": original["subject"], "original_body": original["body"], "seeded": False}
    both = {"sales_edits": _kinds("text", "text")}
    first = {**GOOD, **both}
    kept = {**_with(closing=booth + " " + mine), **both}
    assert reply_draft._sales_sentences(previous) == [booth, mine]
    assert reply_draft._lost_edits(edited, [booth, mine]) == []
    assert reply_draft._lost_edits(original["body"], [booth, mine]) == [booth, mine]

    client = FakeClient(kept)
    draft = reply_draft.reply_draft(client, _state(), "en", "", CONFIG, previous)
    assert len(client.calls) == 1 and draft["note"]["lost_edits"] == [] and draft["body"].endswith(booth + " " + mine)

    client = FakeClient(first, kept)
    draft = reply_draft.reply_draft(client, _state(), "en", "", CONFIG, previous)
    assert len(client.calls) == 2 and draft["note"]["lost_edits"] == [] and draft["body"].endswith(booth + " " + mine)
    assert client.calls[1]["messages"][-1]["content"] == (
        "These sentences the salesperson wrote for the customer are missing from your draft or were changed. Put them back into the matching block word for word:\n"
        "- 'We'll be at CES, come say hi.'\n- 'Looking forward to your reply, Alex.'\nLeave everything else as you just wrote it.")

    client = FakeClient(first, {**_with(closing=booth), **both})
    draft = reply_draft.reply_draft(client, _state(), "en", "", CONFIG, previous)
    assert len(client.calls) == 2 and draft["note"]["lost_edits"] == [mine] and draft["body"].endswith(booth)

    for second in ({**_with(closing="Tooling is US$17,000."), **both}, Reply(error=RuntimeError("timeout"))):
        client = FakeClient(first, second)
        draft = reply_draft.reply_draft(client, _state(), "en", "", CONFIG, previous)
        assert len(client.calls) == 2 and draft["note"]["lost_edits"] == [booth, mine]
        assert draft["body"] == original["body"]

    client = FakeClient({**_with(subject=" "), **both}, first)
    draft = reply_draft.reply_draft(client, _state(), "en", "", CONFIG, previous)
    assert len(client.calls) == 2 and draft["note"]["lost_edits"] == [booth, mine]

    assert reply_draft._lost_edits(original["body"], ["Tooling is US$17,000."]) == []


def test_rewrite_inline_instructions():
    original = reply_draft.reply_draft(FakeClient(GOOD), _state(), "en", "", CONFIG, None)
    comment = "我觉得这句话可以更热情一点。"
    mine = "Talk soon, Alex."
    edited = original["body"].replace("is waterproof.", "is waterproof. " + comment)
    edited = edited.replace("We look forward to your feedback.", mine)
    previous = {"subject": original["subject"], "body": edited, "original_subject": original["subject"], "original_body": original["body"], "seeded": False}
    assert reply_draft._sales_sentences(previous) == [comment, mine]
    split = reply_draft._split_sales_sentences
    assert split([comment, mine], _kinds("instruction", "text"), "en") == ([mine], [comment])
    assert split([comment, mine], _kinds("text", "text"), "en") == ([mine], [comment])
    assert split([comment, mine], _kinds("text", "instruction"), "zh") == ([comment], [mine])

    warm = _with(answers=[{"id": "a0", "reply": "Yes, absolutely! The NW-PT30 is waterproof."}], closing=mine)
    client = FakeClient({**warm, "sales_edits": _kinds("instruction", "text")})
    draft = reply_draft.reply_draft(client, _state(), "en", "", CONFIG, previous)
    assert len(client.calls) == 1 and comment not in draft["body"] and draft["body"].endswith(mine)
    assert draft["note"]["taken_as_instructions"] == [comment] and draft["note"]["lost_edits"] == []
    props = client.calls[0]["response_format"]["json_schema"]["schema"]["properties"]
    assert list(props)[0] == "sales_edits" and props["sales_edits"]["required"] == ["e0", "e1"]
    assert props["sales_edits"]["properties"]["e0"]["required"] == ["kind", "plan"]
    assert props["sales_edits"]["properties"]["e0"]["properties"]["kind"]["enum"] == ["text", "instruction"]
    assert reply_draft._sentences("Thanks for the brief.我觉得这句可以更热情。It costs US$1.50 each.") == [
        "Thanks for the brief.", "我觉得这句可以更热情。", "It costs US$1.50 each."]
    assert reply_draft.SALES_EDIT_KINDS in client.calls[0]["messages"][2]["content"]

    client = FakeClient({**GOOD, "sales_edits": _kinds("instruction", "instruction")})
    draft = reply_draft.reply_draft(client, _state(), "en", "", CONFIG, previous)
    assert len(client.calls) == 1 and draft["note"]["taken_as_instructions"] == [comment, mine] and draft["note"]["lost_edits"] == []


def test_first_draft_from_seed():
    seed = {"subject": "", "body": "Talk soon, Alex.\n先感谢他们上周来展位", "original_subject": "", "original_body": "", "seeded": True}
    assert reply_draft._sales_sentences(seed) == ["Talk soon, Alex.", "先感谢他们上周来展位"]
    good = {**_with(opening="Thank you for visiting our booth last week.", closing="Talk soon, Alex."),
            "sales_edits": _kinds("text", "instruction")}
    client = FakeClient(good)
    draft = reply_draft.reply_draft(client, _state(), "en", "写短一点", CONFIG, seed)
    revise = client.calls[0]["messages"][2]["content"]
    assert revise == (
        "The salesperson wrote a seed draft for this email first (possibly half an email, possibly a few bullet points):\nSubject: (none)\nBody:\n"
        "Talk soon, Alex.\n先感谢他们上周来展位\n\n"
        "Each sentence the salesperson wrote:\n- e0 added: 'Talk soon, Alex.'\n- e1 added: '先感谢他们上周来展位'\n\n"
        + reply_draft.SEED_KINDS + "\n" + reply_draft.SEED_HOW)
    assert "\nSalesperson's requests for this email: 写短一点\n" in client.calls[0]["messages"][1]["content"]
    props = client.calls[0]["response_format"]["json_schema"]["schema"]["properties"]
    assert list(props)[:2] == ["sales_edits", "subject"] and "revision_plan" not in props
    assert draft["body"].endswith("Talk soon, Alex.") and "先感谢" not in draft["body"]
    assert draft["note"]["taken_as_instructions"] == ["先感谢他们上周来展位"] and draft["note"]["lost_edits"] == []
    assert draft["note"]["seed"] == {"subject": "", "body": "Talk soon, Alex.\n先感谢他们上周来展位"}
    titled = {**seed, "subject": "Quote for Alex"}
    assert reply_draft._edit_lines(titled)[0] == "- subject set by the salesperson, use as is: 'Quote for Alex'"
    assert "\nSubject: Quote for Alex\n" in reply_draft._revision_text(titled, "")


def test_rewrite_from_edited_previous():
    previous = {"subject": "Quote for your pet tracker", "body": "Thanks for reaching out.\n\nWe'll be at booth 3021 at CES.",
                "original_subject": "Quote for your pet tracker", "original_body": "Thank you for your inquiry.", "seeded": False}
    edited_good = {**GOOD, "sales_edits": _kinds("text", "text")}
    client = FakeClient(edited_good)
    reply_draft.reply_draft(client, _state(), "en", " 写短一点 ", CONFIG, previous)
    system, user, revise = (m["content"] for m in client.calls[0]["messages"])
    assert [m["role"] for m in client.calls[0]["messages"]] == ["system", "user", "user"]
    assert revise == (
        "This is a rewrite. Below is the previous draft, edited by hand by the salesperson on top of what you wrote last time:\nSubject: Quote for your pet tracker\nBody:\n"
        "Thanks for reaching out.\n\nWe'll be at booth 3021 at CES.\n\n"
        "What the salesperson changed (line-by-line diff against what you wrote last time):\n"
        "- deleted: 'Thank you for your inquiry.'\n- e0 added: 'Thanks for reaching out.'\n- e1 added: 'We'll be at booth 3021 at CES.'\n\n"
        "The salesperson's revision request for this rewrite, after reading the previous draft:\n写短一点\n\n" + reply_draft.SALES_EDIT_KINDS + "\n" + reply_draft.REVISE_WITH_REQUEST
        + "\n" + reply_draft.REVISE_ALWAYS + "\n" + reply_draft.REVISE_PLAN)
    props = client.calls[0]["response_format"]["json_schema"]["schema"]["properties"]
    assert list(props)[:3] == ["sales_edits", "revision_plan", "subject"]
    assert props["revision_plan"]["required"] == ["opening", "answers", "confirm_later", "asks", "optional_asks", "closing"]
    plan = {k: "缩成一句" for k in reply_draft.PLAN_BLOCKS}
    draft = reply_draft.reply_draft(FakeClient({"revision_plan": plan, **edited_good}), _state(), "en", "写短一点", CONFIG, previous)
    assert "缩成一句" not in draft["body"] and "revision_plan" not in draft["note"]
    client = FakeClient(edited_good)
    reply_draft.reply_draft(client, _state(), "en", "", CONFIG, previous)
    revise = client.calls[0]["messages"][2]["content"]
    assert "revision request for this rewrite" not in revise
    assert revise.endswith("\n\n" + reply_draft.SALES_EDIT_KINDS + "\n" + reply_draft.REVISE_KEEP + "\n" + reply_draft.REVISE_ALWAYS)
    assert "revision_plan" not in client.calls[0]["response_format"]["json_schema"]["schema"]["properties"]
    client = FakeClient(GOOD)
    reply_draft.reply_draft(client, _state(), "en", " 写短一点 ", CONFIG, None)
    assert [m["content"] for m in client.calls[0]["messages"]] == [system, user] and system == reply_draft.DRAFT_PROMPT
    assert "revision_plan" not in client.calls[0]["response_format"]["json_schema"]["schema"]["properties"]
    assert "previous draft" not in user and user.endswith("\nSalesperson's requests for this email: 写短一点\n\nWrite in this language: English (language code en)")
    kept = _with(closing="We'll be at booth 3021 at CES, as Heron did last year.")
    assert _check(kept) == ["numbers that are not in the material: ['3021']", "names of internal sources appear: ['Heron']"]
    assert _check(kept, previous_text="We'll be at booth 3021 at CES, as Heron did last year.") == []
    assert _check(_with(closing="Valid for 45 days."), previous_text="booth 3021") == ["numbers that are not in the material: ['45']"]
    assert _check(_with(closing="Tooling is US$17,000."), previous_text="Tooling is US$17,000.") == [
        "a price or currency appears; prices follow in a formal quote once engineers confirm and must not appear in the draft"]


def _kinds(*kinds):
    return {f"e{i}": {"kind": k, "plan": "照它说的改前面那句" if k == "instruction" else ""} for i, k in enumerate(kinds)}


def _before_quote(**over):
    gaps = compute_gaps(ARCHETYPES["gps_tracker"], ANSWERS)
    return _state(**{"quote": None, "quoted_archetype_key": None, "quoted_answers": None, "gaps": gaps, **over})


def test_stage_before_quote():
    asking = _before_quote()
    view = reply_draft._view_before_quote(asking)
    assert view["options"] == [] and {"key": "packaging", "criticality": "optional"} in view["gaps"]
    assert reply_draft._stage_line(asking) == "no quote yet; we are learning the customer's requirements"
    assert reply_draft.asked_keys(asking, view) == (["base_route", "quantity"], ["packaging"])

    product = _before_quote(archetype_key=None, gaps=None)
    assert reply_draft._view_before_quote(product) == {"options": [], "gaps": []}
    assert reply_draft._stage_line(product) == "no quote yet; we do not know what product the customer wants"
    assert reply_draft.asked_keys(product, reply_draft._view_before_quote(product)) == (["product"], [])

    ended = _before_quote(intent="end")
    assert reply_draft._stage_line(ended) == "the customer said they will not proceed for now"
    assert reply_draft.asked_keys(ended, reply_draft._view_before_quote(ended)) == ([], [])


def test_does_not_ask_again_what_the_customer_said_they_do_not_have():
    declined = {**ANSWERS, "quantity": {"status": "unknown", "said_by": "customer"},
                "packaging": {"status": "unknown", "said_by": "customer"}}
    state = _state(quoted_answers=declined)
    view = quote_view(state["quote"], ARCHETYPES["gps_tracker"], declined, CATALOG, RULES, "zh")
    assert reply_draft.declined_keys(state, view) == ["quantity", "packaging"]
    assert reply_draft.asked_keys(state, view) == (["base_route"], [])
    asking = _before_quote(answers=declined, gaps=compute_gaps(ARCHETYPES["gps_tracker"], declined))
    before = reply_draft._view_before_quote(asking)
    assert reply_draft.declined_keys(asking, before) == ["quantity", "packaging"]
    assert reply_draft.asked_keys(asking, before) == (["base_route"], [])
    assert reply_draft.declined_keys(_state(), _view()) == []
    assert reply_draft.asked_keys(_state(), _view()) == (["base_route", "quantity"], ["packaging"])
    UNKNOWN_LINES = ["- quantity: Quantity", "  Assumed for now: 500 ~ 5,000 台", "- packaging: Packaging requirements", "  Assumed for now: none"]
    assert reply_draft._unknown_lines(ARCHETYPES["gps_tracker"], view, ["quantity", "packaging"]) == UNKNOWN_LINES
    assert reply_draft._unknown_lines(ARCHETYPES["gps_tracker"], before, ["quantity", "packaging"]) == UNKNOWN_LINES
    notes = [{"key": "quantity", "note": "You mentioned the volume isn't fixed yet; let us know once it is."},
             {"key": "packaging", "note": "You also mentioned packaging is undecided; tell us when you have a plan."}]
    good = _with(asks=[GOOD["asks"][0]], optional_intro="", optional_asks=[], customer_unknown=notes)
    client = FakeClient(good)
    draft = reply_draft.reply_draft(client, state, "en", "", CONFIG, None)
    assert "1. Would you like white label" in draft["body"] and "Roughly how many units" not in draft["body"]
    paragraph = "You mentioned the volume isn't fixed yet; let us know once it is.\nYou also mentioned packaging is undecided; tell us when you have a plan."
    assert f"\n\n{paragraph}\n\nYes, the NW-PT30" in draft["body"]
    assert (draft["note"]["asks"], draft["note"]["optional_asks"], draft["note"]["customer_unknown"]) == (["Starting point"], [], ["Quantity", "Packaging requirements"])
    material = client.calls[0]["messages"][1]["content"]
    assert reply_draft.UNKNOWN_HEADING + "\n" + "\n".join(UNKNOWN_LINES) in material
    questions = reply_draft.customer_questions(state)
    missing = reply_draft._check_draft(_with(asks=[GOOD["asks"][0]], optional_intro="", optional_asks=[]), MESSAGES, view, [], *questions,
                                       ["base_route"], [], ["quantity", "packaging"], SCOPE, False, "en", "")
    assert missing == ["keys of customer_unknown must be exactly ['quantity', 'packaging'] in this order, got []"]
    blank = _with(asks=[GOOD["asks"][0]], optional_intro="", optional_asks=[], customer_unknown=[notes[0], {"key": "packaging", "note": " "}])
    assert reply_draft._check_draft(blank, MESSAGES, view, [], *questions, ["base_route"], [], ["quantity", "packaging"], SCOPE, False, "en",
                                    "") == [
        "note of packaging in customer_unknown is empty"]
    asked = _with(**NO_SCOPE, opening="Thank you for your inquiry.", asks=[GOOD["asks"][0]], optional_intro="", optional_asks=[], customer_unknown=notes)
    body = reply_draft.reply_draft(FakeClient(asked), asking, "en", "", CONFIG, None)["body"]
    assert body.endswith(f"\n\n{paragraph}\n\nWe look forward to your feedback.")
    plain = FakeClient(GOOD)
    reply_draft.reply_draft(plain, _state(), "en", "", CONFIG, None)
    assert reply_draft.UNKNOWN_HEADING + "\nnone\n" in plain.calls[0]["messages"][1]["content"]
    ended = _with(asks=[], asks_intro="", optional_asks=[], optional_intro="", **NO_SCOPE)
    assert reply_draft.reply_draft(FakeClient(ended), _state(quoted_answers=declined, intent="end"), "en", "", CONFIG, None)["note"][
        "customer_unknown"] == []


def test_no_mention_of_an_attachment():
    leak = _with(closing="Please review the attached quotation and let us know if you have any questions.")
    client = FakeClient(leak, GOOD)
    draft = reply_draft.reply_draft(client, _state(), "en", "", CONFIG, None)
    assert len(client.calls) == 2 and "attached" not in draft["body"]
    assert "do not refer to an attachment (found 'review the attached')" in client.calls[1]["messages"][-1]["content"]
    assert "attached quotation" in reply_draft.reply_draft(FakeClient(leak, leak), _state(), "en", "", CONFIG, None)["body"]
    client = FakeClient(leak)
    assert reply_draft.reply_draft(client, _state(), "en", "提一下附件里的规格书", CONFIG, None) is not None and len(client.calls) == 1
    for text in ("请查看附件", "見積書を添付いたします", "첨부 파일을 확인해 주세요", "Veuillez trouver ci-joint le devis", "see the enclosed file",
                 "Please find attached our offer"):
        assert reply_draft.ATTACHMENT.search(text), text
    for text in ("a tag that attaches to the collar", "attachable to a bike frame", "clip-on or attached to a backpack",
                 "collar tag, key fob, card, or bike attachment"):
        assert not reply_draft.ATTACHMENT.search(text), text


def test_states_the_scope_the_quote_is_based_on():
    tracker = ARCHETYPES["gps_tracker"]
    assert reply_draft.scope_keys_of(tracker, ANSWERS) == SCOPE
    full = {**ANSWERS, "base_route": _a("new_design"), "industrial_design_owner": _a("customer_design"),
            "certifications": _a(["fcc", "ce_red"]), "target_markets": {"status": "unknown"}}
    keys = reply_draft.scope_keys_of(tracker, full)
    assert keys == ["base_route", "stage", "firmware_owner", "software_owner", "industrial_design_owner", "certification_owner",
                    "certifications"]
    lines = reply_draft._scope_lines(tracker, full, keys)
    assert lines[0] == "- base_route: Starting point = New design"
    assert lines[2] == "- firmware_owner: Who does the device firmware = The customer writes the firmware; we only flash it and run production tests"
    assert lines[3] == "- software_owner: Who does the software outside the device (phone app, backend, cloud) = The customer does it"
    assert lines[4].startswith("- industrial_design_owner: Who does the industrial design (ID) = The customer does it")
    client = FakeClient(GOOD)
    reply_draft.reply_draft(client, _state(), "en", "", CONFIG, None)
    assert reply_draft.SCOPE_HEADING + "\n- stage: How far this round goes = Mass production\n" in client.calls[0]["messages"][1]["content"]
    assert _check(_with(scope=GOOD["scope"][1:])) == [f"keys of scope must be exactly {SCOPE} in this order, got {SCOPE[1:]}"]
    assert _check(_with(scope_intro=" ")) == ["scope_intro is empty"]
    assert _check(_with(scope=[{"key": "stage", "note": " "}, *GOOD["scope"][1:]])) == ["note of stage in scope is empty"]
    priced = _with(scope=[{"key": "stage", "note": "Mass production at US$60 per unit"}, *GOOD["scope"][1:]])
    assert any("a price or currency" in p for p in _check(priced))
    ended = FakeClient(_with(asks=[], asks_intro="", optional_asks=[], optional_intro="", **NO_SCOPE))
    draft = reply_draft.reply_draft(ended, _state(intent="end"), "en", "", CONFIG, None)
    assert draft["note"]["scope"] == [] and reply_draft.SCOPE_HEADING + "\nnone" in ended.calls[0]["messages"][1]["content"]
    assert "based on the following understanding" not in draft["body"]


def test_writes_draft_while_asking_requirements():
    good = _with(**NO_SCOPE, opening="Thank you for your inquiry. To prepare options and a quote, we'd like to understand a few points first.")
    client = FakeClient(good)
    draft = reply_draft.reply_draft(client, _before_quote(), "en", "", CONFIG, None)
    assert draft["body"] == (
        "Thank you for your inquiry. To prepare options and a quote, we'd like to understand a few points first.\n\n"
        "Yes, the NW-PT30 is waterproof.\n\n"
        "We'll confirm the tooling cost with our engineers and get back to you.\n\n"
        "To make the quote more accurate, could you tell us:\n"
        "1. Would you like white label, a minor change, a major change, or a new design?\n"
        "2. Roughly how many units do you need?\n\n"
        "If it's convenient, these would also help, but feel free to skip them:\n"
        "3. Do you need custom packaging?\n\n"
        "We look forward to your feedback."
    )
    user = client.calls[0]["messages"][1]["content"]
    assert "Drafted options: none yet (still learning the customer's requirements, no quote issued)" in user and "How prices are listed: this email lists no prices" in user
    assert "Information to ask the customer:\n- base_route: " in user and "Information that is optional:\n- packaging: " in user
    assert "Current stage: no quote yet; we are learning the customer's requirements" in user


def test_writes_draft_while_asking_product():
    good = _with(
        **NO_SCOPE,
        opening="Thank you for reaching out.",
        asks=[{"key": "product", "question": "Could you tell us what kind of product you would like to build?"}],
        optional_intro="",
        optional_asks=[],
    )
    client = FakeClient(good)
    draft = reply_draft.reply_draft(client, _before_quote(archetype_key=None, gaps=None), "en", "", CONFIG, None)
    assert "1. Could you tell us what kind of product you would like to build?" in draft["body"]
    assert "Option" not in draft["body"] and "US$" not in draft["body"]
    user = client.calls[0]["messages"][1]["content"]
    assert "Information to ask the customer:\n- product: what product the customer wants (text)\n  Why we ask: " in user
    assert "Information that is optional:\nnone" in user and "Current stage: no quote yet; we do not know what product the customer wants" in user
    props = client.calls[0]["response_format"]["json_schema"]["schema"]["properties"]
    assert props["asks"]["items"]["properties"]["key"]["enum"] == ["product"]


def test_after_prices_block():
    plain = reply_draft.build_draft_schema(["a0"], [], ["quantity"], [], [], [], False, [], False)["schema"]
    assert "after_prices" not in plain["properties"]
    edited = reply_draft.build_draft_schema(["a0"], [], ["quantity"], [], [], [], False, ["e0"], False)["schema"]
    keys = list(edited["properties"])
    assert keys[keys.index("opening") + 1] == "after_prices" and "after_prices" in edited["required"]
    prices = "Option A · NW-PT30\n- 500 units: Total US$16,710\n\nThese are estimates."
    extra = "For the module option, the enclosure and assembly are arranged separately."
    body = reply_draft.assemble_body(_with(after_prices=f" {extra} "), prices)
    assert f"{prices}\n\n{extra}\n\n" in body
    assert reply_draft.assemble_body(_with(after_prices=" "), prices) == reply_draft.assemble_body(GOOD, prices)
    note = GOOD["price_words"]["estimate_note"]
    assert reply_draft.assemble_body(_with(after_prices=f"{note} {extra}"), prices) == body
    assert _check(_with(after_prices="The module adds USD cost.")) == ["a price or currency appears; prices follow in a formal quote once engineers confirm and must not appear in the draft"]
    assert _check(_with(after_prices="Assembly takes 97 days.")) == ["numbers that are not in the material: ['97']"]
    assert _check(_with(after_prices=extra)) == []


def test_option_lines_reference_only():
    view = _view()
    lines = reply_draft._option_lines(view)
    assert lines[1] == f"- A: {view['options'][0]['model']} ({view['options'][0]['model_name']})"
    view["options"][0] |= {"reference_only": True, "manual_reason": "全新开发不基于现有公版"}
    lines = reply_draft._option_lines(view)
    assert lines[1] == (f"- A: not based on an existing base model; the closest existing product is {view['options'][0]['model']} ({view['options'][0]['model_name']}), "
                        "for reference only, not the option itself")
    assert "the closest existing product is ...," in reply_draft.DRAFT_PROMPT


def test_components_note_block():
    archetype = ARCHETYPES["gps_tracker"]
    view = _view()
    assert reply_draft._component_lines(archetype, ANSWERS, view) == []
    view["options"][0] |= {"reference_only": True, "manual_reason": "x"}
    lines = reply_draft._component_lines(archetype, ANSWERS, view)
    assert lines == ["- Components the customer specified: STM32U5", f"- Existing products used as reference only: {view['options'][0]['model']}"]
    assert reply_draft._component_lines(archetype, {**ANSWERS, "key_components": {"status": "unknown"}}, view) == []

    schema = reply_draft.build_draft_schema(["a0"], [], ["quantity"], [], [], [], False, [], True)["schema"]
    assert "components_note" in schema["required"]

    questions = reply_draft.customer_questions(_state())
    keys, optional = reply_draft.asked_keys(_state(), view)
    note = "The STM32U5 you specified still needs an engineering review."

    def check(payload):
        return reply_draft._check_draft(payload, MESSAGES, view, lines, *questions, keys, optional, [], SCOPE, True, "en", "")

    assert check(_with(components_note=note)) == []
    assert check(_with(components_note=" ")) == ["components_note is empty"]
    body = reply_draft.assemble_body(_with(components_note=note), "Option A")
    assert body.split("\n\n")[:3] == [GOOD["opening"], "Option A", note]


def test_price_block_bundle():
    words = GOOD["price_words"]
    view = {"options": [{"key": k, "model": m, "reference_only": False, "scenarios": [_scenario(100, False, estimated=False)]}
                        for k, m in (("A", "NW-AT03"), ("B", "NW-AT05"), ("C", "NW-KW01"))],
            "bundle": {"groups": [["A", "B"], ["C"]], "same_quantity": True,
                       "scenarios": [{"quantities": [100, 100], "total": {"low": "19300.00", "high": "19700.00"}}]}}
    block = reply_draft.price_block(view, words, "en")
    assert ("Combined total (one item from each group): Option A / Option B + Option C\n- 100 units: US$19,300 – US$19,700\n\n"
            + words["bundle_quantity_note"]) in block
    view["bundle"] = {"groups": [["A", "B"], ["C"]], "same_quantity": False,
                      "scenarios": [{"quantities": [100, 50], "total": {"low": "16400.00", "high": "16800.00"}}]}
    block = reply_draft.price_block(view, words, "en")
    assert "- 100 + 50 units: US$16,400 – US$16,800" in block and words["bundle_quantity_note"] not in block
    view["bundle"]["scenarios"][0]["total"] = None
    assert "- 100 + 50 units: Pricing to follow after our engineers' review." in reply_draft.price_block(view, words, "en")
    view["bundle"] = None
    assert "Combined total" not in reply_draft.price_block(view, words, "en")
