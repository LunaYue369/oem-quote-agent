from decimal import Decimal


def test_models_unique_across_catalogs(catalogs):
    seen = {}
    for name, data in catalogs.items():
        for p in data["products"]:
            assert p["model"] not in seen, f"{p['model']} 同时出现在 {seen.get(p['model'])} 和 {name}"
            seen[p["model"]] = name


def test_every_tier_key_present(catalogs):
    for name, data in catalogs.items():
        keys = [t["key"] for t in data["tiers"]]
        for p in data["products"]:
            assert list(p["prices_usd"]) == keys, f"{name} {p['model']}"


def test_prices_never_rise_with_quantity(catalogs):
    for name, data in catalogs.items():
        for p in data["products"]:
            values = [Decimal(v) for v in p["prices_usd"].values() if v is not None]
            assert values == sorted(values, reverse=True), f"{name} {p['model']}"
