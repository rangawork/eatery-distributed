import asyncio
import json
import socket
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import MagicMock, patch

import uvicorn

from eatery_mcp.clients.orchestrator import EateryOrderOrchestrator
from eatery_mcp.clients.parser import CloudLLMOrderParser, DeterministicOrderParser
from eatery_mcp.servers.menu_pricing_server import build_http_app as build_menu_app
from eatery_mcp.servers.payment_server import build_payment_http_app
from eatery_mcp.servers.receipt_server import build_receipt_http_app


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextmanager
def _run_uvicorn(app):
    port = _find_free_port()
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

    endpoint = f"http://127.0.0.1:{port}/mcp"
    try:
        yield endpoint
    finally:
        server.should_exit = True
        thread.join(timeout=3.0)


def test_deterministic_parser_phrases():
    from eatery_core.db.repository import EateryRepository

    repo = EateryRepository(":memory:", seed=True)
    menu = list(repo.get_menu_catalog().values())
    addons = list(repo.get_addons_catalog().values())

    parser = DeterministicOrderParser()
    lines = parser.parse_lines(
        "two House Latte with Oat Milk and one Chocolate Cake",
        menu_items=menu,
        addons=addons,
    )
    assert len(lines) == 2
    assert lines[0].item_code == "latte"
    assert lines[0].quantity == 2
    assert lines[0].addon_codes == ["oat_milk"]
    assert lines[1].item_code == "chocolate_cake"
    assert lines[1].quantity == 1


def test_cloud_llm_parser_adapter_with_fallback():
    from eatery_core.db.repository import EateryRepository

    repo = EateryRepository(":memory:", seed=True)
    menu = list(repo.get_menu_catalog().values())
    addons = list(repo.get_addons_catalog().values())

    fake_response = MagicMock()
    fake_response.raise_for_status.return_value = None
    fake_response.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": json.dumps(
                        {
                            "lines": [
                                {
                                    "item_code": "latte",
                                    "quantity": 2,
                                    "addon_codes": ["oat_milk", "extra_shot"],
                                }
                            ]
                        }
                    )
                }
            }
        ]
    }

    with patch("eatery_mcp.clients.parser.httpx.Client") as mock_client_cls:
        mock_client = MagicMock()
        mock_client.__enter__.return_value = mock_client
        mock_client.__exit__.return_value = None
        mock_client.post.return_value = fake_response
        mock_client_cls.return_value = mock_client

        llm_parser = CloudLLMOrderParser(api_key="test-key", model="gpt-4o-mini")
        lines = llm_parser.parse_lines("give me two oat lattes with extra shot", menu, addons)
        assert len(lines) == 1
        assert lines[0].item_code == "latte"
        assert lines[0].quantity == 2
        assert lines[0].addon_codes == ["oat_milk", "extra_shot"]


def test_end_to_end_three_server_mcp_flow(tmp_path: Path):
    db_file = tmp_path / "e2e_eatery.db"

    with (
        _run_uvicorn(build_menu_app(db_path=db_file, seed=True)) as menu_url,
        _run_uvicorn(build_payment_http_app(db_path=db_file, seed=False)) as payment_url,
        _run_uvicorn(build_receipt_http_app(db_path=db_file, seed=False)) as receipt_url,
    ):
        orch = EateryOrderOrchestrator(
            menu_pricing_url=menu_url,
            payment_url=payment_url,
            receipt_url=receipt_url,
            parser=DeterministicOrderParser(),
        )

        async def _flow():
            lines, quote = await orch.quote_from_text(
                raw_order_text="two House Latte with Oat Milk",
                happy_hour=False,
                customer_id="CUST-101",
                requested_points_to_redeem=0,
            )
            assert quote["subtotal_usd"] == "9.30"
            assert quote["net_payable_usd"] == "9.30"

            intent = await orch.submit_order_async_payment(
                order_id="ORD-5001",
                idempotency_key="idem-5001",
                lines=lines,
                customer_id="CUST-101",
                happy_hour=False,
                requested_points_to_redeem=0,
            )
            assert intent["order_status"] == "PAYMENT_PENDING"
            assert intent["payment_status"] == "PENDING"

            status_mid = await orch.check_payment_status("ORD-5001")
            assert status_mid["order_status"] == "PAYMENT_PENDING"

            settled = await orch.settle_payment(
                payment_id=intent["payment_id"],
                succeeded=True,
                delay_seconds=0.05,
            )
            assert settled["order_status"] == "SETTLED"
            assert settled["customer_points_balance"] == 69

            receipt = await orch.fetch_receipt("ORD-5001")
            assert receipt["order_status"] == "SETTLED"
            assert "House Latte" in receipt["receipt_text"]
            assert "Net Payable    : $9.30" in receipt["receipt_text"]

        asyncio.run(_flow())
