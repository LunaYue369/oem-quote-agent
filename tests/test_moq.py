from quote_graph import llm, moq

CONFIG = llm.load_config("stance")
MESSAGES = ["Customer: We would like the NW-AT03 tracker, and we understand the standard minimum for logo and custom packaging is 1,000 units.",
            "AI: 还缺这几项……"]


def test_no_keyword_no_call(monkeypatch):
    monkeypatch.setattr(llm, "call_json", lambda *a, **k: (_ for _ in ()).throw(AssertionError("the model must not be called")))
    assert moq.read_moq(None, ["Customer: 首单 100 台", "AI: 起订量是多少？"], CONFIG) is None


def test_problems():
    said = moq._said(MESSAGES)
    assert moq._problems({"moq": 1000, "evidence": "Customer: the standard minimum for logo and custom packaging is 1,000 units"}, said) == []
    assert moq._problems({"moq": None, "evidence": ""}, said) == []
    assert moq._problems({"moq": 500, "evidence": "is 1,000 units"}, said) == ["moq 500 must appear in evidence 'is 1,000 units'"]
    assert moq._problems({"moq": 1000, "evidence": "还缺这几项"}, said) == ["evidence '还缺这几项' is not in what the customer or sales said"]
    assert moq._problems({"moq": 0, "evidence": "is 1,000 units"}, said) == ["moq must be greater than 0, got 0"]


def test_read_moq_retries_then_gives_up(monkeypatch):
    replies = iter([{"moq": 500, "evidence": "is 1,000 units"}, {"moq": 1000, "evidence": "is 1,000 units"}])
    monkeypatch.setattr(llm, "call_json", lambda *a, **k: next(replies))
    assert moq.read_moq(None, MESSAGES, CONFIG) == 1000
    monkeypatch.setattr(llm, "call_json", lambda *a, **k: {"moq": 500, "evidence": "is 1,000 units"})
    assert moq.read_moq(None, MESSAGES, CONFIG) is None


def test_below_moq():
    view = {"options": [{"scenarios": [{"quantity": 100}, {"quantity": 1000}]}, {"scenarios": [{"quantity": 100}, {"quantity": 1000}]}]}
    assert moq.below_moq(view, 1000) == [100]
    assert moq.below_moq(view, None) == [] and moq.below_moq(view, 50) == []
