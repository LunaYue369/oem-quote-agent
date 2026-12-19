import pytest

from quote_graph.asking import drop_statements, sounds_like_question


@pytest.mark.parametrize(
    "text, turn, expect",
    [
        ("认证要多久", "Customer: 认证要多久", True),
        ("PT30 支持 LTE-M 吗", "Customer: PT30 支持 LTE-M 吗", True),
        ("MOQ 是多少", "Customer: MOQ 是多少", True),
        ("模具费怎么来的", "Sales: 模具费怎么来的", True),
        ("What is the lead time", "Customer: What is the lead time", True),
        ("交期能赶上三月中旬", "Customer: 交期能赶上三月中旬？", True),
        ("Lead time 6 weeks", "Customer: Lead time 6 weeks ?", True),
        ("请告知打样周期", "Customer: 请告知打样周期", True),
        ("Please let us know the MOQ", "Customer: Please let us know the MOQ", True),
        ("Is FCC enough for the US", "Customer: Is FCC enough for the US", True),
        ("I wonder if FCC is enough", "Customer: I wonder if FCC is enough", True),
        ("We would like to know the MOQ", "Customer: We would like to know the MOQ", True),
        ("交期能赶上三月中旬", "Customer: 交期能赶上三月中旬", False),
        ("卖美国和欧洲，认证这次先只做美国", "Customer: 卖美国和欧洲，认证这次先只做美国", False),
        ("We need 500 units", "Customer: We need 500 units", False),
        ("哪怕贵一点也行", "Customer: 哪怕贵一点也行", False),
    ],
)
def test_sounds_like_question(text, turn, expect):
    assert sounds_like_question(text, turn) is expect


def test_drop_statements_only_customer_column():
    turn = "Customer: 交期能赶上三月中旬，认证要多久\nSales: 这个先按 500 台报"
    questions = [{"text": "交期能赶上三月中旬", "asked_by": "customer"}, {"text": "认证要多久", "asked_by": "customer"},
                 {"text": "这个先按 500 台报", "asked_by": "user"}]
    assert drop_statements(questions, turn) == questions[1:]
