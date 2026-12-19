import pytest

from quote_graph import named

TRACKER_MODELS = ["NW-PT20B", "NW-PT30C", "NW-PT40A", "NW-PT40B", "NW-PT20", "NW-PT30", "NW-TAG01", "NW-TAG02",
                  "NW-AT01", "NW-AT02_PCBA", "NW-AT03", "NW-AT04", "NW-AT05", "CX216_MD", "CX216_DEV", "NW-KW01", "NW-KW02", "NW-KW03"]


@pytest.mark.parametrize(
    "said, found",
    [
        ("就用 NW-PT30 做", ["NW-PT30"]),
        ("就用 pt30 做", ["NW-PT30"]),
        ("NW PT 30 那款", ["NW-PT30"]),
        ("PT30款", ["NW-PT30"]),
        ("PT30C", ["NW-PT30C"]),
        ("NW-PT305", []),
        ("cx216 md 模组", ["CX216_MD"]),
        ("两款都看看：pt20、pt40b", ["NW-PT40B", "NW-PT20"]),
        ("想做个定位器", []),
    ],
)
def test_named_models(said, found):
    assert named.named_models([f"Sales: {said}"], TRACKER_MODELS) == found


def test_named_models_ignores_ai_lines():
    messages = ["Sales: 想做个定位器", "AI: 报价：A 方案 NW-PT30，500 台 $32,160.00 到 $63,200.00", "Sales: 有没有便宜点的"]
    assert named.named_models(messages, TRACKER_MODELS) == []


def test_model_owners():
    owners = named.model_owners()
    assert len(owners) == 27
    assert owners["NW-PT30"] == "gps_tracker" and owners["NW-AQ10"] == "air_quality_monitor"
    assert owners["NW-CAM03_WIFI"] is None and owners["NW-KW01"] == "gps_tracker"
    assert sum(o is None for o in owners.values()) == 6


@pytest.mark.parametrize(
    "said, found",
    [
        ("想做个定位器", []),
        ("要 NW-AQ10 那种", [("NW-AQ10", "Desktop Air Quality Monitor", "air_quality_monitor")]),
        ("用 NW-CAM03_WIFI 做个定位器",
         [("NW-CAM03_WIFI", "Mini Trail Camera, Wi-Fi Version", None)]),
    ],
)
def test_mentions(said, found):
    assert named.mentions(f"Customer: {said}") == found
    assert named.mentions(said) == []


ALL_MODELS = list(named.model_owners())


@pytest.mark.parametrize(
    "said, found",
    [
        ("BL01 有货吗", ["NW-BL01-Black", "NW-BL01-White"]),
        ("bl01 黑色", ["NW-BL01-Black", "NW-BL01-White"]),
        ("cam03 哪个版本", ["NW-CAM03_4G", "NW-CAM03_WIFI"]),
        ("cx216", ["CX216_MD", "CX216_DEV"]),
        ("BL01 black", ["NW-BL01-Black"]),
        ("cam03 wifi", ["NW-CAM03_WIFI"]),
        ("at02 那款", ["NW-AT02_PCBA"]),
        ("pt20", ["NW-PT20"]),
        ("pt30", ["NW-PT30"]),
        ("PT20B", ["NW-PT20B"]),
        ("用 LORA 做主控", []),
        ("lora kit", ["NW-LORA KIT"]),
    ],
)
def test_last_part_of_model_can_be_left_out(said, found):
    assert named.named_models([f"Customer: {said}"], ALL_MODELS) == found


def test_versions_named_only_when_several_and_not_spelled_out():
    assert named.versions_named("Customer: BL01 能贴牌吗") == [("NW-BL01", ["NW-BL01-Black", "NW-BL01-White"])]
    assert named.versions_named("Customer: BL01 black 能贴牌吗") == []
    assert named.versions_named("Customer: at02 那款") == []
    assert named.versions_named("Customer: 想做个定位器") == []
    assert named.versions_named("BL01 能贴牌吗") == []


def test_versions_notice_says_how_many_and_whether_prices_differ():
    from quote_graph import nodes

    assert nodes._versions_notice("Customer: BL01 能贴牌吗", "zh") == (
        "客户说的 NW-BL01 有 2 个版本，价格不一样：NW-BL01-Black 每台 $9.80 到 $18.00、"
        "NW-BL01-White 每台 $10.10 到 $18.40（数量越多越接近低的那一头）。请跟客户确认要哪一个。"
    )
    assert nodes._versions_notice("Customer: BL01 white 能贴牌吗", "zh") is None
    assert nodes._versions_notice("Customer: 就用 pt30 做", "zh") is None
    assert "2 versions with different prices" in nodes._versions_notice("Customer: BL01 能贴牌吗", "en")


def test_mentions_both_columns():
    assert named.mentions("Customer: 想做个定位器\nSales: 就用 NW-AQ10 那种") == [("NW-AQ10", "Desktop Air Quality Monitor", "air_quality_monitor")]
