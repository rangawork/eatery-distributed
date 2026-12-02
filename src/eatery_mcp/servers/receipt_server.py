from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from eatery_core.db.repository import EateryRepository


def _default_db_path() -> str:
    return os.getenv(
        "EATERY_DB_PATH",
        str(Path(__file__).resolve().parents[3] / "data" / "eatery.db"),
    )


def format_receipt_text(order: dict[str, Any], customer_points: int | None = None) -> str:
    lines: list[str] = [
        "=== EATERY ORDER RECEIPT ===",
        f"Order ID : {order['order_id']}",
        f"Status   : {order['status']}",
    ]
    if order.get("customer_id"):
        lines.append(f"Customer : {order['customer_id']}")
    lines.append(f"Happy Hr : {'Yes' if order.get('happy_hour') else 'No'}")
    lines.append("--- Items ---")

    for item in order.get("items", []):
        lines.append(
            f"{item['quantity']}x {item['item_name']} @ ${item['item_unit_price_usd']} = ${item['line_total_usd']}"
        )
        addons = json.loads(item["addons_json"]) if isinstance(item.get("addons_json"), str) else item.get("addons_json", [])
        for addon in addons:
            lines.append(f"   + {addon['name']} (+${addon['unit_price_usd']})")

    lines.extend([
        "--- Totals ---",
        f"Subtotal       : ${order['subtotal_usd']}",
        f"Discount ({order['discount_rule']}) : -${order['discount_usd']}",
        f"Points Redeemed: {order['points_redeemed']} (-${order['loyalty_credit_usd']})",
        f"Net Payable    : ${order['net_payable_usd']}",
        f"Points Earned  : +{order['points_earned']}",
    ])

    if customer_points is not None:
        lines.append(f"Points Balance : {customer_points}")

    lines.append("============================")
    return "\n".join(lines)


def build_receipt_http_app(db_path: str | Path | None = None, seed: bool = False):
    resolved_db = db_path if db_path is not None else _default_db_path()
    repo = EateryRepository(db_path=resolved_db, seed=seed)

    mcp = MCPServer(name="eatery-receipt")

    @mcp.tool()
    def render_receipt(order_id: str) -> dict[str, Any]:
        """Render a deterministic itemized receipt from persisted order and loyalty state."""
        order = repo.get_order(order_id)
        customer_points = (
            repo.get_customer_points(order["customer_id"])
            if order.get("customer_id")
            else None
        )
        receipt_text = format_receipt_text(order=order, customer_points=customer_points)
        return {
            "order_id": order["order_id"],
            "order_status": order["status"],
            "net_payable_usd": order["net_payable_usd"],
            "points_earned": order["points_earned"],
            "customer_points_balance": customer_points,
            "receipt_text": receipt_text,
        }

    return mcp.streamable_http_app()


def main() -> None:
    import uvicorn

    host = os.getenv("MCP_HOST", "0.0.0.0")
    port = int(os.getenv("MCP_PORT", "8003"))
    app = build_receipt_http_app()
    uvicorn.run(app, host=host, port=port)


if __name__ == "__main__":
    main()
