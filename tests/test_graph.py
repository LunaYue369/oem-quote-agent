import copy
import datetime as dt
import json
import re
from dataclasses import replace
from decimal import Decimal

import pytest
from langgraph.types import Command

from intake.answers import ANSWERED, answer_state
from pricing.apply import PricingResult
from pricing.quote import OptionSpec, Quote, assemble_quote
from persistence import jsonable, messages_db, store
from quote_graph import analyze, feedback, fixed_text, knowledge, llm, named, nodes, options, phrase, pick, reply_draft
from quote_graph.graph import answer_first, build_graph, make_checkpointer, run_config
from quote_graph.quote_view import quote_view
from quote_graph.state import SAID_PREFIXES, SPEAKER_PREFIXES, initial_state, locate_questions, said_messages, whole_columns

AI_KINDS = [k for k in store.KINDS if k not in messages_db.CUSTOMER_KINDS]

MARKETS_SAID = {"target_markets": ["us", "eu"], "certification_owner": "acme"}

DECLINED = object()

SAYS = {
    "我们没有固定的目标价": {"target_unit_price": DECLINED},
    "目标价确实没有，先记待确认": {"target_unit_price": None},
    "我要做个定位手表\n500 台，认证要多久": {"quantity": 500},
    "白牌，直接量产\n固件我们自己的": {"base_route": "white_label", "stage": "mass_production", "firmware_owner": "customer_firmware", "software_owner": "customer_software", **MARKETS_SAID},
    "数量改成 800 台\n认证费怎么这么贵": {"quantity": 800},
    "我要做个定位手表": {},
    "再给一个不带蜂窝网络的方案": {},
    "再给一个不带蜂窝网络的方案，认证费怎么算的": {},
    "按 1000 台也算一下": {},
    "我要做个定位手表，白牌，直接量产，500 台，固件我们自己的，室内也要能找到": {
        "base_route": "white_label", "stage": "mass_production", "quantity": 500,
        "firmware_owner": "customer_firmware", "software_owner": "customer_software", "positioning": "gnss_wifi_lbs", **MARKETS_SAID,
    },
    "We want a tracking watch, white label, mass production, 500 units, our own firmware, indoor positioning too": {
        "base_route": "white_label", "stage": "mass_production", "quantity": 500,
        "firmware_owner": "customer_firmware", "software_owner": "customer_software", "positioning": "gnss_wifi_lbs", **MARKETS_SAID,
    },
    "用 NW-CAM03_WIFI 做个定位手表，白牌，直接量产，500 台，固件我们自己的，室内也要能找到": {
        "base_route": "white_label", "stage": "mass_production", "quantity": 500,
        "firmware_owner": "customer_firmware", "software_owner": "customer_software", "positioning": "gnss_wifi_lbs", **MARKETS_SAID,
    },
    "就用 pt30 做个定位手表，白牌，直接量产，500 台，固件我们自己的，室内也要能找到": {
        "base_route": "white_label", "stage": "mass_production", "quantity": 500,
        "firmware_owner": "customer_firmware", "software_owner": "customer_software", "positioning": "gnss_wifi_lbs", **MARKETS_SAID,
    },
    "我要做个定位手表，白牌，直接量产，数量还不确定，固件我们自己的": {
        "base_route": "white_label", "stage": "mass_production", "quantity": None,
        "firmware_owner": "customer_firmware", "software_owner": "customer_software", **MARKETS_SAID,
    },
    "白牌，直接量产，500 台": {"base_route": "white_label", "stage": "mass_production", "quantity": 500},
    "我要做个定位手表，白牌，直接量产，500 台，固件我们自己的": {
        "base_route": "white_label", "stage": "mass_production", "quantity": 500, "firmware_owner": "customer_firmware", "software_owner": "customer_software",
    },
    "卖美国，认证我们自己办": {"target_markets": ["us"], "certification_owner": "customer"},
    "固件我们自己的": {"firmware_owner": "customer_firmware", "software_owner": "customer_software", **MARKETS_SAID},
    "不清楚": {},
    "": {},
    "照我们自己的规格做个定位手表，指定 Quectel 模组，500 台": {"base_route": "major_change", "quantity": 500},
    "在 pt30 的基础上重新设计一款定位手表，500 台": {"base_route": "major_change", "quantity": 500},
    "大改": {"base_route": "major_change"},
    "白牌的定位手表": {"base_route": "white_label"},
    "还是大改吧": {"base_route": "major_change"},
    "数量改成 800 台": {"quantity": 800},
    "ID 交给第三方，只报结构": {},
    "我们目标单价 50 美元": {"target_unit_price": "50 美元"},
    "目标单价改成 40 美元": {"target_unit_price": "40 美元"},
    "数量改成 800 台，认证费怎么这么贵": {"quantity": 800},
    "数量改成 800 台，单价打个九折": {"quantity": 800},
    "模具费按 8000 报": {},
    "能不能赶上三月中旬我们答不了，转工程师": {},
    "白牌，直接量产，500 台\n能不能赶上三月中旬我们答不了，转工程师": {"base_route": "white_label", "stage": "mass_production", "quantity": 500},
    "白牌，直接量产，500 台\n单价给他打个九折": {"base_route": "white_label", "stage": "mass_production", "quantity": 500},
    "数量改成 900 台": {"quantity": 900},
    "要 LTE-M": {"connectivity": "lte_m"},
    "其实要空气检测仪": {},
    "你好，想问问价格": {},
    "嗯": {},
    "500": {},
    "室内也要能找到，先做 500 台": {"positioning": "gnss_wifi_lbs", "quantity": 500},
    "你们能做智能手表吗": {"product_description": "智能手表"},
    "其实是定位手表": {},
    "白牌，直接量产": {"base_route": "white_label", "stage": "mass_production"},
    "剩下的你们看着办": {},
    "500 台，剩下的你们看着办": {"quantity": 500},
    "你们推荐吧": {},
    "算了，不需要了": {},
    "定位器就要 pt30，不贴牌直接用，500 台": {"base_route": "as_is", "quantity": 500},
    "不贴牌直接用，500 台": {"base_route": "as_is", "quantity": 500},
    "NW-CAM03_WIFI 原样买，500 台": {"base_route": "as_is", "quantity": 500},
    "你们都做哪些产品": {},
    "PT30 支持 LTE-M 吗": {},
    "NW-AQ10 能测甲醛吗": {},
    "500 台，认证要多久": {"quantity": 500},
    "我要做个定位手表，认证要多久": {},
    "白牌，直接量产，500 台，最快几周能交": {"base_route": "white_label", "stage": "mass_production", "quantity": 500},
    "算了，不需要了，交期多久": {},
    "我要做个定位手表，白牌，直接量产，500 台，固件我们自己的，室内也要能找到，认证要多久": {
        "base_route": "white_label", "stage": "mass_production", "quantity": 500,
        "firmware_owner": "customer_firmware", "software_owner": "customer_software", "positioning": "gnss_wifi_lbs", **MARKETS_SAID,
    },
}

INTENTS = {
    "剩下的你们看着办": "skip_rest",
    "500 台，剩下的你们看着办": "skip_rest",
    "你们推荐吧": "skip_rest",
    "算了，不需要了": "end",
    "算了，不需要了，交期多久": "end",
}

QUESTIONS = {
    "我要做个定位手表\n500 台，认证要多久": "认证要多久",
    "数量改成 800 台\n认证费怎么这么贵": "认证费怎么这么贵",
    "你们都做哪些产品": "你们都做哪些产品",
    "PT30 支持 LTE-M 吗": "PT30 支持 LTE-M 吗",
    "NW-AQ10 能测甲醛吗": "NW-AQ10 能测甲醛吗",
    "500 台，认证要多久": "认证要多久",
    "我要做个定位手表，认证要多久": "认证要多久",
    "白牌，直接量产，500 台，最快几周能交": "最快几周能交",
    "我要做个定位手表，白牌，直接量产，500 台，固件我们自己的，室内也要能找到，认证要多久": "认证要多久",
    "算了，不需要了，交期多久": "交期多久",
    "数量改成 800 台，认证费怎么这么贵": "认证费怎么这么贵",
}

PICK_PRICE_CHANGES = {
    "模具费按 8000 报": "模具费按 8000 报",
    "白牌，直接量产，500 台\n单价给他打个九折": "单价给他打个九折",
    "数量改成 800 台，单价打个九折": "单价打个九折",
}

PICK_ENGINEER_REQUESTS = {
    "白牌，直接量产，500 台\n能不能赶上三月中旬我们答不了，转工程师": "能不能赶上三月中旬我们答不了，转工程师",
}

QUESTION_HANDOFF = {"最快几周能交"}

FEEDBACK = {
    "数量改成 800 台\n认证费怎么这么贵": "revise",
    "认证费为什么要这么多": "clarify",
    "How long is the lead time?": "clarify",
    "数量改成 800 台": "revise",
    "ID 交给第三方，只报结构": "revise",
    "我们目标单价 50 美元": "revise",
    "目标单价改成 40 美元": "revise",
    "数量改成 900 台": "revise",
    "要 LTE-M": "revise",
    "其实要空气检测仪": "revise",
    "再给一个不带蜂窝网络的方案": "revise",
    "就按 A 吧": "accept",
    "算了，不需要了": "end",
    "数量改成 800 台，认证费怎么这么贵": "revise",
    "再给一个不带蜂窝网络的方案，认证费怎么算的": "revise",
    "模具费按 8000 报": "clarify",
    "能不能赶上三月中旬我们答不了，转工程师": "clarify",
    "认证费怎么这么贵\n模具费按 8000 报": "clarify",
    "数量改成 800 台，单价打个九折": "revise",
    "就按 A 吧，交期多久": "accept",
    "算了，不需要了，交期多久": "end",
    "就按 B 吧": "accept",
    "可以，下单": "accept",
    "都行，下单吧": "accept",
    "可以，下单，交期多久": "accept",
}

FEEDBACK_OPTIONS = {
    "就按 A 吧": ["A"],
    "就按 A 吧，交期多久": ["A"],
    "就按 B 吧": ["B"],
}

FEEDBACK_QUESTIONS = {
    "数量改成 800 台\n认证费怎么这么贵": "认证费怎么这么贵",
    "数量改成 800 台，认证费怎么这么贵": "认证费怎么这么贵",
    "再给一个不带蜂窝网络的方案，认证费怎么算的": "认证费怎么算的",
    "就按 A 吧，交期多久": "交期多久",
    "算了，不需要了，交期多久": "交期多久",
    "可以，下单，交期多久": "交期多久",
    "认证费怎么这么贵\n模具费按 8000 报": "认证费怎么这么贵",
}

FEEDBACK_ENGINEER_REQUESTS = {
    "能不能赶上三月中旬我们答不了，转工程师": "能不能赶上三月中旬我们答不了，转工程师",
}

FEEDBACK_PRICE_CHANGES = {
    "模具费按 8000 报": "模具费按 8000 报",
    "认证费怎么这么贵\n模具费按 8000 报": "模具费按 8000 报",
    "数量改成 800 台，单价打个九折": "单价打个九折",
}

CLIENT = object()

PROJECT = "p-001"


def _plain(message):
    lines = message.split("\n")
    for p in SAID_PREFIXES.values():
        lines = [line.removeprefix(p) for line in lines]
    return "\n".join(lines)

def _says(message):
    if message in SAYS:
        return SAYS[message]
    lines = message.split("\n")
    merged, i = {}, 0
    while i < len(lines):
        pair = "\n".join(lines[i : i + 2])
        if i + 1 < len(lines) and pair in SAYS:
            merged.update(SAYS[pair])
            i += 2
        else:
            merged.update(SAYS[lines[i]])
            i += 1
    return merged


ONE_SHOT = "我要做个定位手表，白牌，直接量产，500 台，固件我们自己的，室内也要能找到"


class Fake:

    def __init__(self):
        self.pick_calls = []
        self.understand_calls = []
        self.understand_log = []
        self.asked_calls = []
        self.whole_calls = []
        self.in_question_calls = []
        self.generate_calls = 0
        self.persisted = []
        self.phrase_calls = []
        self.present = lambda messages, view, notice: None
        self.notices_seen = []
        self.example = lambda ask: None
        self.options = self._default_options
        self.specs_fallback = False
        self.feedback_views = []
        self.feedback_failed = False
        self.answer_calls = []
        self.revisions = []
        self.asked_again = []
        self.languages = []
        self.which_calls = 0
        self.present_delegated = []
        self.confirm_calls = []
        self.question_calls = []

    def pick_archetype(self, message, archetypes, current, mentions):
        self.pick_calls.append(current)
        intent = INTENTS.get(message, "continue")
        if "空气检测" in message:
            return "air_quality_monitor", intent
        if "定位" in message or "tracking" in message:
            return "gps_tracker", intent
        if "手表" in message:
            return "generic_hardware", intent
        if any(owner is None for _, _, owner in mentions):
            return "generic_hardware", intent
        return current, intent

    def extract_answers(self, message, archetype, answers):
        self.understand_calls.append(archetype["key"])
        self.understand_log.append((message, archetype["key"]))
        keys = {f["key"] for f in archetype["required_fields"]}
        return {
            k: ({"status": "unknown"} if v is None else {"status": "unknown", "said_by": "customer"} if v is DECLINED
                else {"status": "answered", "value": v})
            for k, v in _says(message).items()
            if k in keys
        }

    @staticmethod
    def _default_options(archetype, answers):
        free = lambda k: answer_state(answers, k) != ANSWERED  # noqa: E731
        if archetype["key"] == "generic_hardware":
            return [OptionSpec("A", None, {}, "不在现有公版范围内")]
        if archetype["key"] == "air_quality_monitor":
            return [OptionSpec("A", "NW-AQ10", {"system_composition": "single_unit"} if free("system_composition") else {}, "")]
        return [
            OptionSpec("A", "NW-PT30", {"base_route": "white_label"} if free("base_route") else {}, ""),
            OptionSpec("B", "NW-PT30C", {"base_route": "minor_change"} if free("base_route") else {}, ""),
        ]

    def generate_options(self, archetype, answers, catalog):
        self.generate_calls += 1
        assert catalog == knowledge.catalog()
        return self.options(archetype, answers), self.specs_fallback

    def classify_quote_feedback(self, message):
        plain = _plain(message)
        kind = FEEDBACK[plain]
        price = [FEEDBACK_PRICE_CHANGES[plain]] if plain in FEEDBACK_PRICE_CHANGES else []
        handed = [FEEDBACK_ENGINEER_REQUESTS[plain]] if plain in FEEDBACK_ENGINEER_REQUESTS else []
        if kind == "clarify" and not price and not handed:
            questions = whole_columns(message)
        else:
            questions = locate_questions([FEEDBACK_QUESTIONS[plain]] if plain in FEEDBACK_QUESTIONS else [], message)
        options = FEEDBACK_OPTIONS.get(plain, [])
        revising, option = kind == "revise", plain.startswith("再给一个")
        return {"kind": kind, "text": message, "questions": questions, "price_changes": locate_questions(price, message),
                "engineer_requests": locate_questions(handed, message),
                "requirement_changes": [plain] if revising and not option else [],
                "option_changes": [plain] if revising and option else [], "options": options, "failed": self.feedback_failed}

    def answer_after_quote(self, questions, changing):
        self.answer_calls.append(("；".join(q["text"] for q in questions), changing))
        return [{**q, "kind": "question", "answer": "认证费按每个目标市场收一次", "handoff": False} for q in questions]

    def persist(self, config, kind, payload):
        assert store.project_id(config) == PROJECT
        self.persisted.append((kind, payload))

    def install(self, monkeypatch):
        monkeypatch.setattr(llm, "build_llm_client", lambda: CLIENT)
        monkeypatch.setattr(
            pick,
            "read_archetype",
            lambda client, messages, message, archetypes, current, mentions, config: (
                self._check(client, messages, message, config, "pick")
                or self._check_mentions(message, mentions)
                or (*self.pick_archetype(_plain(message), archetypes, current, mentions),
                    [QUESTIONS[_plain(message)]] if _plain(message) in QUESTIONS else [],
                    [PICK_PRICE_CHANGES[_plain(message)]] if _plain(message) in PICK_PRICE_CHANGES else [],
                    [PICK_ENGINEER_REQUESTS[_plain(message)]] if _plain(message) in PICK_ENGINEER_REQUESTS else [],
                    _plain(message) if _plain(message) in INTENTS else "")
            ),
        )
        monkeypatch.setattr(
            analyze,
            "read_answers",
            lambda client, messages, message, whole, archetype, answers, asked, questions, today, config: (
                self._check(client, messages, message, config, "analyze")
                or self._check_today(today)
                or self._read_answers(_plain(message), whole, archetype, answers, asked, questions)
            ),
        )
        monkeypatch.setattr(
            options,
            "draft_options",
            lambda client, messages, message, archetype, answers, catalog, revision, language, config: (
                self._check(client, messages, message, config, "options")
                or self._log_revision(revision)
                or self.languages.append(("options", language))
                or self.generate_options(archetype, answers, catalog)
            ),
        )
        monkeypatch.setattr(
            feedback,
            "read_feedback",
            lambda client, messages, message, view, archetype, config: (
                self._check(client, messages, message, config, "feedback")
                or self._check_feedback_view(view, archetype)
                or self.classify_quote_feedback(message)
            ),
        )
        monkeypatch.setattr(
            phrase,
            "clarify_quote_feedback_questions",
            lambda client, messages, questions, view, archetype, rules, catalog, changing, language, config: (
                self._check_answer(client, messages, view, archetype, rules, catalog, config)
                or self.languages.append(("answer", language))
                or self.answer_after_quote(questions, changing)
            ),
        )
        monkeypatch.setattr(
            phrase,
            "answer_question",
            lambda client, messages, questions, archetypes, archetype_key, answers, catalog, rules, named_models, language, config: (
                self._check_question(client, messages, archetypes, catalog, rules, config)
                or self.languages.append(("question", language))
                or self._answer_question(questions, archetype_key, named_models)
            ),
        )
        monkeypatch.setattr(
            phrase,
            "ask_fields",
            lambda client, messages, archetype, keys, asked_again, notice, language, config: (
                self._check_phrase(client, config)
                or self.asked_again.append(asked_again)
                or self.notices_seen.append(notice)
                or self.languages.append(("ask_fields", language))
                or (self._phrase(keys, phrase.fields_fallback(archetype, keys, language)), self.example(keys))
            ),
        )
        monkeypatch.setattr(
            phrase,
            "ask_product",
            lambda client, messages, archetypes, language, config: (
                self._check_phrase(client, config)
                or self.languages.append((("ask_product", language)))
                or (self._phrase("product", phrase.product_fallback(archetypes, language)), self.example("product"))
            ),
        )
        monkeypatch.setattr(
            phrase,
            "say_goodbye",
            lambda client, messages, language, config: (
                self._check_phrase(client, config)
                or self.languages.append(("goodbye", language))
                or self._phrase("end", fixed_text.text("goodbye", language))
            ),
        )
        monkeypatch.setattr(
            phrase,
            "present_quote",
            lambda client, messages, view, notice, delegated, language, config: (
                self._check_present(client, config)
                or self.present_delegated.append(delegated)
                or self.notices_seen.append(notice)
                or self.languages.append(("present", language))
                or self.present(messages, view, notice)
            ),
        )
        monkeypatch.setattr(
            phrase,
            "ask_which_option",
            lambda client, messages, view, language, config: self._check_phrase(client, config) or self._which(view, language),
        )
        monkeypatch.setattr(
            phrase,
            "confirm_accept",
            lambda client, messages, view, keys, language, config: self._check_phrase(client, config) or self._confirm(view, keys, language),
        )
        monkeypatch.setattr(store, "persist", lambda *args: self.persist(*args))

    @staticmethod
    def _check_phrase(client, config):
        assert client is CLIENT
        assert config == llm.load_config("phrase")

    @staticmethod
    def _check_present(client, config):
        assert client is CLIENT
        assert config == llm.load_config("present")

    def _phrase(self, ask, text):
        self.phrase_calls.append(ask)
        return text

    @staticmethod
    def _check(client, messages, message, config, section):
        assert client is CLIENT
        lines = message.split("\n")
        assert said_messages(messages)[-len(lines):] == lines
        assert config == llm.load_config(section)

    @staticmethod
    def _check_answer(client, messages, view, archetype, rules, catalog, config):
        assert client is CLIENT
        assert config == llm.load_config("answer")
        assert messages[-1].startswith(tuple(SAID_PREFIXES.values()))
        assert view["archetype"]["key"] == archetype["key"]
        assert rules == knowledge.rules_file() and catalog == knowledge.catalog()

    @staticmethod
    def _check_question(client, messages, archetypes, catalog, rules, config):
        assert client is CLIENT
        assert config == llm.load_config("answer")
        assert messages[-1].startswith(tuple(SAID_PREFIXES.values()))
        assert archetypes == knowledge.archetypes()
        assert rules == knowledge.rules_file() and catalog == knowledge.catalog()

    def _answer_question(self, questions, archetype_key, named_models):
        self.question_calls.append(("；".join(q["text"] for q in questions), archetype_key, named_models))
        return [{**q, "kind": "question", "answer": f"回答：{q['text']}", "handoff": q["text"] in QUESTION_HANDOFF} for q in questions]

    def _which(self, view, language):
        self.which_calls += 1
        self.languages.append(("which", language))
        return phrase.which_option_fallback(view, language)

    def _confirm(self, view, keys, language):
        self.confirm_calls.append(keys)
        self.languages.append(("accept", language))
        return phrase.accept_fallback(view, keys, language)

    def _log_revision(self, revision):
        self.revisions.append(revision)

    def _check_feedback_view(self, view, archetype):
        self.feedback_views.append(view)
        assert view["archetype"]["key"] == archetype["key"]

    @staticmethod
    def _check_mentions(message, mentions):
        assert mentions == named.mentions(message)

    @staticmethod
    def _check_today(today):
        assert today == dt.date.today()

    def _read_answers(self, message, whole, archetype, answers, asked, questions):
        self.asked_calls.append(asked)
        self.in_question_calls.append("；".join(questions))
        self.whole_calls.append(whole)
        return self.extract_answers(message, archetype, answers)

    def kinds(self):
        return [k for k, _ in self.persisted]


class Run:

    def __init__(self, fake):
        self.fake = fake
        self.graph = build_graph(make_checkpointer())
        self.config = run_config(PROJECT)

    def start(self, customer, user=""):
        return self.graph.invoke(initial_state({"customer": customer, "user": user}), self.config)

    def answer(self, customer, user=""):
        return self.graph.invoke(Command(resume={"customer": customer, "user": user}), self.config)

    def feedback(self, customer, user=""):
        return self.graph.invoke(Command(resume={"customer": customer, "user": user}), self.config)

    def product(self, customer, user=""):
        return self.graph.invoke(Command(resume={"customer": customer, "user": user}), self.config)

    def state(self):
        return self.graph.get_state(self.config).values


def _waiting_for(result):
    interrupts = result.get("__interrupt__")
    if not interrupts:
        return None
    value = dict(interrupts[0].value)
    if value["kind"] in ("wait_gap_reply", "wait_product"):
        assert isinstance(value.pop("text"), str)
        example = value.pop("example")
        assert example is None or isinstance(example, str)
    if value["kind"] == "wait_quote_feedback":
        assert isinstance(value.pop("quote")["options"], list)
    return value


def _quantities(quote):
    return [s.quantity for s in quote.options[0].scenarios]


@pytest.fixture
def fake(monkeypatch):
    f = Fake()
    f.install(monkeypatch)
    return f


def test_one_message_gets_quote(fake):
    run = Run(fake)
    result = run.start(ONE_SHOT)
    assert _waiting_for(result) == {"kind": "wait_quote_feedback"}
    assert fake.pick_calls == [None]
    assert fake.understand_calls == ["gps_tracker"]
    assert fake.kinds() == ["first_message", "quote"]
    state = run.state()
    assert state["quote"].can_quote and state["quoted_archetype_key"] == "gps_tracker"
    assert state["pending_output"] is None


def test_markets_asked_before_quote(fake):
    first = "我要做个定位手表，白牌，直接量产，500 台，固件我们自己的"
    asked = {"kind": "wait_gap_reply", "keys": ["target_markets", "certification_owner", "form_factor"]}
    run = Run(fake)
    assert _waiting_for(run.start(first)) == asked
    assert _waiting_for(run.answer("卖美国，认证我们自己办")) == {"kind": "wait_quote_feedback"}
    state = run.state()
    assert state["answers"]["certification_owner"] == {"status": "answered", "value": "customer"}
    assert state["gap_asks_done"] == 1 and state["quote"].can_quote
    run = Run(fake)
    assert _waiting_for(run.start(first)) == asked
    assert _waiting_for(run.answer("不清楚")) == {"kind": "wait_quote_feedback"}
    state = run.state()
    unknown = {"status": "unknown"}
    assert state["answers"]["target_markets"] == state["answers"]["certification_owner"] == unknown
    assert "form_factor" not in state["answers"]
    assert state["gap_asks_done"] == 1 and state["quote"].can_quote


def test_ask_then_quote(fake):
    run = Run(fake)
    assert _waiting_for(run.start("我要做个定位手表")) == {"kind": "wait_gap_reply", "keys": ["base_route", "quantity", "timeline"]}
    assert _waiting_for(run.answer("白牌，直接量产，500 台")) == {
        "kind": "wait_gap_reply", "keys": ["firmware_owner", "software_owner", "target_markets"]
    }
    assert _waiting_for(run.answer("固件我们自己的")) == {"kind": "wait_quote_feedback"}
    assert fake.kinds() == [
        "first_message", "gap_ask", "gap_reply", "gap_ask", "gap_reply", "quote"
    ]
    assert [p for k, p in fake.persisted if k in ("first_message", "gap_reply")] == [
        {"seq": 1, "lines": [{"speaker": "customer", "text": "我要做个定位手表"}]},
        {"seq": 3, "lines": [{"speaker": "customer", "text": "白牌，直接量产，500 台"}], "round": 1},
        {"seq": 5, "lines": [{"speaker": "customer", "text": "固件我们自己的"}], "round": 2},
    ]
    assert fake.pick_calls == [None, "gps_tracker", "gps_tracker"]
    assert fake.understand_calls == ["gps_tracker"] * 3
    state = run.state()
    assert state["messages"][:5] == [
        "Customer: 我要做个定位手表",
        f"AI: {phrase.fields_fallback(knowledge.archetypes()["gps_tracker"], ["base_route", "quantity", "timeline"], "zh")}",
        "Customer: 白牌，直接量产，500 台",
        f"AI: {phrase.fields_fallback(knowledge.archetypes()["gps_tracker"], ["firmware_owner", "software_owner", "target_markets"], "zh")}",
        "Customer: 固件我们自己的",
    ]
    assert len(state["messages"]) == 6 and state["messages"][5].startswith("AI: 报价：A 方案 NW-PT30，500 台 $")
    assert fake.asked_calls == [
        [],
        ["base_route", "quantity", "timeline"],
        ["firmware_owner", "software_owner", "target_markets"],
    ]
    assert run.state()["gap_asks_done"] == 2


def test_each_field_asked_at_most_twice(fake):
    first = {"kind": "wait_gap_reply", "keys": ["base_route", "quantity", "timeline"]}
    again = {"kind": "wait_gap_reply", "keys": ["base_route", "timeline"]}
    second = {"kind": "wait_gap_reply", "keys": ["stage", "firmware_owner", "software_owner"]}
    unknown = {"status": "unknown"}
    run = Run(fake)
    assert _waiting_for(run.start("我要做个定位手表")) == first
    assert _waiting_for(run.answer("不清楚")) == again
    assert run.state()["answers"] == {"quantity": unknown}
    assert run.state()["gap_ask_counts"] == {"base_route": 2, "quantity": 1, "timeline": 2}
    assert _waiting_for(run.answer("不清楚")) == second
    assert run.state()["answers"] == {"base_route": unknown, "quantity": unknown, "timeline": unknown}
    assert _waiting_for(run.answer("不清楚")) == {"kind": "wait_quote_feedback"}
    state = run.state()
    assert state["gap_asks_done"] == 3 and state["quote"] is not None
    assert set(state["answers"]) == {"base_route", "quantity", "timeline", "stage", "firmware_owner", "software_owner"}
    assert fake.kinds()[:7] == ["first_message"] + ["gap_ask", "gap_reply"] * 3


def test_customer_declined_mark_survives_a_later_unknown(fake):
    run = Run(fake)
    run.start("我要做个定位手表")
    run.answer("我们没有固定的目标价")
    assert run.state()["answers"]["target_unit_price"] == {"status": "unknown", "said_by": "customer"}
    run.answer("目标价确实没有，先记待确认")
    assert run.state()["answers"]["target_unit_price"] == {"status": "unknown", "said_by": "customer"}
    run.answer("我们目标单价 50 美元")
    assert run.state()["answers"]["target_unit_price"] == {"status": "answered", "value": "50 美元"}


def test_only_question_does_not_use_up_an_ask(fake):
    run = Run(fake)
    run.start("我要做个定位手表")
    run.answer("不清楚")
    assert _waiting_for(run.answer("PT30 支持 LTE-M 吗")) == {"kind": "wait_gap_reply", "keys": ["base_route", "timeline"]}
    assert run.state()["answers"] == {"quantity": {"status": "unknown"}} and run.state()["gap_ask_counts"]["base_route"] == 2
    run.answer("数量改成 800 台")
    answers = run.state()["answers"]
    assert answers["quantity"] == {"status": "answered", "value": 800}
    assert answers["base_route"] == answers["timeline"] == {"status": "unknown"}


def test_ask_counts_reset_on_new_product(fake):
    run = Run(fake)
    run.start("我要做个定位手表")
    run.answer("不清楚")
    assert run.state()["gap_ask_counts"] == {"base_route": 2, "quantity": 1, "timeline": 2}
    assert run.state()["answers"] == {"quantity": {"status": "unknown"}}
    run.answer("其实要空气检测仪")
    assert run.state()["gap_ask_counts"] == {"base_route": 1, "quantity": 1, "timeline": 1}
    assert run.state()["answers"] == {}


def test_major_change_without_named_model_not_recorded(fake, capsys):
    run = Run(fake)
    waiting = _waiting_for(run.start("照我们自己的规格做个定位手表，指定 Quectel 模组，500 台"))
    assert waiting["kind"] == "wait_gap_reply" and "base_route" in waiting["keys"]
    assert run.state()["answers"] == {"quantity": {"status": "answered", "value": 500}}
    assert "[extract_answers] the model recorded major change" in capsys.readouterr().out
    seen = len(run.state()["messages"])
    run.answer("大改")
    state = run.state()
    assert state["answers"]["base_route"] == {"status": "answered", "value": "new_design"}
    assert "recording new design" in capsys.readouterr().out
    notice = "AI: " + fixed_text.text("notice_route_new_design", fixed_text.SALES_LANGUAGE)
    assert notice in state["messages"][seen:] and state["pending_notice"] is None


def test_major_change_with_named_model_recorded(fake):
    run = Run(fake)
    run.start("在 pt30 的基础上重新设计一款定位手表，500 台")
    assert run.state()["answers"]["base_route"] == {"status": "answered", "value": "major_change"}


def test_major_change_replacing_an_answer_recorded(fake):
    run = Run(fake)
    waiting = _waiting_for(run.start("白牌的定位手表"))
    assert "base_route" not in waiting["keys"]
    run.answer("还是大改吧")
    assert run.state()["answers"]["base_route"] == {"status": "answered", "value": "major_change"}


def test_stop_gets_quote_and_waits(fake):
    run = Run(fake)
    run.start("我要做个定位手表")
    assert _waiting_for(run.answer("剩下的你们看着办")) == {"kind": "wait_quote_feedback"}
    state = run.state()
    assert not state["quote"].can_quote


def test_stop_cleared_after_feedback(fake):
    run = Run(fake)
    run.start("我要做个定位手表")
    run.answer("剩下的你们看着办")
    assert run.state()["skipped_fields"][:3] == ["base_route", "stage", "quantity"]
    assert _waiting_for(run.feedback("其实要空气检测仪")) == {"kind": "wait_gap_reply", "keys": ["base_route", "quantity", "timeline"]}
    assert not run.state()["stopped_asking"] and run.state()["skipped_fields"] == []


def test_declined_not_asked_again_after_revise(fake):
    run = Run(fake)
    run.start("我要做个定位手表")
    run.answer("剩下的你们看着办")
    declined = run.state()["skipped_fields"]
    assert "base_route" in declined and "quantity" in declined
    rounds = run.state()["gap_asks_done"]
    assert _waiting_for(run.feedback("数量改成 800 台")) == {"kind": "wait_quote_feedback"}
    state = run.state()
    assert state["gap_asks_done"] == rounds and fake.kinds().count("gap_ask") == 1
    assert _quantities(state["quote"]) == [800] and state["skipped_fields"] == declined
    assert fake.present_delegated == [True, True]


def test_switch_archetype_on_feedback(fake):
    run = Run(fake)
    run.start(ONE_SHOT)
    result = run.feedback("其实要空气检测仪")
    assert fake.understand_calls == ["gps_tracker", "air_quality_monitor"]
    state = run.state()
    assert state["archetype_key"] == "air_quality_monitor"
    assert "positioning" not in state["answers"]
    assert set(state["answers"]) == {"base_route", "stage", "quantity", "firmware_owner", "software_owner", "target_markets", "certification_owner"}
    assert _waiting_for(result) == {"kind": "wait_gap_reply", "keys": ["system_composition", "readings_mode", "phone_dependency"]}


def test_asked_again(fake):
    run = Run(fake)
    run.start("我要做个定位手表")
    run.answer("不清楚")
    assert fake.asked_again == [[], ["base_route", "timeline"]]
    run.answer("数量改成 800 台")
    keys = run.state()["ai_message"]["keys"]
    assert not {"quantity", "base_route", "timeline"} & set(keys)
    assert fake.asked_again[-1] == []

    fake.asked_again.clear()
    run = Run(fake)
    run.start("你好，想问问价格")
    run.product("我要做个定位手表")
    assert fake.asked_again == [[]]


def test_ai_messages_in_sales_language(fake):
    run = Run(fake)
    run.start("500")
    run.product(ONE_SHOT)
    run.feedback("How long is the lead time?")
    assert [k for k, _ in fake.persisted if k in AI_KINDS] == ["product_ask", "quote", "answer_after_quote"]
    assert all("language" not in p for _, p in fake.persisted)
    assert fake.languages == [("ask_product", "zh"), ("options", "zh"), ("present", "zh"), ("answer", "zh")]


def test_switch_archetype_while_asking(fake):
    run = Run(fake)
    run.start("我要做个定位手表")
    assert _waiting_for(run.answer("其实要空气检测仪")) == {"kind": "wait_gap_reply", "keys": ["base_route", "quantity", "timeline"]}
    assert fake.understand_calls == ["gps_tracker", "air_quality_monitor"]


def test_switch_archetype_regenerates(fake):
    run = Run(fake)
    run.start(ONE_SHOT)
    run.feedback("其实要空气检测仪")
    assert _waiting_for(run.answer("剩下的你们看着办")) == {"kind": "wait_quote_feedback"}
    assert fake.generate_calls == 2
    assert run.state()["quote"].archetype == "air_quality_monitor"
    assert fake.revisions[-1] == {"text": "Customer: 其实要空气检测仪", "questions": [], "previous": [], "req_changes": []}


def test_quantity_change_reuses_options(fake):
    run = Run(fake)
    run.start(ONE_SHOT)
    assert _waiting_for(run.feedback("数量改成 800 台")) == {"kind": "wait_quote_feedback"}
    assert fake.generate_calls == 1
    assert _quantities(run.state()["quote"]) == [800]


def test_option_change_forces_new_options_even_if_only_quantity_changed(fake):
    run = Run(fake)
    run.start(ONE_SHOT)
    classify = fake.classify_quote_feedback
    fake.classify_quote_feedback = lambda message: {**classify(message), "option_changes": ["换成 AT03"]}
    assert _waiting_for(run.feedback("数量改成 800 台")) == {"kind": "wait_quote_feedback"}
    assert fake.generate_calls == 2
    assert _quantities(run.state()["quote"]) == [800]
    assert fake.in_question_calls[-1] == "换成 AT03"


def test_option_request_is_not_read_as_a_requirement(fake):
    run = Run(fake)
    run.start(ONE_SHOT)
    before = run.state()["answers"]
    fake.options = _other_options
    run.feedback("再给一个不带蜂窝网络的方案")
    assert fake.in_question_calls[-1] == "再给一个不带蜂窝网络的方案"
    assert run.state()["answers"] == before and fake.generate_calls == 2


def test_specs_fallback_recorded(fake):
    fake.specs_fallback = True
    run = Run(fake)
    run.start(ONE_SHOT)
    assert run.state()["specs_fallback"] is True
    assert fake.persisted[-1][0] == "quote" and fake.persisted[-1][1]["specs_fallback"] is True
    run.feedback("数量改成 800 台")
    assert fake.generate_calls == 1
    quotes = [payload for kind, payload in fake.persisted if kind == "quote"]
    assert len(quotes) == 2 and quotes[-1]["specs_fallback"] is True


def test_connectivity_change_regenerates(fake):
    run = Run(fake)
    run.start(ONE_SHOT)
    first_specs = run.state()["specs"]
    run.feedback("要 LTE-M")
    assert fake.generate_calls == 2
    assert fake.revisions[0] is None
    assert fake.revisions[1] == {"text": "Customer: 要 LTE-M", "questions": [], "previous": first_specs,
                                 "req_changes": ["How it reports its position: not stated → Cellular LTE-M / NB-IoT, reports on its own"]}


def test_reuse_drops_superseded_assumption(fake):
    def draft(archetype, answers):
        assume = {} if answer_state(answers, "quantity") == ANSWERED else {"quantity": 1000}
        return [OptionSpec("A", "NW-PT30", assume, "PT30 走 LTE-M")]

    fake.options = draft
    run = Run(fake)
    run.start("我要做个定位手表，白牌，直接量产，数量还不确定，固件我们自己的")
    assert _quantities(run.state()["quote"]) == [1000]
    run.feedback("数量改成 800 台")
    state = run.state()
    assert fake.generate_calls == 1
    assert state["specs"] == [OptionSpec("A", "NW-PT30", {}, "PT30 走 LTE-M")]
    assert _quantities(state["quote"]) == [800]


def test_clarify_answers_and_waits(fake):
    run = Run(fake)
    run.start(ONE_SHOT)
    before = run.state()["quote"]
    assert _waiting_for(run.feedback("认证费为什么要这么多")) == {"kind": "wait_quote_feedback"}
    seq = len(run.state()["messages"])
    answered = [{"text": "认证费为什么要这么多", "asked_by": "customer", "kind": "question", "answer": "认证费按每个目标市场收一次", "handoff": False}]
    assert fake.persisted[-1] == ("answer_after_quote", {"seq": seq, "text": "认证费按每个目标市场收一次", "handoff": False, "asks_which": False,
                                                         "questions": answered})
    assert fake.answer_calls == [("认证费为什么要这么多", False)]
    assert run.state()["asked_questions"] == [{**answered[0], "seq": seq}]
    assert run.state()["messages"][-2:] == ["Customer: 认证费为什么要这么多", "AI: 认证费按每个目标市场收一次"]
    state = run.state()
    assert state["pending_output"] is None and state["quote"] == before and state["revisions_done"] == 0


PRICE_CHANGE_ANSWER = "在线报价改不了价钱，报价都是按价目表算的，这句先记下了。"


def test_price_change_after_quote(fake):
    run = Run(fake)
    run.start(ONE_SHOT)
    before = run.state()["quote"]
    assert _waiting_for(run.feedback("", "模具费按 8000 报")) == {"kind": "wait_quote_feedback"}
    state = run.state()
    assert fake.answer_calls == [] and fake.generate_calls == 1
    assert state["quote"] == before and state["revisions_done"] == 0
    text = f"{PRICE_CHANGE_ANSWER}\n需要你找工程师确认：模具费按 8000 报"
    assert state["messages"][-2:] == ["Sales: 模具费按 8000 报", f"AI: {text}"]
    seq = len(state["messages"])
    answered = {"text": "模具费按 8000 报", "asked_by": "user", "kind": "price_change", "answer": PRICE_CHANGE_ANSWER, "handoff": True}
    assert fake.persisted[-1] == ("answer_after_quote", {"seq": seq, "text": text, "handoff": True, "asks_which": False,
                                                         "questions": [answered]})
    assert state["asked_questions"] == [{**answered, "seq": seq}]


def test_price_change_with_question_after_quote(fake):
    run = Run(fake)
    run.start(ONE_SHOT)
    run.feedback("认证费怎么这么贵", "模具费按 8000 报")
    assert fake.answer_calls == [("认证费怎么这么贵", False)]
    assert run.state()["messages"][-1] == (
        "AI: 1. 认证费怎么这么贵\n认证费按每个目标市场收一次\n\n"
        f"2. 模具费按 8000 报\n{PRICE_CHANGE_ANSWER}\n需要你找工程师确认：模具费按 8000 报"
    )
    assert [(q["asked_by"], q["kind"], q["handoff"]) for q in run.state()["asked_questions"]] == [
        ("customer", "question", False), ("user", "price_change", True)]


def test_revise_with_price_change(fake):
    run = Run(fake)
    run.start(ONE_SHOT)
    assert _waiting_for(run.feedback("数量改成 800 台，单价打个九折")) == {"kind": "wait_quote_feedback"}
    state = run.state()
    assert fake.answer_calls == []
    assert _quantities(state["quote"]) == [800] and state["revisions_done"] == 1
    assert state["messages"][-2] == f"AI: {PRICE_CHANGE_ANSWER}\n需要你找工程师确认：单价打个九折"
    assert state["messages"][-1].startswith("AI: 报价：A 方案 NW-PT30，800 台")
    assert fake.kinds()[-3:] == ["quote_feedback", "answer_after_quote", "quote"] and "answer_before_quote" not in fake.kinds()
    assert len(state["asked_questions"]) == 1 and state["pending_price_changes"] == []


ENGINEER_ANSWER = "记下了，已放进待处理；写回信时会跟客户说这件事跟工程师确认后再回复。"


def test_engineer_request_after_quote(fake):
    run = Run(fake)
    run.start(ONE_SHOT)
    before = run.state()["quote"]
    assert _waiting_for(run.feedback("", "能不能赶上三月中旬我们答不了，转工程师")) == {"kind": "wait_quote_feedback"}
    state = run.state()
    assert fake.answer_calls == [] and fake.generate_calls == 1
    assert state["quote"] == before and state["revisions_done"] == 0
    text = f"{ENGINEER_ANSWER}\n需要你找工程师确认：能不能赶上三月中旬我们答不了，转工程师"
    assert state["messages"][-2:] == ["Sales: 能不能赶上三月中旬我们答不了，转工程师", f"AI: {text}"]
    seq = len(state["messages"])
    answered = {"text": "能不能赶上三月中旬我们答不了，转工程师", "asked_by": "user", "kind": "engineer_request", "answer": ENGINEER_ANSWER, "handoff": True}
    assert fake.persisted[-1] == ("answer_after_quote", {"seq": seq, "text": text, "handoff": True, "asks_which": False,
                                                         "questions": [answered]})
    assert state["asked_questions"] == [{**answered, "seq": seq}]


def test_answer_with_engineer_request_before_quote(fake):
    run = Run(fake)
    run.start("我要做个定位手表")
    assert _waiting_for(run.answer("白牌，直接量产，500 台", "能不能赶上三月中旬我们答不了，转工程师"))["kind"] == "wait_gap_reply"
    state = run.state()
    assert state["answers"]["quantity"] == {"status": "answered", "value": 500}
    assert fake.kinds() == ["first_message", "gap_ask", "gap_reply", "answer_before_quote", "gap_ask"]
    assert state["messages"][-2] == f"AI: {ENGINEER_ANSWER}\n需要你找工程师确认：能不能赶上三月中旬我们答不了，转工程师"
    assert state["asked_questions"][-1] == {"text": "能不能赶上三月中旬我们答不了，转工程师", "asked_by": "user", "kind": "engineer_request",
                                            "answer": ENGINEER_ANSWER, "handoff": True, "seq": len(state["messages"]) - 1}
    assert state["pending_engineer_requests"] == []
    assert fake.in_question_calls[-1] == "能不能赶上三月中旬我们答不了，转工程师"


def test_engineer_request_before_quote_node(monkeypatch):
    state = initial_state({"customer": "我要做个定位手表", "user": "能不能赶上三月中旬我们答不了，转工程师"})
    request = {"text": "能不能赶上三月中旬我们答不了，转工程师", "asked_by": "user"}
    state.update(archetype_key="gps_tracker", pending_engineer_requests=[request])
    assert answer_first(state, "write_ai_message") == "answer_before_quote"

    def no_model(*args, **kwargs):
        raise AssertionError("只交代转工程师不该调模型")

    monkeypatch.setattr(llm, "build_llm_client", no_model)
    monkeypatch.setattr(phrase, "answer_question", no_model)
    out = nodes.answer_before_quote(state)["pending_output"]
    answered = {**request, "kind": "engineer_request", "answer": ENGINEER_ANSWER, "handoff": True}
    assert out == {"kind": "answer", "text": f"{ENGINEER_ANSWER}\n需要你找工程师确认：能不能赶上三月中旬我们答不了，转工程师", "handoff": True,
                   "asks_which": False, "questions": [answered]}

    monkeypatch.setattr(store, "persist", lambda config, kind, payload: None)
    saved = nodes.save_answer_before_quote({**state, "pending_output": out}, run_config(PROJECT))
    assert saved["pending_engineer_requests"] == [] and saved["pending_price_changes"] == [] and saved["pending_questions"] == []
    assert saved["asked_questions"] == [{**answered, "seq": len(state["messages"]) + 1}]


def test_price_change_before_quote_node(monkeypatch):
    state = initial_state({"customer": "我要做个定位手表", "user": "模具费按 8000 报"})
    change = {"text": "模具费按 8000 报", "asked_by": "user"}
    state.update(archetype_key="gps_tracker", pending_price_changes=[change])
    assert answer_first(state, "write_ai_message") == "answer_before_quote"

    def no_model(*args, **kwargs):
        raise AssertionError("只改价钱不该调模型")

    monkeypatch.setattr(llm, "build_llm_client", no_model)
    monkeypatch.setattr(phrase, "answer_question", no_model)
    out = nodes.answer_before_quote(state)["pending_output"]
    answered = {**change, "kind": "price_change", "answer": PRICE_CHANGE_ANSWER, "handoff": True}
    assert out == {"kind": "answer", "text": f"{PRICE_CHANGE_ANSWER}\n需要你找工程师确认：模具费按 8000 报", "handoff": True,
                   "asks_which": False, "questions": [answered]}

    monkeypatch.setattr(store, "persist", lambda config, kind, payload: None)
    saved = nodes.save_answer_before_quote({**state, "pending_output": out}, run_config(PROJECT))
    assert saved["pending_price_changes"] == [] and saved["pending_questions"] == []
    assert saved["asked_questions"] == [{**answered, "seq": len(state["messages"]) + 1}]


def test_price_change_with_question_before_quote_node(monkeypatch):
    state = initial_state({"customer": "认证要多久", "user": "模具费按 8000 报"})
    state.update(archetype_key="gps_tracker", pending_questions=[{"text": "认证要多久", "asked_by": "customer"}],
                 pending_price_changes=[{"text": "模具费按 8000 报", "asked_by": "user"}])
    asked = []

    def answer(client, messages, questions, *args):
        asked.append(questions)
        return [{**q, "kind": "question", "answer": "四到六周", "handoff": False} for q in questions]

    monkeypatch.setattr(llm, "build_llm_client", lambda: CLIENT)
    monkeypatch.setattr(phrase, "answer_question", answer)
    out = nodes.answer_before_quote(state)["pending_output"]
    assert asked == [[{"text": "认证要多久", "asked_by": "customer"}]]
    assert [q["text"] for q in out["questions"]] == ["认证要多久", "模具费按 8000 报"] and out["handoff"] is True


def _other_options(archetype, answers):
    a, b = Fake._default_options(archetype, answers)
    return [a, replace(b, model="NW-PT20")]


def test_revise_regenerates(fake):
    run = Run(fake)
    run.start(ONE_SHOT)
    fake.options = _other_options
    assert _waiting_for(run.feedback("再给一个不带蜂窝网络的方案")) == {"kind": "wait_quote_feedback"}
    assert len(fake.pick_calls) == len(fake.understand_calls) == 2
    assert fake.generate_calls == 2
    assert run.state()["revisions_done"] == 1
    assert run.state()["answers"] == run.state()["quoted_answers"]
    assert fake.answer_calls == [] and "answer_after_quote" not in fake.kinds()


def test_revise_with_question(fake):
    run = Run(fake)
    run.start(ONE_SHOT)
    assert _waiting_for(run.feedback("数量改成 800 台，认证费怎么这么贵")) == {"kind": "wait_quote_feedback"}
    assert fake.answer_calls == [("认证费怎么这么贵", True)]
    state = run.state()
    assert _quantities(state["quote"]) == [800] and state["revisions_done"] == 1
    assert state["messages"][-3:-1] == ["Customer: 数量改成 800 台，认证费怎么这么贵", "AI: 认证费按每个目标市场收一次"]
    assert state["messages"][-1].startswith("AI: 报价：A 方案 NW-PT30，800 台")
    assert fake.kinds()[-3:] == ["quote_feedback", "answer_after_quote", "quote"]
    assert fake.in_question_calls[-1] == "认证费怎么这么贵" and state["pending_questions"] == []


def test_revise_with_question(fake):
    run = Run(fake)
    run.start(ONE_SHOT)
    fake.options = _other_options
    assert _waiting_for(run.feedback("再给一个不带蜂窝网络的方案，认证费怎么算的")) == {"kind": "wait_quote_feedback"}
    assert fake.answer_calls == [("认证费怎么算的", True)]
    assert fake.generate_calls == 2 and run.state()["revisions_done"] == 1
    assert fake.kinds()[-3:] == ["quote_feedback", "answer_after_quote", "quote"]


def _unchanged(change):
    return "\n".join([fixed_text.text("quote_unchanged", "zh"), fixed_text.text("handoff", "zh", question=change)])


def test_revise_unchanged_hands_over(fake):
    run = Run(fake)
    run.start(ONE_SHOT)
    before = run.state()["quote"]
    assert _waiting_for(run.feedback("再给一个不带蜂窝网络的方案")) == {"kind": "wait_quote_feedback"}
    state = run.state()
    assert fake.generate_calls == 2 and state["revisions_done"] == 1
    assert fake.kinds().count("quote") == 1
    assert fake.kinds()[-2:] == ["quote_feedback", "answer_after_quote"]
    kind, payload = fake.persisted[-1]
    text = _unchanged("再给一个不带蜂窝网络的方案")
    assert (kind, payload["handoff"], payload["asks_which"], payload["text"]) == ("answer_after_quote", True, False, text)
    assert state["messages"][-1] == f"AI: {text}"
    assert state["quote"] is not None and state["pending_output"] is None
    assert jsonable.to_jsonable(state["quote"]) == jsonable.to_jsonable(before)
    assert payload["questions"] == [{"text": "再给一个不带蜂窝网络的方案", "asked_by": "customer", "kind": "question",
                                     "answer": fixed_text.text("quote_unchanged", "zh"), "handoff": True}]
    fake.options = _other_options
    assert _waiting_for(run.feedback("再给一个不带蜂窝网络的方案")) == {"kind": "wait_quote_feedback"}
    assert fake.kinds().count("quote") == 2 and run.state()["quote"].options[1].model == "NW-PT20"


def test_revise_unchanged_hands_over(fake):
    run = Run(fake)
    run.start(ONE_SHOT)
    assert _waiting_for(run.feedback("ID 交给第三方，只报结构")) == {"kind": "wait_quote_feedback"}
    assert fake.kinds().count("quote") == 1 and fake.kinds()[-2:] == ["quote_feedback", "answer_after_quote"]
    assert run.state()["messages"][-1] == f"AI: {_unchanged('ID 交给第三方，只报结构')}"
    assert _waiting_for(run.feedback("我们目标单价 50 美元")) == {"kind": "wait_quote_feedback"}
    assert _waiting_for(run.feedback("目标单价改成 40 美元")) == {"kind": "wait_quote_feedback"}
    assert fake.kinds().count("quote") == 3
    assert _waiting_for(run.feedback("数量改成 800 台")) == {"kind": "wait_quote_feedback"}
    assert fake.kinds().count("quote") == 4


def test_revise_unchanged_with_question(fake):
    run = Run(fake)
    run.start(ONE_SHOT)
    assert _waiting_for(run.feedback("再给一个不带蜂窝网络的方案，认证费怎么算的")) == {"kind": "wait_quote_feedback"}
    assert fake.kinds()[-3:] == ["quote_feedback", "answer_after_quote", "answer_after_quote"]
    assert run.state()["messages"][-2:] == ["AI: 认证费按每个目标市场收一次", f"AI: {_unchanged('再给一个不带蜂窝网络的方案，认证费怎么算的')}"]


def test_revise_unchanged_no_limit(fake):
    run = Run(fake)
    run.start(ONE_SHOT)
    for _ in range(8):
        assert _waiting_for(run.feedback("再给一个不带蜂窝网络的方案")) == {"kind": "wait_quote_feedback"}
    state = run.state()
    assert fake.kinds().count("quote") == 1 and state["revisions_done"] == 8
    assert state["messages"][-1] == f"AI: {_unchanged('再给一个不带蜂窝网络的方案')}"


def test_accept_with_question(fake):
    run = Run(fake)
    run.start(ONE_SHOT)
    assert _waiting_for(run.feedback("就按 A 吧，交期多久")) is None
    assert fake.answer_calls == [("交期多久", False)]
    assert fake.kinds()[-3:] == ["quote_feedback", "answer_after_quote", "confirm_accept"]


def test_end_with_question_not_answered(fake):
    run = Run(fake)
    run.start(ONE_SHOT)
    assert _waiting_for(run.feedback("算了，不需要了，交期多久")) is None
    assert fake.answer_calls == []
    assert fake.kinds()[-2:] == ["quote_feedback", "goodbye"]


def test_feedback_failed_hands_over(fake):
    fake.feedback_failed = True
    run = Run(fake)
    run.start(ONE_SHOT)
    before = run.state()["quote"]
    assert _waiting_for(run.feedback("认证费为什么要这么多")) == {"kind": "wait_quote_feedback"}
    assert fake.answer_calls == []
    state = run.state()
    text = "需要你找工程师确认：认证费为什么要这么多"
    asked = {"text": "认证费为什么要这么多", "asked_by": "customer", "kind": "question", "answer": "", "handoff": True}
    assert fake.persisted[-1] == ("answer_after_quote", {"seq": len(state["messages"]), "text": text, "handoff": True, "asks_which": False,
                                                         "questions": [asked]})
    assert state["messages"][-1] == f"AI: {text}"
    assert state["quote"] == before and state["revisions_done"] == 0


def test_revise_gets_previous_and_text(fake):
    run = Run(fake)
    run.start(ONE_SHOT)
    first_specs = run.state()["specs"]
    run.feedback("再给一个不带蜂窝网络的方案，认证费怎么算的")
    assert fake.revisions[-1] == {"text": "Customer: 再给一个不带蜂窝网络的方案，认证费怎么算的", "questions": ["认证费怎么算的"],
                                  "previous": first_specs, "req_changes": []}


def test_revise_after_quote_not_asked(fake):
    run = Run(fake)
    run.start("我要做个定位手表")
    run.answer("剩下的你们看着办")
    assert run.state()["gaps"].next_questions and run.state()["ai_message"] is None
    run.feedback("数量改成 800 台")
    assert fake.understand_log[-1] == ("数量改成 800 台", "gps_tracker")
    assert fake.asked_calls[-1] == []


def test_accept_named(fake):
    run = Run(fake)
    run.start(ONE_SHOT)
    view = run.state()["quote_view"]
    assert _waiting_for(run.feedback("就按 A 吧")) is None
    assert fake.confirm_calls == [["A"]] and fake.which_calls == 0
    text = phrase.accept_fallback(view, ["A"], "zh")
    assert fake.persisted[-1] == ("confirm_accept", {"seq": len(run.state()["messages"]), "text": text, "options": ["A"]})
    assert run.state()["messages"][-1] == f"AI: {text}"


def test_accept_unnamed_asks_once(fake):
    run = Run(fake)
    run.start(ONE_SHOT)
    view = run.state()["quote_view"]
    assert [o["key"] for o in view["options"]] == ["A", "B"]
    assert _waiting_for(run.feedback("可以，下单")) == {"kind": "wait_quote_feedback"}
    state = run.state()
    assert fake.which_calls == 1 and state["asked_which_option"] is True
    assert state["messages"][-1] == f"AI: {phrase.which_option_fallback(view, "zh")}"
    assert fake.persisted[-1] == ("answer_after_quote", {"seq": len(state["messages"]), "text": phrase.which_option_fallback(view, "zh"), "handoff": False, "asks_which": True, "questions": []})
    assert _waiting_for(run.feedback("都行，下单吧")) is None
    assert fake.which_calls == 1 and fake.confirm_calls == [["A", "B"]]
    assert fake.kinds()[-1] == "confirm_accept" and fake.persisted[-1][1]["options"] == ["A", "B"]


def test_accept_after_asked_names_one(fake):
    run = Run(fake)
    run.start(ONE_SHOT)
    run.feedback("可以，下单")
    assert _waiting_for(run.feedback("就按 B 吧")) is None
    assert fake.confirm_calls == [["B"]]


def test_accept_single_option_no_ask(fake):
    fake.options = lambda archetype, answers: [OptionSpec("A", "NW-PT30", {}, "PT30 走 LTE-M")]
    run = Run(fake)
    run.start(ONE_SHOT)
    assert _waiting_for(run.feedback("可以，下单")) is None
    assert fake.which_calls == 0 and fake.confirm_calls == [["A"]]


def test_accept_unnamed_with_question(fake):
    run = Run(fake)
    run.start(ONE_SHOT)
    view = run.state()["quote_view"]
    assert _waiting_for(run.feedback("可以，下单，交期多久")) == {"kind": "wait_quote_feedback"}
    assert fake.answer_calls == [("交期多久", False)] and fake.which_calls == 1
    assert run.state()["messages"][-1] == f"AI: 认证费按每个目标市场收一次\n\n{phrase.which_option_fallback(view, "zh")}"


def test_new_quote_resets_which_asked(fake):
    run = Run(fake)
    run.start(ONE_SHOT)
    run.feedback("可以，下单")
    assert run.state()["asked_which_option"] is True
    run.feedback("数量改成 800 台")
    assert run.state()["asked_which_option"] is False
    assert _waiting_for(run.feedback("可以，下单")) == {"kind": "wait_quote_feedback"}
    assert fake.which_calls == 2


def test_accept_ends(fake):
    run = Run(fake)
    run.start(ONE_SHOT)
    assert _waiting_for(run.feedback("就按 A 吧")) is None
    assert fake.kinds()[-2:] == ["quote_feedback", "confirm_accept"]


def test_revisions_with_new_quote_not_counted(fake):
    rounds = 6
    run = Run(fake)
    run.start(ONE_SHOT)
    for i in range(1, rounds + 1):
        result = run.feedback("数量改成 800 台" if i % 2 else "数量改成 900 台")
        assert _waiting_for(result) == {"kind": "wait_quote_feedback"}
    state = run.state()
    assert state["revisions_done"] == rounds
    assert _quantities(state["quote"]) == [900]
    assert fake.kinds().count("quote") == rounds + 1
    assert [p["revise_round"] for k, p in fake.persisted if k == "quote_feedback"] == list(range(1, rounds + 1))


def test_state_types_survive_checkpoint(fake):
    run = Run(fake)
    run.start(ONE_SHOT)
    quote = run.state()["quote"]
    assert isinstance(quote, Quote)
    assert isinstance(quote.options[0].scenarios[0].pricing, PricingResult)


def test_bad_answer_reply(fake):
    run = Run(fake)
    run.start("我要做个定位手表")
    with pytest.raises(ValueError, match="must be exactly customer and user"):
        run.graph.invoke(Command(resume={"text": "500 台"}), run.config)


def test_bad_feedback_reply(fake):
    run = Run(fake)
    run.start(ONE_SHOT)
    with pytest.raises(ValueError, match="must be exactly customer and user"):
        run.graph.invoke(Command(resume={"customer": "就按 A 吧", "user": "", "stop": False}), run.config)


def test_feedback_sees_quote_view(fake):
    run = Run(fake)
    run.start(ONE_SHOT)
    view = run.state()["quote_view"]
    run.feedback("认证费为什么要这么多")
    assert fake.feedback_views == [view]
    seq = len(run.state()["messages"]) - 1
    assert ("quote_feedback", {"seq": seq, "lines": [{"speaker": "customer", "text": "认证费为什么要这么多"}], "feedback_kind": "clarify",
                               "options": [], "failed": False, "revise_round": None}) in fake.persisted


def test_bad_analyzed_answers(fake):
    fake.extract_answers = lambda message, archetype, answers: {"quantity": {"status": "answered", "value": "500"}}
    with pytest.raises(ValueError, match="quantity must be a positive integer"):
        Run(fake).start("我要做个定位手表")


def test_retrieve_needs_archetype_file(fake):
    fake.pick_archetype = lambda message, archetypes, current, mentions: ("ai_camera", "continue")
    with pytest.raises(ValueError, match="ai_camera"):
        Run(fake).start("我要做个定位手表")


def test_ask_product_first(fake):
    run = Run(fake)
    assert _waiting_for(run.start("你好，想问问价格")) == {"kind": "wait_product"}
    state = run.state()
    assert state["archetype_key"] is None and state["answers"] == {} and state["gap_asks_done"] == 0
    assert fake.understand_calls == []
    assert state["messages"] == ["Customer: 你好，想问问价格", f"AI: {phrase.product_fallback(knowledge.archetypes(), "zh")}"]

    assert _waiting_for(run.product("嗯")) == {"kind": "wait_product"}
    assert fake.kinds() == ["first_message", "product_ask", "product_reply", "product_ask"]

    assert _waiting_for(run.product("我要做个定位手表")) == {"kind": "wait_gap_reply", "keys": ["base_route", "quantity", "timeline"]}
    state = run.state()
    assert state["archetype_key"] == "gps_tracker" and state["gap_asks_done"] == 1
    assert state["product_asks_done"] == 2 and state["pending_notice"] is None
    assert not any(fixed_text.text("notice_no_product", "zh") in m for m in state["messages"])
    assert fake.pick_calls == [None, None, None]
    assert fake.understand_calls == ["gps_tracker"]
    assert state["messages"][-3:] == [
        f"AI: {phrase.product_fallback(knowledge.archetypes(), "zh")}",
        "Customer: 我要做个定位手表",
        f"AI: {phrase.fields_fallback(knowledge.archetypes()["gps_tracker"], ["base_route", "quantity", "timeline"], "zh")}",
    ]
    assert [(k, p) for k, p in fake.persisted if k in ("first_message", "product_reply")] == [
        ("first_message", {"seq": 1, "lines": [{"speaker": "customer", "text": "你好，想问问价格"}]}),
        ("product_reply", {"seq": 3, "lines": [{"speaker": "customer", "text": "嗯"}], "round": 1}),
        ("product_reply", {"seq": 5, "lines": [{"speaker": "customer", "text": "我要做个定位手表"}], "round": 2}),
    ]


def test_requirements_said_before_product(fake):
    run = Run(fake)
    assert _waiting_for(run.start("室内也要能找到，先做 500 台")) == {"kind": "wait_product"}
    assert run.state()["answers"] == {} and run.state()["archetype_changed"] is False
    run.product("我要做个定位手表")
    state = run.state()
    assert state["archetype_changed"] is True
    assert state["answers"] == {
        "positioning": {"status": "answered", "value": "gnss_wifi_lbs"},
        "quantity": {"status": "answered", "value": 500},
    }
    assert fake.whole_calls == [True]
    assert fake.understand_log == [("室内也要能找到，先做 500 台\n我要做个定位手表", "gps_tracker")]

    run.answer("其实要空气检测仪")
    state = run.state()
    assert state["archetype_key"] == "air_quality_monitor" and state["archetype_changed"] is True
    assert state["answers"] == {"quantity": {"status": "answered", "value": 500}}
    assert fake.whole_calls == [True, True]
    assert fake.understand_log[-1] == ("室内也要能找到，先做 500 台\n我要做个定位手表\n其实要空气检测仪", "air_quality_monitor")

    run.answer("数量改成 900 台")
    state = run.state()
    assert state["archetype_changed"] is False and state["answers"]["quantity"] == {"status": "answered", "value": 900}
    assert fake.whole_calls == [True, True, False]
    assert fake.understand_log[-1] == ("数量改成 900 台", "air_quality_monitor")


def test_first_sentence_settles_product_reads_one_turn(fake):
    run = Run(fake)
    run.start(ONE_SHOT)
    assert run.state()["archetype_changed"] is True
    assert fake.whole_calls == [False]


def test_no_product_ask_limit(fake):
    run = Run(fake)
    run.start("你好，想问问价格")
    for _ in range(5):
        assert _waiting_for(run.product("嗯")) == {"kind": "wait_product"}
    assert run.state()["archetype_key"] is None and run.state()["product_asks_done"] == 6
    assert _waiting_for(run.product("你们推荐吧")) == {"kind": "wait_gap_reply", "keys": ["product_description", "base_route", "quantity"]}
    state = run.state()
    assert state["archetype_key"] == "generic_hardware" and state["archetype_is_fallback"] is True
    assert state["product_asks_done"] == 6 and state["gap_asks_done"] == 1
    assert state["messages"][-2:] == [
        f"AI: {fixed_text.text('notice_no_product', 'zh')}",
        f"AI: {phrase.fields_fallback(knowledge.archetypes()["generic_hardware"], ["product_description", "base_route", "quantity"], "zh")}",
    ]
    assert state["pending_notice"] is None
    assert fake.kinds() == ["first_message"] + ["product_ask", "product_reply"] * 6 + ["gap_ask"]
    assert fake.persisted[-1][1]["notice"] == fixed_text.text("notice_no_product", "zh")


def test_product_reply_shape(fake):
    run = Run(fake)
    run.start("你好，想问问价格")
    with pytest.raises(ValueError, match="must be exactly customer and user"):
        run.graph.invoke(Command(resume={"text": "我要做个定位手表"}), run.config)


def test_fallback_archetype(fake):
    run = Run(fake)
    assert _waiting_for(run.start("你们能做智能手表吗")) == {"kind": "wait_gap_reply", "keys": ["base_route", "quantity", "timeline"]}
    state = run.state()
    assert state["archetype_key"] == "generic_hardware" and state["archetype_is_fallback"] is True
    assert state["answers"] == {"product_description": {"status": "answered", "value": "智能手表"}}
    assert state["messages"][-2:] == [
        f"AI: {fixed_text.text('notice_not_listed', 'zh')}",
        f"AI: {phrase.fields_fallback(knowledge.archetypes()["generic_hardware"], ["base_route", "quantity", "timeline"], "zh")}",
    ]
    assert state["pending_notice"] is None


def test_fallback_then_real_archetype(fake):
    run = Run(fake)
    run.start("你们能做智能手表吗")
    assert _waiting_for(run.answer("白牌，直接量产")) == {"kind": "wait_gap_reply", "keys": ["target_markets", "certification_owner", "runtime"]}
    assert sum(fixed_text.text("notice_not_listed", "zh") in m for m in run.state()["messages"]) == 1
    assert _waiting_for(run.answer("其实是定位手表")) == {"kind": "wait_gap_reply", "keys": ["quantity", "firmware_owner", "software_owner"]}
    state = run.state()
    assert state["archetype_key"] == "gps_tracker" and state["archetype_is_fallback"] is False
    assert set(state["answers"]) == {"base_route", "stage"}


def test_switch_drops_answers_invalid_in_new_archetype():
    state = initial_state({"customer": "其实我要的是空气检测仪", "user": ""})
    state.update(
        archetype_draft="air_quality_monitor",
        archetype_key="gps_tracker",
        answers={
            "base_route": {"status": "answered", "value": "white_label"},
            "positioning": {"status": "answered", "value": "gnss_wifi_lbs"},
            "firmware_owner": {"status": "answered", "value": "acme_firmware"},
            "software_owner": {"status": "answered", "value": "customer_software"},
            "stage": {"status": "unknown"},
        },
    )
    out = nodes.settle_archetype(state)
    assert out["answers"] == {
        "base_route": {"status": "answered", "value": "white_label"},
        "firmware_owner": {"status": "answered", "value": "acme_firmware"},
        "software_owner": {"status": "answered", "value": "customer_software"},
    }
    state = initial_state({"customer": "其实我要的是定位器", "user": ""})
    state.update(
        archetype_draft="gps_tracker",
        archetype_key="air_quality_monitor",
        answers={
            "base_route": {"status": "answered", "value": "white_label"},
            "software_owner": {"status": "answered", "value": "acme_app"},
        },
    )
    assert nodes.settle_archetype(state)["answers"] == {"base_route": {"status": "answered", "value": "white_label"}}


def test_unpatched_client_is_reached():
    with pytest.raises(RuntimeError, match="conftest"):
        Run(None).start("我要做个定位手表")


def test_unpatched_analyze_is_reached(monkeypatch):
    monkeypatch.setattr(llm, "build_llm_client", lambda: CLIENT)
    monkeypatch.setattr(pick, "read_archetype", lambda client, messages, *args: ("gps_tracker", "continue", [], [], [], ""))
    monkeypatch.setattr(store, "persist", lambda config, kind, payload: None)
    with pytest.raises(llm.LLMCallFailed, match="request failed"):
        Run(None).start("我要做个定位手表")


def test_pick_archetype_drops_customer_statements(monkeypatch):
    monkeypatch.setattr(llm, "build_llm_client", lambda: CLIENT)
    texts = ["卖美国和欧洲，认证这次先只做美国", "认证要多久", "模具费 17000 怎么来的"]
    monkeypatch.setattr(pick, "read_archetype", lambda client, messages, *args: ("gps_tracker", "continue", texts, [], [], ""))
    state = initial_state({"customer": "卖美国和欧洲，认证这次先只做美国，认证要多久", "user": "模具费 17000 怎么来的"})
    state["archetype_key"] = "gps_tracker"
    out = nodes.pick_archetype(state)
    assert out["pending_questions"] == [{"text": "认证要多久", "asked_by": "customer"}, {"text": "模具费 17000 怎么来的", "asked_by": "user"}]


def test_nodes_do_not_change_state_in_place(fake):
    state = initial_state({"customer": ONE_SHOT, "user": ""})
    state.update(
        archetype_key="gps_tracker",
        archetype_draft="air_quality_monitor",
        answers={"quantity": {"status": "answered", "value": 500}, "positioning": {"status": "unknown"}},
        resume_input={"customer": "数量改成 800 台", "user": ""},
        quote_feedback={"kind": "revise", "text": "Customer: 数量改成 800 台", "questions": [], "price_changes": [], "engineer_requests": [], "requirement_changes": [], "option_changes": [],
        "options": [],
                        "failed": False},
        specs=[OptionSpec("A", "NW-PT30", {"quantity": 1000}, "")],
    )
    before = copy.deepcopy(state)
    nodes.extract_answers(state)
    nodes.save_quote_feedback(state, run_config(PROJECT))
    nodes.reuse_options(state)
    nodes.settle_archetype(state)
    assert state == before


def test_quote_carries_notice(monkeypatch):
    state = initial_state({"customer": "x", "user": ""})
    quote = Quote(archetype="generic_hardware", can_quote=True, final_gaps=None, options=[])
    state.update(archetype_key="generic_hardware", pending_output={"kind": "quote", "quote": quote, "text": "报价：..."},
                 pending_notice=fixed_text.text("notice_not_listed", "zh"))
    store_calls = []
    monkeypatch.setattr(store, "persist", lambda config, kind, payload: store_calls.append((kind, payload)))
    out = nodes.save_quote(state, run_config(PROJECT))
    assert out["messages"][0] == f"AI: {fixed_text.text('notice_not_listed', 'zh')}" and out["messages"][1].startswith("AI: 报价")
    assert out["pending_notice"] is None
    assert store_calls[-1][1]["notice"] == fixed_text.text("notice_not_listed", "zh")
    assert store_calls[-1][1]["seq"] == len(state["messages"]) + 2 and store_calls[-1][1]["text"] == "报价：..."


@pytest.mark.parametrize(
    "picked, current, intent, expect_key, expect_notice",
    [
        (None, None, "continue", None, None),
        (None, None, "skip_rest", "generic_hardware", "no_product"),
        ("generic_hardware", None, "continue", "generic_hardware", "not_listed"),
        ("generic_hardware", "gps_tracker", "continue", "generic_hardware", "not_listed"),
        ("generic_hardware", "generic_hardware", "continue", "generic_hardware", None),
        ("gps_tracker", None, "continue", "gps_tracker", None),
    ],
)
def test_retrieve_notice(picked, current, intent, expect_key, expect_notice):
    state = initial_state({"customer": "x", "user": ""})
    state.update(archetype_draft=picked, archetype_key=current, intent=intent)
    out = nodes.settle_archetype(state)
    assert out["archetype_key"] == expect_key
    assert out.get("pending_notice") == (fixed_text.text(f"notice_{expect_notice}", "zh") if expect_notice else None)


def test_question_text_reaches_customer(fake):
    fake._phrase = lambda ask, text: (fake.phrase_calls.append(ask), f"问的话：{ask}")[1]
    fake.example = lambda ask: f"示例：{ask}"
    run = Run(fake)
    result = run.start("我要做个定位手表")
    keys = ["base_route", "quantity", "timeline"]
    text = f"问的话：{keys}"
    assert result["__interrupt__"][0].value == {"kind": "wait_gap_reply", "keys": keys, "text": text, "example": f"示例：{keys}"}
    assert fake.persisted[-1] == ("gap_ask", {"seq": 2, "keys": keys, "round": 1, "text": text, "notice": None})
    assert run.state()["messages"][-1] == f"AI: {text}"
    assert run.state()["ai_message"]["example"] == f"示例：{keys}"

    run.answer("白牌，直接量产，500 台")
    assert fake.persisted[-1][1]["round"] == 2
    assert fake.phrase_calls == [keys, ["firmware_owner", "software_owner", "target_markets"]]


def test_product_question_text_reaches_customer(fake):
    fake._phrase = lambda ask, text: (fake.phrase_calls.append(ask), "我们做定位和空气检测设备，你想做哪一种？")[1]
    fake.example = lambda ask: "想做给宠物用的定位设备"
    run = Run(fake)
    result = run.start("你好，想问问价格")
    assert result["__interrupt__"][0].value == {
        "kind": "wait_product", "text": "我们做定位和空气检测设备，你想做哪一种？", "example": "想做给宠物用的定位设备"
    }
    assert fake.persisted[-1] == ("product_ask", {"seq": 2, "round": 1, "text": "我们做定位和空气检测设备，你想做哪一种？"})
    run.product("嗯")
    assert fake.persisted[-1][1]["round"] == 2
    assert fake.phrase_calls == ["product", "product"]


@pytest.mark.parametrize(
    "start, then",
    [
        ("我要做个定位手表", [("answer", "白牌，直接量产，500 台"), ("answer", "固件我们自己的")]),
        ("你好，想问问价格", [("product", "嗯"), ("product", "我要做个定位手表")]),
        ("你好，想问问价格", [("product", "嗯"), ("product", "嗯")]),
        ("我要做个定位手表", [("answer", "算了，不需要了")]),
        (ONE_SHOT, [("feedback", "认证费为什么要这么多"), ("feedback", "数量改成 800 台，认证费怎么这么贵"),
                    ("feedback", "可以，下单"), ("feedback", "都行，下单吧")]),
        (ONE_SHOT, [("feedback", "算了，不需要了")]),
    ],
)
def test_seq_points_at_its_line(fake, start, then):
    run = Run(fake)
    run.start(start)
    for how, text in then:
        getattr(run, how)(text)
    messages = run.state()["messages"]
    seqs = []
    for kind, payload in fake.persisted:
        if "seq" not in payload:
            continue
        rows = payload["lines"] if "lines" in payload else [{"speaker": "ai", "text": payload["text"]}]
        for i, row in enumerate(rows):
            assert messages[payload["seq"] + i - 1] == SPEAKER_PREFIXES[row["speaker"]] + row["text"], kind
            seqs.append(payload["seq"] + i)
    assert seqs == sorted(set(seqs)) and seqs


def test_skip_while_asking_fields(fake):
    run = Run(fake)
    run.start("我要做个定位手表")
    assert _waiting_for(run.answer("500 台，剩下的你们看着办")) == {"kind": "wait_quote_feedback"}
    state = run.state()
    assert state["stopped_asking"] is True and state["intent"] == "skip_rest"
    assert state["answers"]["quantity"] == {"status": "answered", "value": 500}
    assert fake.kinds() == ["first_message", "gap_ask", "gap_reply", "quote"]
    assert state["skip_said_by"] == "customer"


def test_skip_said_by_sales_is_not_the_customer_delegating(fake):
    run = Run(fake)
    run.start("我要做个定位手表")
    assert run.state()["skip_said_by"] is None
    assert _waiting_for(run.answer("", "500 台，剩下的你们看着办")) == {"kind": "wait_quote_feedback"}
    state = run.state()
    assert state["stopped_asking"] is True and state["skip_said_by"] == "user"
    assert reply_draft._stage(state) == "waiting"
    assert locate_questions(["剩下的你们看着办"], "Customer: 剩下的你们看着办\nSales: 剩下的你们看着办")[0]["asked_by"] == "customer"
    run.feedback("数量改成 800 台")
    assert run.state()["stopped_asking"] is False and run.state()["skip_said_by"] is None


def test_skip_while_asking_product(fake):
    run = Run(fake)
    run.start("你好，想问问价格")
    assert _waiting_for(run.product("你们推荐吧")) == {
        "kind": "wait_gap_reply", "keys": ["product_description", "base_route", "quantity"]
    }
    state = run.state()
    assert state["archetype_key"] == "generic_hardware" and state["product_asks_done"] == 1
    assert state["stopped_asking"] is False
    assert f"AI: {fixed_text.text('notice_no_product', 'zh')}" in state["messages"]


@pytest.mark.parametrize("where", ["first", "product", "fields", "after_fallback", "blocking_done", "after_quote"])
def test_end_anywhere(fake, where):
    run = Run(fake)
    if where == "first":
        result = run.start("算了，不需要了")
    elif where == "product":
        run.start("你好，想问问价格")
        result = run.product("算了，不需要了")
    elif where == "fields":
        run.start("我要做个定位手表")
        result = run.answer("算了，不需要了")
    elif where == "after_fallback":
        run.start("你们能做智能手表吗")
        result = run.answer("算了，不需要了")
    elif where == "after_quote":
        run.start(ONE_SHOT)
        picked = len(fake.pick_calls)
        result = run.feedback("算了，不需要了")
        assert len(fake.pick_calls) == picked
        assert run.state()["revisions_done"] == 0
    else:
        run.start("我要做个定位手表")
        run.answer("白牌，直接量产，500 台")
        understood = len(fake.understand_calls)
        result = run.answer("算了，不需要了")
        assert len(fake.understand_calls) == understood
        assert "quote" not in fake.kinds()
    assert _waiting_for(result) is None
    assert "算了，不需要了" not in [m for m, *_ in fake.understand_log]
    state = run.state()
    assert state["ai_message"] == {"kind": "goodbye", "text": fixed_text.text("goodbye", "zh")}
    assert state["messages"][-2:] == ["Customer: 算了，不需要了", f"AI: {fixed_text.text("goodbye", "zh")}"]
    assert fake.persisted[-1] == ("goodbye", {"seq": len(state["messages"]), "text": fixed_text.text("goodbye", "zh")})
    customer_kinds = ("first_message", "product_reply", "gap_reply", "quote_feedback")
    said = [row["text"] for k, p in fake.persisted if k in customer_kinds for row in p["lines"]]
    assert said[-1] == "算了，不需要了"
    assert fake.phrase_calls[-1] == "end"
    assert run.graph.get_state(run.config).next == ()


@pytest.mark.parametrize(
    "key, answers, specs, text",
    [
        ("generic_hardware", {}, [OptionSpec("A", None, {}, "")],
         "报价：A 方案（没有对应的公版），500 台需人工报价，5000 台需人工报价"),
        ("air_quality_monitor", {"quantity": {"status": "answered", "value": 1000}},
         [OptionSpec("A", "NW-AQ10", {"system_composition": "single_unit", "base_route": "white_label"}, ""),
          OptionSpec("B", "NW-SN03", {"system_composition": "hub_plus_nodes", "base_route": "new_design"}, "")],
         None),
    ],
)
def test_quote_text_manual(key, answers, specs, text):
    quote = assemble_quote(knowledge.archetypes()[key], answers, specs, knowledge.catalog(), knowledge.rules_file(), "zh")
    said = nodes._quote_text(quote, "zh")
    if text is not None:
        assert said == text
    else:
        assert said.startswith("报价：A 方案 NW-AQ10，1000 台 $") and said.endswith("；B 方案 NW-SN03，1000 台需人工报价")
        assert "16.00" not in said


def test_named_model_not_usable(fake):
    run = Run(fake)
    run.start("用 NW-CAM03_WIFI 做个定位手表，白牌，直接量产，500 台，固件我们自己的，室内也要能找到")
    state = run.state()
    notice = "客户提到的 NW-CAM03_WIFI 不是「GPS 定位器」这一类的公版，报价会从这一类现有的公版里挑。"
    assert state["archetype_key"] == "gps_tracker"
    assert state["messages"][1] == f"AI: {notice}" and state["messages"][2].startswith("AI: 报价")
    assert state["pending_notice"] is None


def test_named_model_usable_no_notice(fake):
    run = Run(fake)
    run.start("就用 pt30 做个定位手表，白牌，直接量产，500 台，固件我们自己的，室内也要能找到")
    assert run.state()["messages"][1].startswith("AI: 报价")


@pytest.mark.parametrize(
    "message, picked, notice",
    [
        ("要 NW-AQ10 那种", "gps_tracker",
         "客户提到的 NW-AQ10 不是「GPS 定位器」这一类的公版，报价会从这一类现有的公版里挑。"),
        ("要 NW-AQ10 那种", "air_quality_monitor", None),
        ("NW-CAM03_WIFI 能贴牌吗", "generic_hardware", fixed_text.text("notice_named", "zh", model="NW-CAM03_WIFI")),
    ],
)
def test_retrieve_named_notice(message, picked, notice):
    state = initial_state({"customer": message, "user": ""})
    state.update(archetype_draft=picked, archetype_key="gps_tracker")
    out = nodes.settle_archetype(state)
    assert out["archetype_key"] == picked
    assert out.get("pending_notice") == notice


def test_as_is_one_shot(fake):
    run = Run(fake)
    assert _waiting_for(run.start("定位器就要 pt30，不贴牌直接用，500 台")) == {"kind": "wait_quote_feedback"}
    assert fake.kinds() == ["first_message", "quote"]
    a = run.state()["quote"].options[0]
    assert a.model == "NW-PT30" and a.assumed == {} and a.manual_reason is None
    s = a.scenarios[0]
    assert (s.quantity, s.total_low_usd, s.total_high_usd) == (500, Decimal("15250.00"), Decimal("15250.00"))
    status = {ln.key: ln.status for ln in s.pricing.lines}
    assert status["certification"] == status["branding"] == status["tooling"] == "not_applicable"


def test_as_is_after_first_question(fake):
    run = Run(fake)
    assert _waiting_for(run.start("我要做个定位手表")) == {"kind": "wait_gap_reply", "keys": ["base_route", "quantity", "timeline"]}
    assert _waiting_for(run.answer("不贴牌直接用，500 台")) == {"kind": "wait_quote_feedback"}
    assert fake.kinds() == ["first_message", "gap_ask", "gap_reply", "quote"]


def test_as_is_unlisted_model(fake):
    fake.options = lambda archetype, answers: [OptionSpec("A", "NW-CAM03_WIFI", {}, "按价目表上的 NW-CAM03_WIFI 原样购买报价")]
    run = Run(fake)
    assert _waiting_for(run.start("NW-CAM03_WIFI 原样买，500 台")) == {"kind": "wait_quote_feedback"}
    state = run.state()
    assert state["archetype_key"] == "generic_hardware"
    assert state["answers"]["product_description"]["value"].startswith("NW-CAM03_WIFI (")
    assert state["messages"][1] == f"AI: {fixed_text.text('notice_named', 'zh', model='NW-CAM03_WIFI')}"
    s = state["quote"].options[0].scenarios[0]
    assert state["quote"].options[0].manual_reason is None
    assert (s.total_low_usd, s.total_high_usd) == (Decimal("19750.00"), Decimal("19750.00"))


def test_await_quote_feedback_carries_quote(fake):
    run = Run(fake)
    result = run.start(ONE_SHOT)
    value = result["__interrupt__"][0].value
    state = run.state()
    archetype = knowledge.archetypes()["gps_tracker"]
    assert value == {"kind": "wait_quote_feedback", "quote": state["quote_view"]}
    assert state["quote_view"] == quote_view(state["quote"], archetype, state["answers"], knowledge.catalog(), knowledge.rules_file(), "zh")
    assert fake.persisted[-1][0] == "quote" and fake.persisted[-1][1]["view"] == state["quote_view"]
    json.dumps(value)

    value = run.feedback("数量改成 800 台")["__interrupt__"][0].value
    assert [s["quantity"] for s in value["quote"]["options"][0]["scenarios"]] == [800]


def test_present_quote_written(fake):
    fake.present = lambda messages, view, notice: "按客户的需求拟了 2 个方案。\nA. NW-PT30: 公版贴牌"
    run = Run(fake)
    value = run.start(ONE_SHOT)["__interrupt__"][0].value
    state = run.state()
    assert state["messages"][-1] == "AI: 按客户的需求拟了 2 个方案。\nA. NW-PT30: 公版贴牌"
    assert value["quote"] == state["quote_view"] == fake.persisted[-1][1]["view"]


def test_notice_sent_as_is_before_questions(fake):
    run = Run(fake)
    run.start("你们能做智能手表吗")
    state = run.state()
    notice = fixed_text.text("notice_not_listed", "zh")
    assert state["messages"][-2] == f"AI: {notice}"
    assert fake.persisted[-1][1]["notice"] == notice and fake.notices_seen == [notice]
    assert state["pending_notice"] is None


def test_notice_sent_as_is_before_quote(fake):
    fake.options = lambda archetype, answers: [OptionSpec("A", "NW-CAM03_WIFI", {}, "按价目表上的 NW-CAM03_WIFI 原样购买报价")]
    fake.present = lambda messages, view, notice: "按客户的需求拟了 1 个方案。"
    run = Run(fake)
    run.start("NW-CAM03_WIFI 原样买，500 台")
    state = run.state()
    notice = fixed_text.text("notice_named", "zh", model="NW-CAM03_WIFI")
    assert state["messages"][1:] == [f"AI: {notice}", "AI: 按客户的需求拟了 1 个方案。"]
    assert fake.persisted[-1][1]["notice"] == notice and fake.notices_seen[-1] == notice


def test_notices_in_sales_language():
    state = initial_state({"customer": "We want something like NW-AQ10", "user": ""})
    state.update(archetype_draft="gps_tracker", archetype_key="gps_tracker")
    assert nodes.settle_archetype(state)["pending_notice"] == "客户提到的 NW-AQ10 不是「GPS 定位器」这一类的公版，报价会从这一类现有的公版里挑。"
    state = initial_state({"customer": "Can you make a smart watch?", "user": ""})
    state.update(archetype_draft="generic_hardware")
    assert nodes.settle_archetype(state)["pending_notice"] == fixed_text.TEXTS["notice_not_listed"]["zh"]


def test_english_fixed_texts():
    cjk = re.compile(r"[一-鿿]")
    for name, versions in fixed_text.TEXTS.items():
        assert not cjk.search(versions["en"]), name
    quote = assemble_quote(knowledge.archetypes()["generic_hardware"], {}, [OptionSpec("A", None, {}, "")],
                           knowledge.catalog(), knowledge.rules_file(), "zh")
    assert nodes._quote_text(quote, "en") == ("Quote: Option A (no matching standard model), 500 units: quoted by our engineer, "
                                              "5000 units: quoted by our engineer")


def test_english_customer_fixed_summary(fake):
    run = Run(fake)
    run.start("We want a tracking watch, white label, mass production, 500 units, our own firmware, indoor positioning too")
    last = run.state()["messages"][-1]
    assert last.startswith("AI: 报价：A 方案 NW-PT30，500 台 $") and " 到 $" in last
    assert ("options", "zh") in fake.languages and ("present", "zh") in fake.languages
    view = run.state()["quote_view"]
    assert view["archetype"]["name"] == "GPS 定位器"
    assert view["options"][0]["scenarios"][0]["lines"][0]["name"] == "认证费"


def test_progress_texts():
    graph_nodes = set(build_graph(make_checkpointer()).get_graph().nodes)
    assert set(fixed_text.PROGRESS) <= graph_nodes
    model_nodes = {
        "pick_archetype", "write_ai_message", "extract_answers", "answer_before_quote", "generate_options",
        "present_quote", "classify_quote_feedback", "answer_after_quote", "confirm_accept",
    }
    assert len(model_nodes) == 9
    assert model_nodes <= set(fixed_text.PROGRESS)
    assert fixed_text.progress("generate_options", "zh") == "正在挑选合适的方案…"
    assert fixed_text.progress("generate_options", "en") == "Finding suitable options…"
    assert fixed_text.progress("save_quote", "en") is None


def _answer_line(question):
    return f"AI: 回答：{question}"


def test_question_before_product(fake):
    run = Run(fake)
    assert _waiting_for(run.start("你们都做哪些产品")) == {"kind": "wait_product"}
    state = run.state()
    assert fake.question_calls == [("你们都做哪些产品", None, [])]
    assert fake.kinds() == ["first_message", "answer_before_quote", "product_ask"]
    assert state["messages"][:2] == ["Customer: 你们都做哪些产品", _answer_line("你们都做哪些产品")]
    assert state["pending_questions"] == []
    answered = {"text": "你们都做哪些产品", "asked_by": "customer", "kind": "question", "answer": "回答：你们都做哪些产品", "handoff": False}
    assert fake.persisted[1] == ("answer_before_quote", {"seq": 2, "text": "回答：你们都做哪些产品", "handoff": False, "questions": [answered]})
    assert state["asked_questions"] == [{**answered, "seq": 2}]


def test_question_while_asking_product(fake):
    run = Run(fake)
    first = run.start("你好，想问问价格")["__interrupt__"][0].value
    result = run.product("你们都做哪些产品")
    assert result["__interrupt__"][0].value == first
    state = run.state()
    assert state["product_asks_done"] == 1
    assert fake.kinds() == ["first_message", "product_ask", "product_reply", "answer_before_quote"]
    assert state["messages"][-2:] == ["Customer: 你们都做哪些产品", _answer_line("你们都做哪些产品")]

    assert _waiting_for(run.product("嗯")) == {"kind": "wait_product"}
    assert run.state()["product_asks_done"] == 2
    assert _waiting_for(run.product("我要做个定位手表"))["kind"] == "wait_gap_reply"
    rounds = [(k, p["round"]) for k, p in fake.persisted if k in ("product_ask", "product_reply")]
    assert rounds == [("product_ask", 1), ("product_reply", 1), ("product_reply", 1), ("product_ask", 2), ("product_reply", 2)]


def test_only_question_while_asking_requirements(fake):
    run = Run(fake)
    first = run.start("我要做个定位手表")["__interrupt__"][0].value
    result = run.answer("PT30 支持 LTE-M 吗")
    assert result["__interrupt__"][0].value == first
    state = run.state()
    assert state["gap_asks_done"] == 1
    assert fake.kinds() == ["first_message", "gap_ask", "gap_reply", "answer_before_quote"]
    assert state["messages"][-2:] == ["Customer: PT30 支持 LTE-M 吗", _answer_line("PT30 支持 LTE-M 吗")]

    run.answer("白牌，直接量产，500 台")
    rounds = [(k, p["round"]) for k, p in fake.persisted if k in ("gap_ask", "gap_reply")]
    assert rounds == [("gap_ask", 1), ("gap_reply", 1), ("gap_reply", 1), ("gap_ask", 2)]


def test_only_question_with_notice_asks_again(fake):
    run = Run(fake)
    run.start("我要做个定位手表")
    run.answer("NW-AQ10 能测甲醛吗")
    state = run.state()
    notice = "客户提到的 NW-AQ10 不是「GPS 定位器」这一类的公版，报价会从这一类现有的公版里挑。"
    assert fake.kinds() == ["first_message", "gap_ask", "gap_reply", "answer_before_quote", "gap_ask"]
    assert state["messages"][-3:-1] == [_answer_line("NW-AQ10 能测甲醛吗"), f"AI: {notice}"]
    assert fake.persisted[-1][1]["notice"] == notice and fake.persisted[-1][1]["round"] == 2
    assert state["gap_asks_done"] == 2 and state["pending_notice"] is None


def test_question_while_asking_requirements(fake):
    run = Run(fake)
    run.start("我要做个定位手表")
    result = run.answer("500 台，认证要多久")
    assert _waiting_for(result)["kind"] == "wait_gap_reply"
    state = run.state()
    assert fake.question_calls == [("认证要多久", "gps_tracker", [])]
    assert state["answers"]["quantity"] == {"status": "answered", "value": 500}
    assert fake.kinds() == ["first_message", "gap_ask", "gap_reply", "answer_before_quote", "gap_ask"]
    assert state["messages"][-2] == _answer_line("认证要多久") and state["messages"][-1].startswith("AI: ")
    assert state["pending_questions"] == [] and state["pending_output"] is None


def test_only_price_change_while_asking_requirements(fake):
    run = Run(fake)
    first = run.start("我要做个定位手表")["__interrupt__"][0].value
    result = run.answer("", "模具费按 8000 报")
    assert result["__interrupt__"][0].value == first
    state = run.state()
    assert fake.question_calls == []
    assert fake.kinds() == ["first_message", "gap_ask", "gap_reply", "answer_before_quote"]
    text = f"{PRICE_CHANGE_ANSWER}\n需要你找工程师确认：模具费按 8000 报"
    assert state["messages"][-2:] == ["Sales: 模具费按 8000 报", f"AI: {text}"]
    seq = len(state["messages"])
    assert state["asked_questions"] == [{"text": "模具费按 8000 报", "asked_by": "user", "kind": "price_change",
                                         "answer": PRICE_CHANGE_ANSWER, "handoff": True, "seq": seq}]
    assert state["pending_price_changes"] == [] and state["pending_questions"] == []


def test_answer_with_price_change_before_quote(fake):
    run = Run(fake)
    run.start("我要做个定位手表")
    assert _waiting_for(run.answer("白牌，直接量产，500 台", "单价给他打个九折"))["kind"] == "wait_gap_reply"
    state = run.state()
    assert state["answers"]["quantity"] == {"status": "answered", "value": 500}
    assert fake.kinds() == ["first_message", "gap_ask", "gap_reply", "answer_before_quote", "gap_ask"]
    assert state["messages"][-2] == f"AI: {PRICE_CHANGE_ANSWER}\n需要你找工程师确认：单价给他打个九折"
    assert state["asked_questions"][-1]["asked_by"] == "user" and state["asked_questions"][-1]["kind"] == "price_change"


def test_question_passed_to_analyze(fake):
    run = Run(fake)
    run.start("我要做个定位手表")
    run.answer("500 台，认证要多久")
    run.answer("不清楚")
    assert fake.in_question_calls == ["", "认证要多久", ""]


def test_question_in_first_message(fake):
    run = Run(fake)
    assert _waiting_for(run.start("我要做个定位手表，认证要多久"))["kind"] == "wait_gap_reply"
    assert fake.kinds() == ["first_message", "answer_before_quote", "gap_ask"]
    assert fake.understand_calls == ["gps_tracker"]


def test_question_then_quote(fake):
    run = Run(fake)
    message = "我要做个定位手表，白牌，直接量产，500 台，固件我们自己的，室内也要能找到，认证要多久"
    assert _waiting_for(run.start(message)) == {"kind": "wait_quote_feedback"}
    assert fake.kinds() == ["first_message", "answer_before_quote", "quote"]
    assert run.state()["messages"][1] == _answer_line("认证要多久")


def test_question_handoff(fake):
    run = Run(fake)
    run.start("我要做个定位手表")
    run.answer("白牌，直接量产，500 台，最快几周能交")
    kind, payload = next((k, p) for k, p in fake.persisted if k == "answer_before_quote")
    assert payload["handoff"] is True and payload["text"] == "回答：最快几周能交\n需要你找工程师确认：最快几周能交"
    assert payload["questions"] == [{"text": "最快几周能交", "asked_by": "customer", "kind": "question", "answer": "回答：最快几周能交", "handoff": True}]


def test_end_with_question_before_quote(fake):
    run = Run(fake)
    run.start("我要做个定位手表")
    assert _waiting_for(run.answer("算了，不需要了，交期多久")) is None
    assert fake.question_calls == [] and fake.kinds()[-1] == "goodbye"
    assert run.state()["pending_questions"] == []


def test_revise_with_question_answered_once(fake):
    run = Run(fake)
    run.start(ONE_SHOT)
    run.feedback("数量改成 800 台，认证费怎么这么贵")
    assert fake.answer_calls == [("认证费怎么这么贵", True)]
    assert fake.question_calls == []
    assert fake.kinds()[-3:] == ["quote_feedback", "answer_after_quote", "quote"]


def test_question_after_revision_asks(fake):
    run = Run(fake)
    run.start(ONE_SHOT)
    assert _waiting_for(run.feedback("其实要空气检测仪"))["kind"] == "wait_gap_reply"
    run.answer("PT30 支持 LTE-M 吗")
    assert fake.question_calls == [("PT30 支持 LTE-M 吗", "air_quality_monitor", ["NW-PT30"])]
    assert fake.kinds()[-2:] == ["answer_before_quote", "gap_ask"]


def test_handoff_quotes_both_columns_plain(fake, monkeypatch):
    monkeypatch.setitem(FEEDBACK, "再给一个不带蜂窝网络的方案\n按 1000 台也算一下", "revise")
    run = Run(fake)
    run.start(ONE_SHOT)
    run.feedback("再给一个不带蜂窝网络的方案", "按 1000 台也算一下")
    last = run.state()["messages"][-1]
    assert last.endswith("需要你找工程师确认：再给一个不带蜂窝网络的方案\n需要你找工程师确认：按 1000 台也算一下")
    asked = [(q["text"], q["asked_by"], q["handoff"]) for q in run.state()["asked_questions"]]
    assert asked == [("再给一个不带蜂窝网络的方案", "customer", True), ("按 1000 台也算一下", "user", True)]
