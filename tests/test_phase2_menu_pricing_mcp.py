import asyncio
import json
import socket
import threading
import time
from pathlib import Path

import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from eatery_mcp.servers.menu_pricing_server import build_http_app


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_menu_pricing_streamable_http(tmp_path: Path):
    db_file = tmp_path / "mcp_menu.db"
    port = _find_free_port()
    app = build_http_app(db_path=db_file, seed=True)

    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    deadline = time.time() + 5.0
    while time.time() < deadline:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                break
        time.sleep(0.05)

    url = f"http://127.0.0.1:{port}/mcp"

    async def _exercise():
        async with streamable_http_client(url) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                tools_resp = await session.list_tools()
                tool_names = {t.name for t in tools_resp.tools}
                assert {"list_menu", "upsert_menu_item", "get_customer_points", "quote_order_price"}.issubset(tool_names)

                quote_res = await session.call_tool(
                    "quote_order_price",
                    arguments={
                        "lines": [{"item_code": "latte", "quantity": 2, "addon_codes": ["oat_milk"]}],
                        "happy_hour": False,
                        "customer_id": "CUST-101",
                        "requested_points_to_redeem": 0,
                    },
                )
                payload = json.loads(quote_res.content[0].text)
                assert payload["subtotal_usd"] == "9.30"
                assert payload["net_payable_usd"] == "9.30"
                assert payload["points_earned"] == 9

                await session.call_tool(
                    "upsert_menu_item",
                    arguments={
                        "code": "latte",
                        "display_name": "House Latte",
                        "category": "coffee",
                        "unit_price_usd": "4.50",
                        "is_active": True,
                    },
                )
                quote_after_price_change = await session.call_tool(
                    "quote_order_price",
                    arguments={
                        "lines": [{"item_code": "latte", "quantity": 2, "addon_codes": ["oat_milk"]}],
                        "happy_hour": False,
                    },
                )
                after_payload = json.loads(quote_after_price_change.content[0].text)
                assert after_payload["subtotal_usd"] == "10.50"
                assert after_payload["discount_rule"] == "normal_over_10_10_pct"
                assert after_payload["discount_usd"] == "1.05"
                assert after_payload["net_payable_usd"] == "9.45"

    try:
        asyncio.run(_exercise())
    finally:
        server.should_exit = True
        thread.join(timeout=3.0)
