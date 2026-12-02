from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from eatery_core.db.repository import EateryRepository
from eatery_core.domain.models import LineItemInput


def _default_db_path() -> str:
    return os.getenv(
        "EATERY_DB_PATH",
        str(Path(__file__).resolve().parents[3] / "data" / "eatery.db"),
    )


def build_payment_http_app(db_path: str | Path | None = None, seed: bool = False):
    resolved_db = db_path if db_path is not None else _default_db_path()
    repo = EateryRepository(db_path=resolved_db, seed=seed)

    mcp = MCPServer(name="eatery-async-payment")

    @mcp.tool()
    def create_order_and_payment_intent(
        order_id: str,
        idempotency_key: str,
        lines: list[dict[str, Any]],
        customer_id: str | None = None,
        happy_hour: bool = False,
        requested_points_to_redeem: int = 0,
        payment_id: str | None = None,
        provider_ref: str | None = None,
    ) -> dict[str, Any]:
        """Create an order and an idempotent PENDING payment intent."""
        parsed_lines = [
            LineItemInput(
                item_code=str(entry["item_code"]),
                quantity=int(entry["quantity"]),
                addon_codes=[str(c) for c in entry.get("addon_codes", [])],
            )
            for entry in lines
        ]
        order = repo.create_order(
            order_id=order_id,
            lines=parsed_lines,
            customer_id=customer_id,
            happy_hour=happy_hour,
            requested_points_to_redeem=requested_points_to_redeem,
        )
        intent = repo.create_payment_intent(
            order_id=order["order_id"],
            idempotency_key=idempotency_key,
            payment_id=payment_id,
            provider_ref=provider_ref or f"mock_gw_{order_id}",
        )
        return {
            "order_id": order["order_id"],
            "order_status": repo.get_order(order["order_id"])["status"],
            "payment_id": intent["payment_id"],
            "payment_status": intent["status"],
            "amount_usd": intent["amount_usd"],
            "idempotency_key": intent["idempotency_key"],
            "points_earned_on_settlement": order["points_earned"],
            "points_redeemed_on_settlement": order["points_redeemed"],
        }

    @mcp.tool()
    def get_payment_status(order_id: str) -> dict[str, Any]:
        """Check current order status and latest payment intent status without touching DB directly."""
        order = repo.get_order(order_id)
        latest_payment = order["payments"][-1] if order["payments"] else None
        return {
            "order_id": order["order_id"],
            "order_status": order["status"],
            "net_payable_usd": order["net_payable_usd"],
            "payment": latest_payment,
        }

    @mcp.tool()
    async def settle_payment_async(
        payment_id: str,
        succeeded: bool = True,
        delay_seconds: float = 0.0,
        failure_reason: str | None = None,
    ) -> dict[str, Any]:
        """Simulate asynchronous gateway settlement with optional delay and idempotent loyalty updates."""
        if delay_seconds > 0:
            await asyncio.sleep(min(delay_seconds, 10.0))

        updated_order = repo.settle_payment(
            payment_id=payment_id,
            succeeded=succeeded,
            failure_reason=failure_reason,
        )
        customer_points = (
            repo.get_customer_points(updated_order["customer_id"])
            if updated_order["customer_id"]
            else None
        )
        return {
            "order_id": updated_order["order_id"],
            "order_status": updated_order["status"],
            "payment_id": payment_id,
            "customer_id": updated_order["customer_id"],
            "customer_points_balance": customer_points,
            "net_payable_usd": updated_order["net_payable_usd"],
        }

    return mcp.streamable_http_app()


def main() -> None:
    import uvicorn

    host = os.getenv("MCP_HOST", "0.0.0.0")
    port = int(os.getenv("MCP_PORT", "8002"))
    app = build_payment_http_app()
    uvicorn.run(app, host=host, port=port)


if __name__ == "__main__":
    main()
