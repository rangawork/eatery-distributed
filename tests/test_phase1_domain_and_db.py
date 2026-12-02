from decimal import Decimal
from pathlib import Path

import pytest

from eatery_core.db.repository import EateryRepository
from eatery_core.domain.loyalty import calculate_earned_points, calculate_redemption
from eatery_core.domain.models import LineItemInput
from eatery_core.domain.pricing import evaluate_discount, quote_order


def test_discount_rules_happy_hour_and_threshold():
    hh_low = evaluate_discount(Decimal("5.80"), happy_hour=True)
    assert hh_low.rule_code == "happy_hour_25_pct"
    assert hh_low.discount_usd == Decimal("1.45")
    assert hh_low.discounted_subtotal_usd == Decimal("4.35")

    hh_high = evaluate_discount(Decimal("13.55"), happy_hour=True)
    assert hh_high.rule_code == "happy_hour_25_pct"
    assert hh_high.discount_usd == Decimal("3.39")
    assert hh_high.discounted_subtotal_usd == Decimal("10.16")

    norm_low = evaluate_discount(Decimal("10.00"), happy_hour=False)
    assert norm_low.rule_code == "none"
    assert norm_low.discount_usd == Decimal("0.00")
    assert norm_low.discounted_subtotal_usd == Decimal("10.00")

    norm_high = evaluate_discount(Decimal("15.55"), happy_hour=False)
    assert norm_high.rule_code == "normal_over_10_10_pct"
    assert norm_high.discount_usd == Decimal("1.56")
    assert norm_high.discounted_subtotal_usd == Decimal("13.99")


def test_loyalty_redemption_and_earning_rules():
    redemption = calculate_redemption(
        requested_points=50,
        available_points=60,
        max_credit_usd=Decimal("13.99"),
    )
    assert redemption.points_redeemed == 50
    assert redemption.credit_usd == Decimal("2.00")

    with pytest.raises(ValueError):
        calculate_redemption(
            requested_points=30,
            available_points=60,
            max_credit_usd=Decimal("10.00"),
        )

    assert calculate_earned_points(Decimal("13.99")) == 13
    assert calculate_earned_points(Decimal("0.99")) == 0
    assert calculate_earned_points(Decimal("0.00")) == 0


def test_quote_order_end_to_end():
    repo = EateryRepository(":memory:", seed=True)
    menu = repo.get_menu_catalog()
    addons = repo.get_addons_catalog()

    quote = quote_order(
        lines=[
            LineItemInput(
                item_code="latte",
                quantity=2,
                addon_codes=["oat_milk", "extra_shot"],
            ),
            LineItemInput(item_code="chocolate_cake", quantity=1),
        ],
        menu_by_code=menu,
        addons_by_code=addons,
        happy_hour=False,
        requested_points_to_redeem=25,
        available_points=50,
    )

    assert quote.subtotal_usd == Decimal("15.55")
    assert quote.discount_usd == Decimal("1.56")
    assert quote.discounted_subtotal_usd == Decimal("13.99")
    assert quote.points_redeemed == 25
    assert quote.loyalty_credit_usd == Decimal("1.00")
    assert quote.net_payable_usd == Decimal("12.99")
    assert quote.points_earned == 12


def test_sqlite_wal_order_settlement_and_idempotency(tmp_path: Path):
    db_file = tmp_path / "eatery.db"
    repo = EateryRepository(db_file, seed=True)

    assert repo.get_customer_points("CUST-101") == 60

    order = repo.create_order(
        order_id="ORD-2001",
        customer_id="CUST-101",
        happy_hour=False,
        requested_points_to_redeem=50,
        lines=[LineItemInput(item_code="latte", quantity=3, addon_codes=["oat_milk"])],
    )
    assert order["status"] == "CREATED"
    assert order["net_payable_usd"] == "10.55"
    assert order["points_earned"] == 10

    intent1 = repo.create_payment_intent(
        order_id="ORD-2001",
        idempotency_key="idem-2001",
        payment_id="PAY-2001",
    )
    intent2 = repo.create_payment_intent(
        order_id="ORD-2001",
        idempotency_key="idem-2001",
        payment_id="PAY-2001-DUP",
    )
    assert intent1["payment_id"] == intent2["payment_id"] == "PAY-2001"

    settled_once = repo.settle_payment("PAY-2001", succeeded=True)
    assert settled_once["status"] == "SETTLED"
    assert repo.get_customer_points("CUST-101") == 20

    settled_twice = repo.settle_payment("PAY-2001", succeeded=True)
    assert settled_twice["status"] == "SETTLED"
    assert repo.get_customer_points("CUST-101") == 20
