from decimal import Decimal

from db_fakes import FakeCursor, quote_and_view

from persistence import quote_options_db


def test_insert_options(monkeypatch):
    quote, _ = quote_and_view(monkeypatch)
    cur = FakeCursor()
    assert quote_options_db.insert_options(cur, "q-002", quote) == 2
    rows = [params for _, params in cur.executed]
    assert [(r[0], r[1], r[2], r[3]) for r in rows] == [("q-002", "A", 1, "NW-PT30"), ("q-002", "B", 2, "NW-PT30C")]
    assert rows[0][4] == quote.options[0].why and rows[0][5] is None
    scenario = rows[0][10].obj[0]
    assert scenario["quantity"] == 500
    assert scenario["pricing"]["base"]["unit_price_usd"] == f"{quote.options[0].scenarios[0].pricing.base.unit_price_usd:.2f}"
    assert isinstance(quote.options[0].scenarios[0].pricing.base.unit_price_usd, Decimal)
