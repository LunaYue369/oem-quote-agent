from pathlib import Path

import pytest
import yaml

from intake.changes import AFFECTS, compute_changes

ARCHETYPES = Path(__file__).resolve().parent.parent / "knowledge" / "archetypes"


def _load(name):
    return yaml.safe_load((ARCHETYPES / f"{name}.yaml").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def tracker():
    return _load("gps_tracker")


@pytest.fixture(scope="module")
def monitor():
    return _load("air_quality_monitor")


def _a(value):
    return {"status": "answered", "value": value}


UNKNOWN = {"status": "unknown"}


def _diff(archetype, old, new):
    return compute_changes(archetype, old, archetype, new)


def test_no_change(tracker):
    answers = {"quantity": _a(300), "target_markets": UNKNOWN}
    c = _diff(tracker, answers, dict(answers))
    assert (c.changed, c.affects, c.needs_regenerate) == ([], [], False)


def test_several_changes(tracker):
    old = {"base_route": _a("white_label"), "quantity": _a(300), "target_markets": UNKNOWN,
           "target_unit_price": _a("$60 以内")}
    new = {"base_route": _a("white_label"), "quantity": _a(1000), "target_markets": _a(["us", "eu"]),
           "target_unit_price": _a("$50 以内")}
    c = _diff(tracker, old, new)
    assert c.archetype_changed is False
    assert c.changed == ["quantity", "target_markets", "target_unit_price"]
    assert c.affects == ["unit_price", "certification", "lead_time"]
    assert c.needs_regenerate is True


@pytest.mark.parametrize(
    "old, new",
    [
        (None, _a(300)),
        (None, UNKNOWN),
        (UNKNOWN, _a(300)),
        (_a(300), _a(1000)),
        (_a({"min": 500, "max": 1000}), _a(800)),
        (_a(800), _a({"min": 500, "max": 1000})),
        (_a({"min": 500, "max": 1000}), _a({"min": 500, "max": 2000})),
    ],
)
def test_counts_as_change(tracker, old, new):
    c = _diff(tracker, {} if old is None else {"quantity": old}, {"quantity": new})
    assert c.changed == ["quantity"]
    assert c.affects == ["unit_price"]


def test_same_range_is_no_change(tracker):
    c = _diff(tracker, {"quantity": _a({"min": 500, "max": 1000})}, {"quantity": _a({"max": 1000, "min": 500})})
    assert c.changed == [] and not c.needs_regenerate


def test_multi_choice_order_ignored(tracker):
    c = _diff(tracker, {"target_markets": _a(["us", "eu"])}, {"target_markets": _a(["eu", "us"])})
    assert c.changed == []


def test_change_without_affects(tracker):
    c = _diff(tracker, {"target_unit_price": _a("$60 以内")}, {"target_unit_price": _a("$50 以内")})
    assert c.changed == ["target_unit_price"]
    assert (c.affects, c.needs_regenerate) == ([], False)


def test_unknown_to_unknown(tracker):
    c = _diff(tracker, {"stage": UNKNOWN}, {"stage": UNKNOWN})
    assert c.changed == []


def test_archetype_changed(tracker, monitor):
    c = compute_changes(tracker, {"quantity": _a(300)}, monitor, {"quantity": _a(300)})
    assert c.archetype_changed is True
    assert c.changed == []
    assert c.affects == list(AFFECTS)
    assert c.needs_regenerate is True


def test_affects_cover_archetypes(tracker, monitor):
    for a in (tracker, monitor):
        for f in a["required_fields"]:
            assert set(f["affects"]) <= set(AFFECTS), f["key"]
