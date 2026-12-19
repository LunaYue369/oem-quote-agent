import datetime as dt
import json
from decimal import Decimal

import pytest

from intake.gaps import Gap, Gaps
from persistence.jsonable import money, to_jsonable
from pricing.quote import Scenario
from pricing.tiers import TierPrice
from test_graph import ONE_SHOT, Fake, Run


@pytest.mark.parametrize(
    "amount, expect",
    [
        (Decimal("4200"), "4200.00"),
        (Decimal("76.00"), "76.00"),
        (Decimal("1.5"), "1.50"),
        (Decimal("0"), "0.00"),
    ],
)
def test_money(amount, expect):
    assert money(amount) == expect


def test_money_more_than_cents():
    with pytest.raises(ValueError, match="more than two decimal places"):
        money(Decimal("53.905"))


@pytest.mark.parametrize("value", [None, True, False, 0, 500, "", "NW-PT30"])
def test_plain_values_unchanged(value):
    assert to_jsonable(value) is value


def test_dataclass_dict_tuple():
    gaps = Gaps(
        gaps=[Gap(key="water_resistance", label="How waterproof it has to be", criticality="important", state="not_asked", affects=["unit_price"])],
        can_quote=True,
        next_questions=["water_resistance"],
        not_applicable=[],
    )
    assert to_jsonable(gaps) == {
        "gaps": [{"key": "water_resistance", "label": "How waterproof it has to be", "criticality": "important",
                  "state": "not_asked", "affects": ["unit_price"]}],
        "can_quote": True,
        "next_questions": ["water_resistance"],
        "not_applicable": [],
    }
    tier = TierPrice(model="NW-PT30", quantity=500, unit_price_usd=Decimal("76.00"), reached_tier="q500",
                     priced_tier="q500", flags=[])
    assert to_jsonable(tier)["unit_price_usd"] == "76.00"
    assert to_jsonable({"certification": (Decimal("8400.00"), Decimal("18000"))}) == {"certification": ["8400.00", "18000.00"]}


@pytest.mark.parametrize(
    "value, match",
    [
        (76.0, "float"),
        (dt.date(2026, 10, 10), "date"),
        ({"a", "b"}, "set"),
        ({500: "x"}, "dict keys must be strings"),
        ([{"ok": [1, 2.5]}], "float"),
    ],
)
def test_rejects(value, match):
    with pytest.raises(TypeError, match=match):
        to_jsonable(value)


def test_class_itself_rejected():
    with pytest.raises(TypeError):
        to_jsonable(TierPrice)


@pytest.mark.parametrize(
    "said, expect",
    [
        ([ONE_SHOT], [("A", "NW-PT30", False), ("B", "NW-PT30C", False)]),
        (["定位器就要 pt30，不贴牌直接用，500 台"], [("A", "NW-PT30", False), ("B", "NW-PT30C", False)]),
        (["我要做个定位手表", "剩下的你们看着办"], [("A", "NW-PT30", False), ("B", "NW-PT30C", False)]),
        (["你们能做智能手表吗", "剩下的你们看着办"], [("A", None, True)]),
    ],
)
def test_graph_quote(monkeypatch, said, expect):
    fake = Fake()
    fake.install(monkeypatch)
    run = Run(fake)
    run.start(said[0])
    for text in said[1:]:
        run.answer(text)

    out = to_jsonable(run.state()["quote"])
    assert json.loads(json.dumps(out, ensure_ascii=False)) == out
    assert [(o["key"], o["model"], o["manual_reason"] is not None) for o in out["options"]] == expect
    assert isinstance(out["final_gaps"]["gaps"], list)
    for option in out["options"]:
        for s in option["scenarios"]:
            if option["manual_reason"] is None:
                assert s["pricing"]["base"]["unit_price_usd"].count(".") == 1
                assert all(isinstance(v, list) and len(v) == 2 for v in s["range"]["one_time_rule_ranges"].values())
            else:
                assert s["pricing"] is None and s["total_low_usd"] is None


def test_one_shot_values(monkeypatch):
    fake = Fake()
    fake.install(monkeypatch)
    run = Run(fake)
    run.start(ONE_SHOT)
    scenario = to_jsonable(run.state()["quote"])["options"][0]["scenarios"][0]
    assert scenario["quantity"] == 500
    assert scenario["pricing"]["base"]["unit_price_usd"] == "30.50"
    lines = {line["key"]: line for line in scenario["pricing"]["lines"]}
    assert lines["certification"]["one_time_usd"] == "10700.00"
    assert lines["tooling"]["one_time_usd"] is None


def test_manual_with_reference():
    s = Scenario(quantity=500, pricing=None, range=None, total_low_usd=None, total_high_usd=None,
                 reference=TierPrice(model="NW-CAM03_WIFI", quantity=500, unit_price_usd=Decimal("23.00"),
                                     reached_tier="q500", priced_tier="q500", flags=[]))
    assert to_jsonable(s) == {
        "quantity": 500, "pricing": None, "range": None, "total_low_usd": None, "total_high_usd": None,
        "reference": {"model": "NW-CAM03_WIFI", "quantity": 500, "unit_price_usd": "23.00",
                      "reached_tier": "q500", "priced_tier": "q500", "flags": []},
        "manual_lines": [],
    }
