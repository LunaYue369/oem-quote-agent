import pytest
import yaml

from quote_graph import knowledge

PRODUCTS_YAMLS = sorted((knowledge.KNOWLEDGE / "products").glob("*.yaml"))
SUPPLEMENTS_YAML = knowledge.KNOWLEDGE / "supplements" / "northwind.yaml"
CHIP_LINE = "Main chipset (inferred from the model name, not on the price list, pending supplier confirmation): Qualcomm QCX216"


def _raw_products():
    return {p["model"]: p for f in PRODUCTS_YAMLS for p in yaml.safe_load(f.read_text(encoding="utf-8"))["products"]}


def test_supplement_lines_follow_the_specs():
    raw = _raw_products()
    merged = {p["model"]: p for p in knowledge.catalog()["products"]}
    for model in ("CX216_MD", "CX216_DEV"):
        assert merged[model]["specs_raw"] == raw[model]["specs_raw"] + "\n" + CHIP_LINE
    assert merged["NW-PT30"]["specs_raw"] == raw["NW-PT30"]["specs_raw"]
    added = ("specs_raw", "price_source")
    for model, product in merged.items():
        assert {k: v for k, v in product.items() if k not in added} == {k: v for k, v in raw[model].items() if k not in added}
    for f in PRODUCTS_YAMLS:
        assert "Main chipset" not in f.read_text(encoding="utf-8")


def test_every_product_knows_its_price_source():
    merged = {p["model"]: p for p in knowledge.catalog()["products"]}
    seen = 0
    for f in PRODUCTS_YAMLS:
        one = yaml.safe_load(f.read_text(encoding="utf-8"))
        expected = {"file": one["source"]["file"].split("/")[-1], "file_date": one["source"]["file_date"]}
        for p in one["products"]:
            assert merged[p["model"]]["price_source"] == expected, p["model"]
            seen += 1
    assert seen == len(merged)
    assert merged["NW-TAG01"]["price_source"] == {"file": "tracker-price-list-2026-10-15.md", "file_date": "2026-10-15"}
    assert merged["NW-AT01"]["price_source"] == {"file": "asset-tracker-price-list-2026-11-05.md", "file_date": "2026-11-05"}
    assert merged["NW-PT30"]["price_source"] == {"file": "tracker-price-list-2026-06-30.md", "file_date": "2026-06-30"}


def test_unconfirmed_supplements_say_so():
    items = yaml.safe_load(SUPPLEMENTS_YAML.read_text(encoding="utf-8"))["supplements"]
    assert items
    for item in items:
        if not item["confirmed"]:
            assert "pending" in item["caveat"] and "confirmation" in item["caveat"], item


GOOD = {"model": "CX216_MD", "field": "key_components", "label": "Main chipset", "value": "Qualcomm QCX216", "zh": {"label": "主控平台", "value": "高通 QCX216"},
        "caveat": "inferred from the model name, pending supplier confirmation",
        "confirmed": False, "basis": "model name", "noted_on": "2026-11-13"}


@pytest.mark.parametrize(
    "item, message",
    [
        ({k: v for k, v in GOOD.items() if k != "caveat"}, "must be exactly"),
        ({**GOOD, "note": "x"}, "must be exactly"),
        ({**GOOD, "model": "CX216_MDD"}, "is not on the price list"),
        ({**GOOD, "value": "  "}, "has an empty field"),
        ({**GOOD, "confirmed": "no"}, "has an empty field"),
        ({**GOOD, "field": ""}, "has an empty field"),
        ({**GOOD, "zh": {"label": "主控平台"}}, "must have exactly label and value"),
        ({**GOOD, "zh": {"label": "主控平台", "value": " "}}, "must have exactly label and value"),
    ],
)
def test_bad_supplement_raises(monkeypatch, item, message):
    monkeypatch.setattr(knowledge, "_read", lambda path: {"supplements": [item]})
    with pytest.raises(ValueError, match=message):
        knowledge._supplement_lines({"CX216_MD", "NW-PT30"})


def test_unconfirmed_lines():
    assert knowledge.unconfirmed_supplement_lines() == {"".join(CHIP_LINE.split()).lower()}


def test_supplement_fields_are_spec_checked():
    checked = {f["key"] for a in knowledge.archetypes().values() for f in a["required_fields"] if f.get("spec_check")}
    by_model = knowledge.supplements_by_model()
    assert set(by_model) == {"CX216_MD", "CX216_DEV"}
    for items in by_model.values():
        for item in items:
            assert item["field"] in checked, item
            assert item["line"] == CHIP_LINE


def test_several_supplements_for_one_model(monkeypatch):
    second = {**GOOD, "label": "Firmware", "value": "SDK provided by the supplier", "caveat": "confirmed by the supplier by email", "confirmed": True}
    monkeypatch.setattr(knowledge, "_read", lambda path: {"supplements": [GOOD, second]})
    assert knowledge._supplement_lines({"CX216_MD"}) == {
        "CX216_MD": ["Main chipset (inferred from the model name, pending supplier confirmation): Qualcomm QCX216",
                     "Firmware (confirmed by the supplier by email): SDK provided by the supplier"]}
