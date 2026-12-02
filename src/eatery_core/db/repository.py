from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterator

from eatery_core.db.schema import SEED_DATA_SQL, SCHEMA_SQL, open_connection
from eatery_core.domain.models import (
    Addon,
    LineItemInput,
    MenuItem,
    OrderStatus,
    PaymentStatus,
)
from eatery_core.domain.pricing import quantize_usd, quote_order


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class EateryRepository:
    def __init__(self, db_path: str | Path, seed: bool = True) -> None:
        self.db_path = db_path
        self._is_memory = str(db_path) == ":memory:"
        self._memory_conn: sqlite3.Connection | None = None

        if self._is_memory:
            self._memory_conn = open_connection(":memory:")
            self._memory_conn.executescript(SCHEMA_SQL)
            if seed:
                self._memory_conn.executescript(SEED_DATA_SQL)
            self._memory_conn.commit()
        else:
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
            with open_connection(db_path) as conn:
                conn.executescript(SCHEMA_SQL)
                if seed:
                    conn.executescript(SEED_DATA_SQL)
                conn.commit()

    def close(self) -> None:
        if self._memory_conn is not None:
            self._memory_conn.close()
            self._memory_conn = None

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        if self._is_memory:
            if self._memory_conn is None:
                raise RuntimeError("In-memory SQLite connection is closed")
            try:
                yield self._memory_conn
                self._memory_conn.commit()
            except Exception:
                self._memory_conn.rollback()
                raise
        else:
            conn = open_connection(self.db_path)
            try:
                with conn:
                    yield conn
            finally:
                conn.close()

    def get_menu_catalog(self, active_only: bool = True) -> dict[str, MenuItem]:
        sql = "SELECT code, display_name, category, unit_price, is_active FROM menu_items"
        if active_only:
            sql += " WHERE is_active = 1"
        with self._connect() as conn:
            rows = conn.execute(sql).fetchall()
        return {
            r["code"]: MenuItem(
                code=r["code"],
                display_name=r["display_name"],
                category=r["category"],
                unit_price=Decimal(r["unit_price"]),
                is_active=bool(r["is_active"]),
            )
            for r in rows
        }

    def get_addons_catalog(self, active_only: bool = True) -> dict[str, Addon]:
        sql = "SELECT code, display_name, unit_price, is_active FROM addons"
        if active_only:
            sql += " WHERE is_active = 1"
        with self._connect() as conn:
            rows = conn.execute(sql).fetchall()
        return {
            r["code"]: Addon(
                code=r["code"],
                display_name=r["display_name"],
                unit_price=Decimal(r["unit_price"]),
                is_active=bool(r["is_active"]),
            )
            for r in rows
        }

    def upsert_menu_item(
        self,
        code: str,
        display_name: str,
        category: str,
        unit_price: Decimal | str,
        is_active: bool = True,
    ) -> None:
        price_str = f"{quantize_usd(Decimal(str(unit_price))):.2f}"
        now = _utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO menu_items (code, display_name, category, unit_price, is_active, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(code) DO UPDATE SET
                    display_name = excluded.display_name,
                    category = excluded.category,
                    unit_price = excluded.unit_price,
                    is_active = excluded.is_active,
                    updated_at = excluded.updated_at
                """,
                (code, display_name, category, price_str, int(is_active), now),
            )

    def get_customer_points(self, customer_id: str) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT points_balance FROM customers WHERE customer_id = ?",
                (customer_id,),
            ).fetchone()
        if row is None:
            raise KeyError(f"Unknown customer_id: '{customer_id}'")
        return int(row["points_balance"])

    def create_order(
        self,
        order_id: str,
        lines: list[LineItemInput],
        customer_id: str | None = None,
        happy_hour: bool = False,
        requested_points_to_redeem: int = 0,
    ) -> dict[str, Any]:
        menu_map = self.get_menu_catalog(active_only=True)
        addons_map = self.get_addons_catalog(active_only=True)
        available_points = (
            self.get_customer_points(customer_id) if customer_id else 0
        )

        quote = quote_order(
            lines=lines,
            menu_by_code=menu_map,
            addons_by_code=addons_map,
            happy_hour=happy_hour,
            requested_points_to_redeem=requested_points_to_redeem,
            available_points=available_points,
        )

        now = _utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO orders (
                    order_id, customer_id, status, happy_hour,
                    subtotal_usd, discount_rule, discount_usd,
                    points_redeemed, loyalty_credit_usd, net_payable_usd, points_earned,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    order_id,
                    customer_id,
                    OrderStatus.CREATED.value,
                    int(happy_hour),
                    f"{quote.subtotal_usd:.2f}",
                    quote.discount_rule,
                    f"{quote.discount_usd:.2f}",
                    quote.points_redeemed,
                    f"{quote.loyalty_credit_usd:.2f}",
                    f"{quote.net_payable_usd:.2f}",
                    quote.points_earned,
                    now,
                    now,
                ),
            )

            for idx, ql in enumerate(quote.lines, start=1):
                addons_payload = [
                    {
                        "code": a.code,
                        "name": a.display_name,
                        "unit_price_usd": f"{quantize_usd(a.unit_price):.2f}",
                    }
                    for a in ql.addons
                ]
                conn.execute(
                    """
                    INSERT INTO order_items (
                        line_id, order_id, item_code, item_name,
                        item_unit_price_usd, quantity, addons_json, line_total_usd
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        f"{order_id}-L{idx}",
                        order_id,
                        ql.item_code,
                        ql.item_name,
                        f"{ql.item_unit_price_usd:.2f}",
                        ql.quantity,
                        json.dumps(addons_payload),
                        f"{ql.line_total_usd:.2f}",
                    ),
                )

        return self.get_order(order_id)

    def create_payment_intent(
        self,
        order_id: str,
        idempotency_key: str,
        payment_id: str | None = None,
        provider_ref: str | None = None,
    ) -> dict[str, Any]:
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT * FROM payments WHERE idempotency_key = ?",
                (idempotency_key,),
            ).fetchone()
            if existing is not None:
                return dict(existing)

            order_row = conn.execute(
                "SELECT order_id, status, net_payable_usd FROM orders WHERE order_id = ?",
                (order_id,),
            ).fetchone()
            if order_row is None:
                raise KeyError(f"Unknown order_id: '{order_id}'")
            if order_row["status"] not in (
                OrderStatus.CREATED.value,
                OrderStatus.PAYMENT_FAILED.value,
                OrderStatus.PAYMENT_PENDING.value,
            ):
                raise ValueError(
                    f"Cannot create payment intent for order in status '{order_row['status']}'"
                )

            pay_id = payment_id or f"PAY-{uuid.uuid4().hex[:10].upper()}"
            now = _utc_now_iso()
            conn.execute(
                """
                INSERT INTO payments (
                    payment_id, order_id, idempotency_key, provider_ref,
                    amount_usd, status, failure_reason, created_at, settled_at
                ) VALUES (?, ?, ?, ?, ?, ?, NULL, ?, NULL)
                """,
                (
                    pay_id,
                    order_id,
                    idempotency_key,
                    provider_ref,
                    order_row["net_payable_usd"],
                    PaymentStatus.PENDING.value,
                    now,
                ),
            )
            conn.execute(
                "UPDATE orders SET status = ?, updated_at = ? WHERE order_id = ?",
                (OrderStatus.PAYMENT_PENDING.value, now, order_id),
            )

            created = conn.execute(
                "SELECT * FROM payments WHERE payment_id = ?", (pay_id,)
            ).fetchone()
            return dict(created)

    def settle_payment(
        self,
        payment_id: str,
        succeeded: bool = True,
        failure_reason: str | None = None,
    ) -> dict[str, Any]:
        now = _utc_now_iso()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE;")
            pay_row = conn.execute(
                "SELECT * FROM payments WHERE payment_id = ?",
                (payment_id,),
            ).fetchone()
            if pay_row is None:
                raise KeyError(f"Unknown payment_id: '{payment_id}'")

            order_row = conn.execute(
                "SELECT * FROM orders WHERE order_id = ?",
                (pay_row["order_id"],),
            ).fetchone()
            if order_row is None:
                raise KeyError(f"Unknown order_id: '{pay_row['order_id']}'")

            target_order_id = order_row["order_id"]

            if (
                pay_row["status"] == PaymentStatus.SETTLED.value
                and order_row["status"] == OrderStatus.SETTLED.value
            ):
                conn.commit()
                return self.get_order(target_order_id)

            if not succeeded:
                conn.execute(
                    """
                    UPDATE payments
                    SET status = ?, failure_reason = ?, settled_at = ?
                    WHERE payment_id = ?
                    """,
                    (
                        PaymentStatus.FAILED.value,
                        failure_reason or "payment_declined",
                        now,
                        payment_id,
                    ),
                )
                conn.execute(
                    "UPDATE orders SET status = ?, updated_at = ? WHERE order_id = ?",
                    (OrderStatus.PAYMENT_FAILED.value, now, target_order_id),
                )
                conn.commit()
                return self.get_order(target_order_id)

            conn.execute(
                """
                UPDATE payments
                SET status = ?, failure_reason = NULL, settled_at = ?
                WHERE payment_id = ?
                """,
                (PaymentStatus.SETTLED.value, now, payment_id),
            )
            conn.execute(
                "UPDATE orders SET status = ?, updated_at = ? WHERE order_id = ?",
                (OrderStatus.SETTLED.value, now, target_order_id),
            )

            customer_id = order_row["customer_id"]
            if customer_id:
                points_redeemed = int(order_row["points_redeemed"])
                points_earned = int(order_row["points_earned"])
                net_delta = points_earned - points_redeemed

                if points_redeemed > 0:
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO loyalty_ledger (
                            entry_id, customer_id, order_id, entry_type,
                            points_delta, amount_ref_usd, created_at
                        ) VALUES (?, ?, ?, 'REDEEM', ?, ?, ?)
                        """,
                        (
                            f"LED-{target_order_id}-R",
                            customer_id,
                            target_order_id,
                            -points_redeemed,
                            order_row["loyalty_credit_usd"],
                            now,
                        ),
                    )

                if points_earned > 0:
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO loyalty_ledger (
                            entry_id, customer_id, order_id, entry_type,
                            points_delta, amount_ref_usd, created_at
                        ) VALUES (?, ?, ?, 'EARN', ?, ?, ?)
                        """,
                        (
                            f"LED-{target_order_id}-E",
                            customer_id,
                            target_order_id,
                            points_earned,
                            order_row["net_payable_usd"],
                            now,
                        ),
                    )

                conn.execute(
                    """
                    UPDATE customers
                    SET points_balance = points_balance + ?, updated_at = ?
                    WHERE customer_id = ?
                    """,
                    (net_delta, now, customer_id),
                )

            conn.commit()
            return self.get_order(target_order_id)

    def get_order(self, order_id: str) -> dict[str, Any]:
        with self._connect() as conn:
            order_row = conn.execute(
                "SELECT * FROM orders WHERE order_id = ?", (order_id,)
            ).fetchone()
            if order_row is None:
                raise KeyError(f"Unknown order_id: '{order_id}'")
            items = conn.execute(
                "SELECT * FROM order_items WHERE order_id = ? ORDER BY line_id",
                (order_id,),
            ).fetchall()
            payments = conn.execute(
                "SELECT * FROM payments WHERE order_id = ? ORDER BY created_at",
                (order_id,),
            ).fetchall()
        return {
            **dict(order_row),
            "items": [dict(i) for i in items],
            "payments": [dict(p) for p in payments],
        }

