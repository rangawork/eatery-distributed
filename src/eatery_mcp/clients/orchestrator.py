from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from eatery_core.domain.models import Addon, LineItemInput, MenuItem
from eatery_mcp.clients.parser import DeterministicOrderParser, OrderParser


def _extract_tool_json(call_result: Any) -> dict[str, Any]:
    if not call_result.content:
        raise ValueError("MCP tool returned empty content")
    text = call_result.content[0].text
    return json.loads(text)


@dataclass
class EateryOrderOrchestrator:
    """Coordinates Menu/Pricing, Async Payment, and Receipt MCP servers over Streamable HTTP."""

    menu_pricing_url: str
    payment_url: str
    receipt_url: str
    parser: OrderParser = field(default_factory=DeterministicOrderParser)

    async def fetch_catalog(self) -> tuple[list[MenuItem], list[Addon]]:
        async with streamable_http_client(self.menu_pricing_url) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                res = await session.call_tool("list_menu", arguments={"active_only": True})
                data = _extract_tool_json(res)

        menu_items = [
            MenuItem(
                code=m["code"],
                display_name=m["display_name"],
                category=m["category"],
                unit_price=m["unit_price_usd"],
                is_active=bool(m["is_active"]),
            )
            for m in data.get("menu_items", [])
        ]
        addons = [
            Addon(
                code=a["code"],
                display_name=a["display_name"],
                unit_price=a["unit_price_usd"],
                is_active=bool(a["is_active"]),
            )
            for a in data.get("addons", [])
        ]
        return menu_items, addons

    async def quote_from_text(
        self,
        raw_order_text: str,
        happy_hour: bool = False,
        customer_id: str | None = None,
        requested_points_to_redeem: int = 0,
    ) -> tuple[list[LineItemInput], dict[str, Any]]:
        menu_items, addons = await self.fetch_catalog()
        lines = self.parser.parse_lines(raw_order_text, menu_items=menu_items, addons=addons)
        serialized_lines = [
            {
                "item_code": l.item_code,
                "quantity": l.quantity,
                "addon_codes": l.addon_codes,
            }
            for l in lines
        ]

        async with streamable_http_client(self.menu_pricing_url) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                quote_res = await session.call_tool(
                    "quote_order_price",
                    arguments={
                        "lines": serialized_lines,
                        "happy_hour": happy_hour,
                        "customer_id": customer_id,
                        "requested_points_to_redeem": requested_points_to_redeem,
                    },
                )
                return lines, _extract_tool_json(quote_res)

    async def submit_order_async_payment(
        self,
        order_id: str,
        idempotency_key: str,
        lines: list[LineItemInput],
        customer_id: str | None = None,
        happy_hour: bool = False,
        requested_points_to_redeem: int = 0,
    ) -> dict[str, Any]:
        serialized_lines = [
            {
                "item_code": l.item_code,
                "quantity": l.quantity,
                "addon_codes": l.addon_codes,
            }
            for l in lines
        ]
        async with streamable_http_client(self.payment_url) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                res = await session.call_tool(
                    "create_order_and_payment_intent",
                    arguments={
                        "order_id": order_id,
                        "idempotency_key": idempotency_key,
                        "lines": serialized_lines,
                        "customer_id": customer_id,
                        "happy_hour": happy_hour,
                        "requested_points_to_redeem": requested_points_to_redeem,
                    },
                )
                return _extract_tool_json(res)

    async def check_payment_status(self, order_id: str) -> dict[str, Any]:
        async with streamable_http_client(self.payment_url) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                res = await session.call_tool("get_payment_status", arguments={"order_id": order_id})
                return _extract_tool_json(res)

    async def settle_payment(
        self,
        payment_id: str,
        succeeded: bool = True,
        delay_seconds: float = 0.0,
        failure_reason: str | None = None,
    ) -> dict[str, Any]:
        async with streamable_http_client(self.payment_url) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                res = await session.call_tool(
                    "settle_payment_async",
                    arguments={
                        "payment_id": payment_id,
                        "succeeded": succeeded,
                        "delay_seconds": delay_seconds,
                        "failure_reason": failure_reason,
                    },
                )
                return _extract_tool_json(res)

    async def fetch_receipt(self, order_id: str) -> dict[str, Any]:
        async with streamable_http_client(self.receipt_url) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                res = await session.call_tool("render_receipt", arguments={"order_id": order_id})
                return _extract_tool_json(res)
