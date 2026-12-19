import re
from decimal import Decimal
from pathlib import Path

import pytest
import yaml

from intake.answers import VALUE_TYPES, _check_value
from tests.conftest import _all_basis

ROOT = Path(__file__).resolve().parent.parent
KNOWLEDGE = ROOT / "knowledge"

CRITICALITY = {"blocking", "important", "optional"}
AFFECTS = {"unit_price", "nre", "tooling", "certification", "lead_time"}

CASE_STATUS = {"initial_quote_not_accepted", "planning_frame_not_commitment", "supplier_quote_unsplit"}

PRICING_READS = {
    "base_route": "single_choice",
    "stage": "single_choice",
    "quantity": "integer_or_range",
    "target_markets": "multi_choice",
    "certification_owner": "single_choice",
    "certifications": "multi_choice",
    "industrial_design_owner": "single_choice",
    "timeline": "weeks",
}

ARCHETYPE_FILES = sorted((KNOWLEDGE / "archetypes").glob("*.yaml"))


@pytest.fixture(scope="module", params=ARCHETYPE_FILES, ids=lambda p: p.stem)
def archetype(request):
    return yaml.safe_load(request.param.read_text(encoding="utf-8"))


def test_has_archetypes():
    assert ARCHETYPE_FILES, "knowledge/archetypes/ 下一个品类都没有"


def test_has_description(archetype):
    assert isinstance(archetype.get("description"), str) and archetype["description"].strip(), archetype["key"]
    assert archetype["scope"]["includes"] and archetype["scope"]["excludes"], archetype["key"]


def test_basis_quotes_exist(archetype, check_basis):
    assert check_basis(archetype) > 0


def test_base_products_exist(archetype, products):
    if archetype.get("fallback"):
        assert archetype["base_products"] == [], "兜底大类不该有公版"
    else:
        assert archetype["base_products"], f"{archetype['key']} 一个公版都没有"
    for g in archetype["base_products"]:
        for m in g["models"]:
            assert m in products, f"base_products 里的 {m} 不在 knowledge/products/"


def test_basis_models_in_base_products(archetype):
    base = {m for g in archetype["base_products"] for m in g["models"]}
    for where, b in _all_basis(archetype):
        if b["source"] == "products":
            outside = [m for m in b["models"] if m not in base]
            assert not outside, f"{archetype['key']} {where} 引用的 {outside} 不是本品类 base_products 里的公版"


def test_base_products_disjoint():
    owner = {}
    for p in ARCHETYPE_FILES:
        a = yaml.safe_load(p.read_text(encoding="utf-8"))
        for g in a["base_products"]:
            for m in g["models"]:
                assert m not in owner, f"{m} 同时是 {owner[m]} 和 {a['key']} 的公版"
                owner[m] = a["key"]


def test_one_fallback():
    all_ = [yaml.safe_load(p.read_text(encoding="utf-8")) for p in ARCHETYPE_FILES]
    flagged = [a["key"] for a in all_ if "fallback" in a]
    assert len(flagged) == 1, f"写了 fallback 的品类要刚好一个，现在是 {flagged}"
    assert next(a for a in all_ if "fallback" in a)["fallback"] is True


def test_fallback_shares_options():
    all_ = {a["key"]: a for a in (yaml.safe_load(p.read_text(encoding="utf-8")) for p in ARCHETYPE_FILES)}
    fallback = next(a for a in all_.values() if a.get("fallback"))
    for f in fallback["required_fields"]:
        for other in all_.values():
            if other is fallback:
                continue
            same = next((o for o in other["required_fields"] if o["key"] == f["key"]), None)
            if same is None:
                continue
            assert same["value_type"] == f["value_type"], f"{f['key']} 在 {other['key']} 里类型不一样"
            assert [o["value"] for o in same.get("options", [])] == [o["value"] for o in f.get("options", [])], (
                f"{f['key']} 在 {other['key']} 里选项不一样"
            )


def test_required_fields_format(archetype):
    keys = [f["key"] for f in archetype["required_fields"]]
    assert len(keys) == len(set(keys)), "required_fields 有重复的 key"
    for f in archetype["required_fields"]:
        assert f["criticality"] in CRITICALITY, f["key"]
        assert set(f["affects"]) <= AFFECTS, f["key"]
        assert f.get("basis"), f"{f['key']} 没写出处"
        if f["criticality"] != "optional":
            assert f.get("why"), f"{f['key']} 缺 why"
            assert f.get("when_unknown"), f"{f['key']} 缺 when_unknown"
        values = [o["value"] for o in f.get("options", [])]
        assert len(values) == len(set(values)), f"{f['key']} 有重复的选项"

        assert f.get("value_type") in VALUE_TYPES, f"{f['key']} 的 value_type 不对：{f.get('value_type')}"
        is_choice = f["value_type"] in ("single_choice", "multi_choice")
        assert bool(values) == is_choice, f"{f['key']} 是 {f['value_type']}，选项 {values} 对不上"


def test_manual_quote_format(archetype):
    if not archetype["base_products"]:
        assert "manual_quote" in archetype, f"{archetype['key']} 没有公版，要写 manual_quote"
    if "manual_quote" in archetype:
        _check_display(archetype["manual_quote"], f"{archetype['key']} 的 manual_quote")
    for f in archetype["required_fields"]:
        for o in f.get("options", []):
            if "manual_quote" in o:
                _check_display(o["manual_quote"], f"{f['key']}={o['value']} 的 manual_quote")


def _check_display(d, where):
    assert isinstance(d, dict) and set(d) == {"zh", "en"}, f"{where} 要刚好有 zh、en，收到 {d!r}"
    for lang, text in d.items():
        assert isinstance(text, str) and text and text == text.strip(), f"{where} 的 {lang} 不能空、前后不能有空白：{text!r}"


def test_display_format(archetype):
    _check_display(archetype.get("display"), archetype["key"])
    for g in archetype["base_products"]:
        _check_display(g.get("display"), f"{archetype['key']} 的分组 {g['group']}")
    for lang in ("zh", "en"):
        names = [f["display"][lang] for f in archetype["required_fields"] if "display" in f]
        assert len(names) == len(set(names)), f"{archetype['key']} 的项目名有重复（{lang}）：{names}"
    for f in archetype["required_fields"]:
        where = f"{archetype['key']}.{f['key']}"
        _check_display(f.get("display"), where)
        for o in f.get("options") or []:
            _check_display(o.get("display"), f"{where}.{o['value']}")
            assert "你" not in o["display"]["zh"], f"{where}.{o['value']} 的中文选项名在销售页上，写「客户」不写「你」"
            assert not re.search(r"\byour?\b", o["display"]["en"], re.I), f"{where}.{o['value']} 的英文选项名写 the customer，不写 you"
            for lang, sep in (("zh", "；"), ("en", ";")):
                assert sep not in o["display"][lang], f"{where}.{o['value']} 的选项名（{lang}）不能有分号"
        for lang in ("zh", "en"):
            names = [o["display"][lang] for o in f.get("options") or []]
            assert len(names) == len(set(names)), f"{where} 的选项名有重复（{lang}）：{names}"


def test_spec_check_format(archetype):
    for f in archetype["required_fields"]:
        if "spec_check" in f:
            assert f["spec_check"] is True, f"{archetype['key']} {f['key']} 的 spec_check 只能写 true"
            assert archetype["base_products"], f"{archetype['key']} 没有公版，不许写 spec_check"


def test_part_check_and_no_spec_check_format(archetype):
    for f in archetype["required_fields"]:
        where = f"{archetype['key']} {f['key']}"
        if "part_check" in f:
            assert f["part_check"] is True, f"{where} 的 part_check 只能写 true"
            assert f.get("spec_check") is True and f["value_type"] == "text", f"{where} 写了 part_check，要是 spec_check 的文字题"
        for o in f.get("options", []):
            if "no_spec_check" in o:
                assert o["no_spec_check"] is True, f"{where}={o['value']} 的 no_spec_check 只能写 true"
                assert f.get("spec_check") is True and f["value_type"] == "single_choice", (
                    f"{where}={o['value']} 写了 no_spec_check，这一项要是 spec_check 的单选题")


def test_allow_zero_format(archetype):
    for f in archetype["required_fields"]:
        if "allow_zero" in f:
            where = f"{archetype['key']} {f['key']}"
            assert f["allow_zero"] is True, f"{where} 的 allow_zero 只能写 true"
            assert f["value_type"] == "integer", f"{where} 写了 allow_zero，value_type 要是 integer"


def test_record_only_format(archetype):
    for f in archetype["required_fields"]:
        if "record_only" in f:
            where = f"{archetype['key']} {f['key']}"
            assert f["record_only"] is True, f"{where} 的 record_only 只能写 true"
            assert f["criticality"] == "optional", f"{where} 写了 record_only，criticality 要是 optional"
            assert "default" not in f, f"{where} 写了 record_only，不能有 default"


def test_ask_before_quote_format(archetype):
    for f in archetype["required_fields"]:
        if "ask_before_quote" in f:
            where = f"{archetype['key']} {f['key']}"
            assert f["ask_before_quote"] is True, f"{where} 的 ask_before_quote 只能写 true"
            assert f["criticality"] == "important", f"{where} 写了 ask_before_quote，criticality 要是 important"
            assert f.get("default", {}).get("kind") == "value", f"{where} 写了 ask_before_quote，要有写得出值的 default"


def test_requires_format(archetype):
    fields = {f["key"]: f for f in archetype["required_fields"]}
    for f in archetype["required_fields"]:
        for o in f.get("options", []):
            for r in o.get("requires", []):
                where = f"{archetype['key']} {f['key']}={o['value']} 的 requires"
                assert set(r) == {"field", "values", "reason"}, f"{where} 只能有 field、values、reason"
                target = fields.get(r["field"])
                assert target and target["value_type"] == "single_choice", f"{where} 的 {r['field']} 要是本品类的单选题"
                assert r["values"] and set(r["values"]) <= {x["value"] for x in target["options"]}, f"{where} 有 {r['field']} 没有的选项"
                assert r["reason"].strip(), f"{where} 要写 reason"


def test_ask_when_format(archetype):
    seen = {}
    for f in archetype["required_fields"]:
        for cond_key, allowed in f.get("ask_when", {}).items():
            assert cond_key in seen, f"{f['key']} 的 ask_when 用了 {cond_key}，它得在 {f['key']} 前面"
            cond = seen[cond_key]
            assert cond["value_type"] == "single_choice", f"{f['key']} 的 ask_when 只能挂在单选题上"
            options = [o["value"] for o in cond["options"]]
            assert allowed and set(allowed) <= set(options), f"{f['key']} 的 ask_when 有 {cond_key} 没有的选项"
        seen[f["key"]] = f


DEFAULT_KEYS = {
    "value": {"kind", "value"},
    "by_field": {"kind", "field", "values"},
    "range": {"kind", "min", "max"},
    "split": {"kind", "values"},
    "none": {"kind"},
    "unresolved": {"kind", "reason"},
}


def test_default_format(archetype):
    seen = {}
    for f in archetype["required_fields"]:
        k = f["key"]
        assert ("default" in f) == ("when_unknown" in f), f"{k} 的 default 和 when_unknown 要么都有要么都没有"
        d = f.get("default")
        if d is not None:
            assert d.get("kind") in DEFAULT_KEYS, f"{k} 的 default.kind 不认识：{d.get('kind')}"
            assert set(d) == DEFAULT_KEYS[d["kind"]], f"{k} 的 default 是 {d['kind']}，键对不上：{sorted(d)}"

            if d["kind"] == "value":
                assert _check_value(f, d["value"]) is None, f"{k} 的 default.value 格式不对"

            elif d["kind"] == "by_field":
                dep = seen.get(d["field"])
                assert dep is not None, f"{k} 的 default 跟着 {d['field']}，它得在 {k} 前面"
                assert dep["value_type"] == "single_choice", f"{k} 的 default 只能跟着单选题"
                assert list(d["values"]) == [o["value"] for o in dep["options"]], f"{k} 的 default.values 要列全 {d['field']} 的选项"
                for v in d["values"].values():
                    assert v is None or _check_value(f, v) is None, f"{k} 的 default.values 里有格式不对的值 {v!r}"

            elif d["kind"] == "range":
                assert f["value_type"] == "integer_or_range", f"{k} 不是 integer_or_range，不能给范围"
                assert _check_value(f, d["min"]) is None and _check_value(f, d["max"]) is None, k
                assert d["min"] < d["max"], k

            elif d["kind"] == "split":
                assert f["value_type"] == "single_choice", f"{k} 不是单选，不能分方案"
                assert len(d["values"]) >= 2 and len(set(d["values"])) == len(d["values"]), k
                assert all(_check_value(f, v) is None for v in d["values"]), f"{k} 的 default.values 有不是选项的值"

            elif d["kind"] == "unresolved":
                assert d["reason"], f"{k} 的 default 是 unresolved，要写 reason"
        seen[k] = f


def test_pricing_reads_types(archetype):
    types = {f["key"]: f["value_type"] for f in archetype["required_fields"]}
    for key, vt in PRICING_READS.items():
        assert types.get(key) == vt, f"pricing/apply.py 按 {vt} 读 {key}，品类里是 {types.get(key)}"


def _all_cases(node):
    if isinstance(node, dict):
        found = [node] if "case" in node else []
        for v in node.values():
            found.extend(_all_cases(v))
        return found
    if isinstance(node, list):
        return [c for v in node for c in _all_cases(v)]
    return []


def test_cases_have_status(archetype):
    for case in _all_cases(archetype["baseline"]):
        assert case.get("status") in CASE_STATUS, f"{case['case']} 的 status 不对：{case.get('status')}"
        assert case.get("basis"), f"{case['case']} 没写出处"


def test_quote_line_items_verbatim(archetype, templates):
    if "quote_line_items" in archetype:
        assert archetype["quote_line_items"] == templates["partner_rfq"]["items"]


def test_nre_cases_add_up(archetype):
    for case in archetype["baseline"]["nre"]["cases"]:
        total = sum(Decimal(i["usd"]) for i in case["items"])
        assert total == Decimal(case["total_usd"]), case["case"]
    assert archetype["baseline"]["nre"]["sample_size"] == len(archetype["baseline"]["nre"]["cases"])


def test_skip_when_format(archetype):
    fields = {f["key"]: f for f in archetype["required_fields"]}
    for f in archetype["required_fields"]:
        for cond_key, skip in f.get("skip_when", {}).items():
            assert cond_key in fields and cond_key != f["key"], f"{f['key']} 的 skip_when 用了 {cond_key}"
            cond = fields[cond_key]
            assert cond["value_type"] == "single_choice", f"{f['key']} 的 skip_when 只能挂在单选题上"
            assert skip and set(skip) <= {o["value"] for o in cond["options"]}, f"{f['key']} 的 skip_when 有 {cond_key} 没有的选项"
        if "skip_value" in f:
            assert f.get("skip_when"), f"{f['key']} 写了 skip_value 却没有 skip_when"
            assert f["skip_value"] in {o["value"] for o in f.get("options", [])}, f"{f['key']} 的 skip_value 不是它的选项"
