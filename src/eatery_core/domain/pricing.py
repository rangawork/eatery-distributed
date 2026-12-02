from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP

from eatery_core.domain.loyalty import calculate_earned_points, calculate_redemption
from eatery_core.domain.models import (
    Addon,
    DiscountQuote,
    LineItemInput,
    LineItemQuote,
    MenuItem,
    OrderQuote,
)

CENT = Decimal("0.01")
HAPPY_HOUR_DISCOUNT_RATE = Decimal("0.25")
NORMAL_OVER_10_THRESHOLD_USD = Decimal("10.00")
NORMAL_OVER_10_DISCOUNT_RATE = Decimal("0.10")
ZERO_USD = Decimal("0.00")


def quantize_usd(amount: Decimal) -> Decimal:
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)


def calculate_line_item(
    item: MenuItem,
    quantity: int,
    addons: list[Addon] | None = None,
) -> LineItemQuote:
    if quantity <= 0:
        raise ValueError(f"Quantity must be greater than 0, got {quantity}")
    if not item.is_active:
        raise ValueError(f"Menu item '{item.code}' is inactive")

    addon_list = list(addons or [])
    for addon in addon_list:
        if not addon.is_active:
            raise ValueError(f"Add-on '{addon.code}' is inactive")

    base_price = quantize_usd(Decimal(str(item.unit_price)))
    addon_sum = quantize_usd(
        sum((Decimal(str(a.unit_price)) for a in addon_list), ZERO_USD)
    )
    unit_with_addons = quantize_usd(base_price + addon_sum)
    line_total = quantize_usd(unit_with_addons * Decimal(quantity))

    return LineItemQuote(
        item_code=item.code,
        item_name=item.display_name,
        quantity=quantity,
        item_unit_price_usd=base_price,
        addons=addon_list,
        unit_with_addons_usd=unit_with_addons,
        line_total_usd=line_total,
    )


def evaluate_discount(subtotal: Decimal, happy_hour: bool) -> DiscountQuote:
    sub = quantize_usd(Decimal(str(subtotal)))
    if sub < ZERO_USD:
        raise ValueError(f"Subtotal cannot be negative, got {sub}")

    if happy_hour:
        rule_code = "happy_hour_25_pct"
        rate = HAPPY_HOUR_DISCOUNT_RATE
    elif sub > NORMAL_OVER_10_THRESHOLD_USD:
        rule_code = "normal_over_10_10_pct"
        rate = NORMAL_OVER_10_DISCOUNT_RATE
    else:
        rule_code = "none"
        rate = Decimal("0.00")

    discount_usd = quantize_usd(sub * rate)
    discounted_subtotal = quantize_usd(sub - discount_usd)
    return DiscountQuote(
        rule_code=rule_code,
        discount_rate=rate,
        discount_usd=discount_usd,
        discounted_subtotal_usd=discounted_subtotal,
    )


def quote_order(
    lines: list[LineItemInput],
    menu_by_code: dict[str, MenuItem],
    addons_by_code: dict[str, Addon],
    happy_hour: bool = False,
    requested_points_to_redeem: int = 0,
    available_points: int = 0,
) -> OrderQuote:
    if not lines:
        raise ValueError("Order must contain at least one line item")

    quoted_lines: list[LineItemQuote] = []
    for line in lines:
        if line.item_code not in menu_by_code:
            raise KeyError(f"Unknown menu item code: '{line.item_code}'")
        resolved_addons: list[Addon] = []
        for addon_code in line.addon_codes:
            if addon_code not in addons_by_code:
                raise KeyError(f"Unknown add-on code: '{addon_code}'")
            resolved_addons.append(addons_by_code[addon_code])

        quoted_lines.append(
            calculate_line_item(
                item=menu_by_code[line.item_code],
                quantity=line.quantity,
                addons=resolved_addons,
            )
        )

    subtotal = quantize_usd(
        sum((ql.line_total_usd for ql in quoted_lines), ZERO_USD)
    )
    discount = evaluate_discount(subtotal=subtotal, happy_hour=happy_hour)

    redemption = calculate_redemption(
        requested_points=requested_points_to_redeem,
        available_points=available_points,
        max_credit_usd=discount.discounted_subtotal_usd,
    )

    net_payable = quantize_usd(
        max(ZERO_USD, discount.discounted_subtotal_usd - redemption.credit_usd)
    )
    points_earned = calculate_earned_points(net_payable)

    return OrderQuote(
        happy_hour=happy_hour,
        lines=quoted_lines,
        subtotal_usd=subtotal,
        discount_rule=discount.rule_code,
        discount_usd=discount.discount_usd,
        discounted_subtotal_usd=discount.discounted_subtotal_usd,
        points_redeemed=redemption.points_redeemed,
        loyalty_credit_usd=redemption.credit_usd,
        net_payable_usd=net_payable,
        points_earned=points_earned,
    )