import html
import json
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def _sales_language_zh(monkeypatch):
    """The sample conversations in the tests are from a Chinese-speaking sales team."""
    from quote_graph import fixed_text

    monkeypatch.setattr(fixed_text, "SALES_LANGUAGE", "zh")


@pytest.fixture
def allow_real_llm():
    return True


@pytest.fixture(autouse=True)
def _no_real_llm(monkeypatch, request):
    if "allow_real_llm" in request.fixturenames:
        return
    from quote_graph import llm

    def no_llm():
        raise RuntimeError(
            "A test tried to build a real OpenAI client and was blocked by tests/conftest.py. "
            "Pass a scripted fake client or monkeypatch the function that calls the model; "
            "tests that really need the model must request the allow_real_llm fixture."
        )

    monkeypatch.setattr(llm, "build_llm_client", no_llm)


@pytest.fixture(autouse=True)
def _no_real_db(monkeypatch):
    from persistence import db

    def no_db(direct=False):
        raise RuntimeError(
            "A test tried to connect to the database and was blocked by tests/conftest.py. "
            "Monkeypatch the functions that write to the database (tests/test_graph.py replaces store.persist)."
        )

    monkeypatch.setattr(db, "connection_url", no_db)
PRODUCTS_DIR = ROOT / "knowledge" / "products"
SOURCES = ROOT / "knowledge" / "sources"

BASIS_SOURCES = {"products", "customer_intake", "partner_rfq", "supplier_rough", "reference_case", "judgment", "estimate"}

TEMPLATE_SOURCES = {
    "customer_intake": "customer-intake-form-v1.json",
    "partner_rfq": "partner-rfq-air-monitor-v1.json",
    "supplier_rough": "supplier-rough-quote-form-v1.json",
}


@pytest.fixture(scope="session")
def catalogs():
    files = sorted(PRODUCTS_DIR.glob("*.yaml"))
    assert files, "no price list found under knowledge/products/"
    return {f.stem: yaml.safe_load(f.read_text(encoding="utf-8")) for f in files}


@pytest.fixture(scope="session")
def merged_catalog(catalogs):
    first = next(iter(catalogs.values()))
    return {"tiers": first["tiers"], "products": [p for data in catalogs.values() for p in data["products"]]}


@pytest.fixture(scope="session")
def products(catalogs):
    flat = {}
    for name, data in catalogs.items():
        for p in data["products"]:
            flat[p["model"]] = {**p, "catalog": name}
    return flat


def _squash(text):
    return re.sub(r"\s+", " ", text).strip()


@pytest.fixture(scope="session")
def templates():
    out = {}
    for src, name in TEMPLATE_SOURCES.items():
        data = json.loads((SOURCES / name).read_text(encoding="utf-8"))
        prose = list(data.get("notes", [])) + ([data["footer"]] if data.get("footer") else [])
        out[src] = {"items": data["items"], "prose": prose}
    return out


@pytest.fixture(scope="session")
def reference_case_text():
    raw = (SOURCES / "reference-case-heron.md").read_text(encoding="utf-8")
    raw = re.sub(r"<(script|style)\b.*?</\1>", " ", raw, flags=re.S)
    return _squash(html.unescape(re.sub(r"<[^>]+>", " ", raw)))


def _all_basis(node, path="$"):
    found = []
    if isinstance(node, dict):
        for k, v in node.items():
            if k == "basis":
                found.extend((f"{path}.basis[{i}]", b) for i, b in enumerate(v))
            else:
                found.extend(_all_basis(v, f"{path}.{k}"))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            found.extend(_all_basis(v, f"{path}[{i}]"))
    return found


@pytest.fixture(scope="session")
def check_basis(products, templates, reference_case_text):

    def check(node):
        entries = _all_basis(node)
        for where, b in entries:
            src = b["source"]
            assert src in BASIS_SOURCES, f"{where} unknown source type: {src}"
            if src in TEMPLATE_SOURCES:
                t = templates[src]
                ok = b["quote"] in t["items"] or any(b["quote"] in para for para in t["prose"])
                assert ok, f"{where} not found in {TEMPLATE_SOURCES[src]}: {b['quote']}"
            elif src == "reference_case":
                assert _squash(b["quote"]) in reference_case_text, f"{where} sentence not found in the Heron reference case: {b['quote']}"
            elif src == "products":
                for m in b["models"]:
                    assert m in products, f"{where} model {m} not found in knowledge/products/"
                    if "spec_contains" in b:
                        spec = _squash(products[m]["specs_raw"])
                        assert _squash(b["spec_contains"]) in spec, f"{where} not found in the spec of {m}: {b['spec_contains']}"
            elif src == "judgment":
                assert b.get("reason"), f"{where} judgment entries need a reason"
            elif src == "estimate":
                assert b.get("reason"), f"{where} estimate entries need a reason"
                assert b.get("params"), f"{where} estimate entries need params listing the estimated parameters"
        return len(entries)

    return check
