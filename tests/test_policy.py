from datetime import date, timedelta

import pytest

from support import policy

TODAY = date(2026, 6, 1)


def order(age, **changes):
    delivered = None if age is None else str(TODAY - timedelta(days=age))
    return {"id": "A-1", "item": "Helmet", "amount_cents": 8900, "refunded": False,
            "delivered_on": delivered, **changes}


@pytest.mark.parametrize("age,fault,amount", [
    (1, False, 6400), (30, False, 6400), (31, False, None),
    (31, True, 8900), (365, True, 8900), (366, True, None), (None, True, None)])
def test_windows_and_amounts(age, fault, amount):
    result = policy.decide(policy.load(), order(age), "refund", fault, TODAY)
    assert (result["propose"] or {}).get("amount_cents") == amount


def test_fee_larger_than_price_goes_to_a_person():
    cheap = order(1, amount_cents=2000)
    assert policy.decide(policy.load(), cheap, "refund", False, TODAY)["outcome"] == "needs_human"
