import pytest

from i18n import lookup
from quote_graph import fixed_text

DEV = {"zh": "开发方式", "en": "Development type"}


@pytest.mark.parametrize(
    "language, lang",
    [
        ("zh", "zh"), ("zh-Hant", "zh"), (None, "zh"),
        ("en", "en"), ("en-GB", "en"),
        ("ja", "en"), ("es", "en"),
    ],
)
def test_resolve(language, lang):
    assert lookup.resolve(language) == lang


def test_pick():
    assert lookup.pick(DEV, "zh-Hant") == "开发方式"
    assert lookup.pick(DEV, "en") == "Development type"
    assert lookup.pick(DEV, "ja") == "Development type"
    assert fixed_text.text("goodbye", "es") == fixed_text.TEXTS["goodbye"]["en"]
    assert fixed_text.text("goodbye", None) == fixed_text.TEXTS["goodbye"]["zh"]
