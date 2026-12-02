import asyncio
import json
import socket
import threading
import time
from pathlib import Path

import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from eatery_mcp.servers.payment_server import build_payment_http_app


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_async_payment_streamable_http(tmp_path: Path):
    db_file = tmp_path / "mcp_payment.db"
    port = _find_free_port()
    app = build_payment_http_app(db_path=db_file, seed=True)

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

                create_res = await session.call_tool(
                    "create_order_and_payment_intent",
                    arguments={
                        "order_id": "ORD-3001",
                        "idempotency_key": "idem-3001",
                        "customer_id": "CUST-102",
                        "happy_hour": True,
                        "requested_points_to_redeem": 25,
                        "lines": [{"item_code": "latte", "quantity": 2, "addon_codes": ["oat_milk"]}],
                    },
                )
                created = json.loads(create_res.content[0].text)
                assert created["order_status"] == "PAYMENT_PENDING"
                assert created["payment_status"] == "PENDING"
                # 2 * 4.65 = 9.30 -> 25% happy hour = 2.33 discount -> 6.97 -> 25 pts ($1.00) = 5.97 -> 5 pts earned
                assert created["amount_usd"] == "5.97"
                assert created["points_earned_on_settlement"] == 5

                # Caller checks status via MCP tool before settlement finishes
                status_before = await session.call_tool(
                    "get_payment_status",
                    arguments={"order_id": "ORD-3001"},
                )
                before_payload = json.loads(status_before.content[0].text)
                assert before_payload["order_status"] == "PAYMENT_PENDING"

                # Simulate async settlement with a short delay
                settled_res = await session.call_tool(
                    "settle_payment_async",
                    arguments={
                        "payment_id": created["payment_id"],
                        "succeeded": True,
                        "delay_seconds": 0.1,
                    },
                )
                settled = json.loads(settled_res.content[0].text)
                assert settled["order_status"] == "SETTLED"
                # CUST-102 started with 25 -> redeemed 25 + earned 5 = 5 points
                assert settled["customer_points_balance"] == 5

    try:
        asyncio.run(_exercise())
    finally:
        server.should_exit = True
        thread.join(timeout=3.0)
