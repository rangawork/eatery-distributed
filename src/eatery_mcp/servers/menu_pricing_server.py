from __future__ import annotations

import os
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from eatery_core.db.repository import EateryRepository
from eatery_core.domain.models import LineItemInput
from eatery_core.domain.pricing import quote_order


def _default_db_path() -> str:
    return os.getenv(
        "EATERY_DB_PATH",
        str(Path(__file__).resolve().parents[3] / "data" / "eatery.db"),
    )


def build_http_app(db_path: str | Path | None = None, seed: bool = False):
    resolved_db = db_path if db_path is not None else _default_db_path()
    repo = EateryRepository(db_path=resolved_db, seed=seed)

    mcp = MCPServer(name="eatery-menu-pricing")

    @mcp.tool()
    def list_menu(active_only: bool = True) -> dict[str, Any]:
        """Return active menu items and add-ons with unit prices in USD."""
        items = repo.get_menu_catalog(active_only=active_only)
        addons = repo.get_addons_catalog(active_only=active_only)
        return {
            "menu_items": [
                {
                    "code": m.code,
                    "display_name": m.display_name,
                    "category": m.category,
                    "unit_price_usd": f"{m.unit_price:.2f}",
                    "is_active": m.is_active,
                }
                for m in items.values()
            ],
            "addons": [
                {
                    "code": a.code,
                    "display_name": a.display_name,
                    "unit_price_usd": f"{a.unit_price:.2f}",
                    "is_active": a.is_active,
                }
                for a in addons.values()
            ],
        }

    @mcp.tool()
    def upsert_menu_item(
        code: str,
        display_name: str,
        category: str,
        unit_price_usd: str,
        is_active: bool = True,
    ) -> dict[str, Any]:
        """Create or update a menu item price or availability in the catalog."""
        price = Decimal(str(unit_price_usd))
        if price < Decimal("0.00"):
            raise ValueError("unit_price_usd cannot be negative")
        repo.upsert_menu_item(
            code=code,
            display_name=display_name,
            category=category,
            unit_price=price,
            is_active=is_active,
        )
        updated = repo.get_menu_catalog(active_only=False).get(code)
        return {
            "code": code,
            "display_name": updated.display_name if updated else display_name,
            "category": updated.category if updated else category,
            "unit_price_usd": f"{updated.unit_price:.2f}" if updated else f"{price:.2f}",
            "is_active": updated.is_active if updated else is_active,
        }

    @mcp.tool()
    def get_customer_points(customer_id: str) -> dict[str, Any]:
        """Fetch current loyalty point balance for a customer."""
        balance = repo.get_customer_points(customer_id)
        return {
            "customer_id": customer_id,
            "points_balance": balance,
            "max_redeemable_points": (balance // 25) * 25,
            "max_redeemable_credit_usd": f"{(balance // 25):.2f}",
        }

    @mcp.tool()
    def quote_order_price(
        lines: list[dict[str, Any]],
        happy_hour: bool = False,
        customer_id: str | None = None,
        requested_points_to_redeem: int = 0,
    ) -> dict[str, Any]:
        """Deterministically calculate line totals, discounts, loyalty credit, and earned points."""
        parsed_lines = [
            LineItemInput(
                item_code=str(entry["item_code"]),
                quantity=int(entry["quantity"]),
                addon_codes=[str(c) for c in entry.get("addon_codes", [])],
            )
            for entry in lines
        ]
        menu_map = repo.get_menu_catalog(active_only=True)
        addons_map = repo.get_addons_catalog(active_only=True)
        available_points = (
            repo.get_customer_points(customer_id) if customer_id else 0
        )

        quote = quote_order(
            lines=parsed_lines,
            menu_by_code=menu_map,
            addons_by_code=addons_map,
            happy_hour=happy_hour,
            requested_points_to_redeem=requested_points_to_redeem,
            available_points=available_points,
        )

        return {
            "happy_hour": quote.happy_hour,
            "lines": [
                {
                    "item_code": l.item_code,
                    "item_name": l.item_name,
                    "quantity": l.quantity,
                    "item_unit_price_usd": f"{l.item_unit_price_usd:.2f}",
                    "addons": [
                        {
                            "code": a.code,
                            "display_name": a.display_name,
                            "unit_price_usd": f"{a.unit_price:.2f}",
                        }
                        for a in l.addons
                    ],
                    "unit_with_addons_usd": f"{l.unit_with_addons_usd:.2f}",
                    "line_total_usd": f"{l.line_total_usd:.2f}",
                }
                for l in quote.lines
            ],
            "subtotal_usd": f"{quote.subtotal_usd:.2f}",
            "discount_rule": quote.discount_rule,
            "discount_usd": f"{quote.discount_usd:.2f}",
            "discounted_subtotal_usd": f"{quote.discounted_subtotal_usd:.2f}",
            "points_redeemed": quote.points_redeemed,
            "loyalty_credit_usd": f"{quote.loyalty_credit_usd:.2f}",
            "net_payable_usd": f"{quote.net_payable_usd:.2f}",
            "points_earned": quote.points_earned,
            "raw_quote": asdict(quote),
        }

    return mcp.streamable_http_app()


def main() -> None:
    import uvicorn

    host = os.getenv("MCP_HOST", "0.0.0.0")
    port = int(os.getenv("MCP_PORT", "8001"))
    app = build_http_app()
    uvicorn.run(app, host=host, port=port)


if __name__ == "__main__":
    main()
