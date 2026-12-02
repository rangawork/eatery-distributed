from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_FLOOR, ROUND_HALF_UP

LOYALTY_REDEMPTION_STEP = 25
LOYALTY_POINT_VALUE_USD = Decimal("0.04")  # 25 points = $1.00 -> 1 point = $0.04
CENT = Decimal("0.01")
ZERO_USD = Decimal("0.00")


@dataclass(frozen=True)
class LoyaltyRedemptionQuote:
    points_redeemed: int
    credit_usd: Decimal


def calculate_redemption(
    requested_points: int,
    available_points: int,
    max_credit_usd: Decimal,
) -> LoyaltyRedemptionQuote:
    if requested_points < 0:
        raise ValueError("requested_points cannot be negative")
    if available_points < 0:
        raise ValueError("available_points cannot be negative")
    if requested_points % LOYALTY_REDEMPTION_STEP != 0:
        raise ValueError(
            f"requested_points must be a multiple of {LOYALTY_REDEMPTION_STEP}, got {requested_points}"
        )

    max_allowed_by_balance = (
        available_points // LOYALTY_REDEMPTION_STEP
    ) * LOYALTY_REDEMPTION_STEP
    max_credit = max(ZERO_USD, Decimal(str(max_credit_usd)).quantize(CENT, rounding=ROUND_HALF_UP))
    max_points_by_amount = (
        int((max_credit / Decimal("1.00")).to_integral_value(rounding=ROUND_FLOOR))
        * LOYALTY_REDEMPTION_STEP
    )

    redeemed_points = min(requested_points, max_allowed_by_balance, max_points_by_amount)
    credit_usd = (
        Decimal(redeemed_points // LOYALTY_REDEMPTION_STEP) * Decimal("1.00")
    ).quantize(CENT, rounding=ROUND_HALF_UP)

    return LoyaltyRedemptionQuote(
        points_redeemed=redeemed_points,
        credit_usd=credit_usd,
    )


def calculate_earned_points(net_payable_usd: Decimal) -> int:
    amount = Decimal(str(net_payable_usd))
    if amount <= ZERO_USD:
        return 0
    return int(amount.to_integral_value(rounding=ROUND_FLOOR))