import asyncio
import json
import socket
import threading
import time
from pathlib import Path

import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from eatery_core.db.repository import EateryRepository
from eatery_core.domain.models import LineItemInput
from eatery_mcp.servers.receipt_server import build_receipt_http_app


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_receipt_streamable_http(tmp_path: Path):
    db_file = tmp_path / "mcp_receipt.db"
    repo = EateryRepository(db_file, seed=True)
    order = repo.create_order(
        order_id="ORD-4001",
        customer_id="CUST-101",
        happy_hour=False,
        requested_points_to_redeem=0,
        lines=[LineItemInput(item_code="latte", quantity=2, addon_codes=["oat_milk"])],
    )
    intent = repo.create_payment_intent(order_id=order["order_id"], idempotency_key="idem-4001")
    repo.settle_payment(intent["payment_id"], succeeded=True)

    port = _find_free_port()
    app = build_receipt_http_app(db_path=db_file, seed=False)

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
                res = await session.call_tool("render_receipt", arguments={"order_id": "ORD-4001"})
                payload = json.loads(res.content[0].text)
                assert payload["order_status"] == "SETTLED"
                assert "House Latte" in payload["receipt_text"]
                assert "Oat Milk Upgrade" in payload["receipt_text"]
                assert "Net Payable    : $9.30" in payload["receipt_text"]

    try:
        asyncio.run(_exercise())
    finally:
        server.should_exit = True
        thread.join(timeout=3.0)
