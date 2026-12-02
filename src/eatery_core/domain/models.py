from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum


class OrderStatus(str, Enum):
    CREATED = "CREATED"
    PAYMENT_PENDING = "PAYMENT_PENDING"
    SETTLED = "SETTLED"
    PAYMENT_FAILED = "PAYMENT_FAILED"
    CANCELLED = "CANCELLED"


class PaymentStatus(str, Enum):
    PENDING = "PENDING"
    SETTLED = "SETTLED"
    FAILED = "FAILED"


@dataclass(frozen=True)
class MenuItem:
    code: str
    display_name: str
    category: str
    unit_price: Decimal
    is_active: bool = True


@dataclass(frozen=True)
class Addon:
    code: str
    display_name: str
    unit_price: Decimal
    is_active: bool = True


@dataclass(frozen=True)
class LineItemInput:
    item_code: str
    quantity: int
    addon_codes: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class LineItemQuote:
    item_code: str
    item_name: str
    quantity: int
    item_unit_price_usd: Decimal
    addons: list[Addon]
    unit_with_addons_usd: Decimal
    line_total_usd: Decimal


@dataclass(frozen=True)
class DiscountQuote:
    rule_code: str
    discount_rate: Decimal
    discount_usd: Decimal
    discounted_subtotal_usd: Decimal


@dataclass(frozen=True)
class OrderQuote:
    happy_hour: bool
    lines: list[LineItemQuote]
    subtotal_usd: Decimal
    discount_rule: str
    discount_usd: Decimal
    discounted_subtotal_usd: Decimal
    points_redeemed: int
    loyalty_credit_usd: Decimal
    net_payable_usd: Decimal
    points_earned: int