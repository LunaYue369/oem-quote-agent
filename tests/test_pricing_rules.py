from decimal import Decimal, InvalidOperation
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
KNOWLEDGE = ROOT / "knowledge"

AFFECTS = {"unit_price", "nre", "tooling", "certification", "lead_time"}

METHOD_PARAMS = {
    "per_market_fixed": {"usd_by_market", "market_by_certification"},
    "setup_plus_unit_price_add": {"setup_usd", "unit_price_add_usd"},
    "fixed_by_route": {"usd_by_route"},
    "surcharge_pct": {"surcharge_pct", "normal_weeks_by_stage"},
}

KEYED_PARAMS = {
    "usd_by_market": ("target_markets", "all"),
    "market_by_certification": ("certifications", "all"),
    "usd_by_route": ("base_route", "subset"),
    "normal_weeks_by_stage": ("stage", "all"),
}

NON_MONEY_PARAMS = {"market_by_certification"}


def _money_params(params):
    return {k: v for k, v in params.items() if k not in NON_MONEY_PARAMS}


@pytest.fixture(scope="module")
def rules_file():
    return yaml.safe_load((KNOWLEDGE / "pricing" / "pricing_rules.yaml").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def field_options():
    out = {}
    for f in sorted((KNOWLEDGE / "archetypes").glob("*.yaml")):
        a = yaml.safe_load(f.read_text(encoding="utf-8"))
        out[a["key"]] = {fl["key"]: [o["value"] for o in fl.get("options", [])] for fl in a["required_fields"]}
    return out


def _leaf_values(node):
    if isinstance(node, dict):
        return [v for x in node.values() for v in _leaf_values(x)]
    return [node]


def _leaf_paths(node, prefix=""):
    out = {}
    for k, v in node.items():
        path = f"{prefix}{k}"
        if isinstance(v, dict):
            out.update(_leaf_paths(v, f"{path}."))
        else:
            out[path] = v
    return out


def _estimated_params(section):
    return {p for b in section["basis"] if b["source"] == "estimate" for p in b["params"]}


def _is_number_or_null(v):
    if v is None:
        return True
    if not isinstance(v, str):
        return False
    try:
        Decimal(v)
    except InvalidOperation:
        return False
    return True


def test_basis_quotes_exist(rules_file, check_basis):
    assert check_basis(rules_file) > 0


def test_every_rule_has_basis(rules_file):
    for r in rules_file["rules"]:
        assert r.get("basis"), f"{r['key']} 没写出处"
    assert rules_file["unit_cost"].get("basis")
    assert rules_file["margin_floor"].get("basis")
    assert rules_file["fx"].get("basis")


def test_rule_keys_unique(rules_file):
    keys = [r["key"] for r in rules_file["rules"]]
    assert len(keys) == len(set(keys))


def test_rule_format(rules_file, field_options):
    for r in rules_file["rules"]:
        k = r["key"]
        assert set(r["affects"]) <= AFFECTS, k
        assert r["method"] in METHOD_PARAMS, f"{k} 的 method 不认识：{r['method']}"
        assert set(r["params"]) == METHOD_PARAMS[r["method"]], f"{k} 的参数跟 {r['method']} 规定的不一致"
        for v in _leaf_values(_money_params(r["params"])):
            assert _is_number_or_null(v), f"{k} 的参数只能是 null 或带引号的数，收到 {v!r}"

        for archetype, fields in field_options.items():
            for field in r["reads"]:
                assert field in fields, f"{k} 读 {field}，但品类 {archetype} 里没有这个字段"

            for field, values in r.get("applies_when", {}).items():
                assert field in r["reads"], f"{k} 的 applies_when 用了 {field}，但 reads 里没列"
                assert set(values) <= set(fields[field]), f"{k} 的 applies_when 里有 {archetype}.{field} 没有的选项"

            for field, reasons in r.get("not_charged_when", {}).items():
                assert field in r["reads"], f"{k} 的 not_charged_when 用了 {field}，但 reads 里没列"
                assert reasons and set(reasons) <= set(fields[field]), f"{k} 的 not_charged_when 里有 {archetype}.{field} 没有的选项"
                assert all(isinstance(v, str) and v.strip() for v in reasons.values()), f"{k} 的 not_charged_when 每个值后面要写一句说明"

            for p, sub in r["params"].items():
                if p not in KEYED_PARAMS:
                    continue
                field, mode = KEYED_PARAMS[p]
                assert field in r["reads"], f"{k} 的 {p} 按 {field} 分，但 reads 里没列"
                if mode == "all":
                    assert list(sub) == fields[field], f"{k}.{p} 的键要跟 {archetype}.{field} 的选项一样、顺序也一样"
                else:
                    assert set(sub) <= set(fields[field]), f"{k}.{p} 有 {archetype}.{field} 没有的选项"


def test_certification_markets(rules_file):
    for r in rules_file["rules"]:
        if r["method"] != "per_market_fixed":
            continue
        markets = set(r["params"]["usd_by_market"])
        for item, market in r["params"]["market_by_certification"].items():
            assert market is None or market in markets, f"{r['key']} 的认证项目 {item} 对到 {market!r}，usd_by_market 里没有"


def test_optional_reads_have_no_condition(rules_file):
    from pricing.apply import OPTIONAL_READS

    for r in rules_file["rules"]:
        assert not set(r.get("applies_when", {})) & set(OPTIONAL_READS), r["key"]


def _sections_with_values(rules_file):
    out = [(r["key"], _leaf_paths(_money_params(r["params"])), _estimated_params(r)) for r in rules_file["rules"]]
    for name in ("unit_cost", "margin_floor"):
        sec = rules_file[name]
        out.append((name, {k: v for k, v in sec.items() if k != "basis"}, _estimated_params(sec)))
    fx = rules_file["fx"]
    out.append(("fx", {k: fx[k] for k in ("cny_per_usd", "valid_days")}, _estimated_params(fx)))
    ec = rules_file["estimate_classes"]
    out.append(("estimate_classes", _leaf_paths({k: v for k, v in ec.items() if k != "basis"}), _estimated_params(ec)))
    return out


def test_display_format(rules_file):
    for r in rules_file["rules"]:
        for key in ("display", "unit_display"):
            if key not in r:
                continue
            d = r[key]
            assert isinstance(d, dict) and set(d) == {"zh", "en"}, f"{r['key']} 的 {key} 要刚好有 zh、en，收到 {d!r}"
            assert all(isinstance(t, str) and t and t == t.strip() for t in d.values()), f"{r['key']} 的 {key} 不能空：{d!r}"
        assert "display" in r, f"{r['key']} 没有 display"
        adds_to_unit = r["method"] in ("setup_plus_unit_price_add", "surcharge_pct")
        assert ("unit_display" in r) == adds_to_unit, f"{r['key']} 的 method 是 {r['method']}，unit_display 有没有不对"


def test_estimates_are_marked(rules_file):
    for name, values, estimated in _sections_with_values(rules_file):
        for path in estimated:
            assert path in values, f"{name} 的 estimate 列了 {path}，但参数里没有这个位置"
            assert values[path] is not None, f"{name}.{path} 标成估的，但它是 null"
        for path, v in values.items():
            if v is not None:
                assert path in estimated, f"{name}.{path} 有数 {v!r}，但没在 estimate 的 params 里标出来"


def test_estimate_classes_format(rules_file):
    ec = rules_file["estimate_classes"]
    assert set(ec) == {"class_5", "class_4", "class_3", "basis"}
    widths = {}
    for cls in ("class_5", "class_4", "class_3"):
        assert set(ec[cls]) == {"low_pct", "high_pct"}, cls
        lo, hi = ec[cls]["low_pct"], ec[cls]["high_pct"]
        assert _is_number_or_null(lo) and _is_number_or_null(hi) and lo is not None and hi is not None, cls
        lo, hi = Decimal(lo), Decimal(hi)
        assert 0 < lo < 100 and 0 < hi, cls
        assert hi > lo, f"{cls} 的高侧要比低侧宽"
        widths[cls] = (lo, hi)
    for side in (0, 1):
        assert widths["class_5"][side] > widths["class_4"][side] > widths["class_3"][side], "级别越粗要越宽"


def test_margin_floor_and_fx_format(rules_file):
    assert _is_number_or_null(rules_file["unit_cost"]["pct_of_list_price"])
    assert _is_number_or_null(rules_file["margin_floor"]["min_margin_pct"])
    fx = rules_file["fx"]
    assert (fx["base"], fx["quote"]) == ("CNY", "USD")
    assert _is_number_or_null(fx["cny_per_usd"])
    assert (fx["cny_per_usd"] is None) == (fx["as_of"] is None) == (fx["valid_days"] is None)
