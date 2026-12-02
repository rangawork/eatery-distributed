from __future__ import annotations

import argparse
import asyncio
import os
import uuid

from eatery_core.db.repository import EateryRepository
from eatery_mcp.clients.orchestrator import EateryOrderOrchestrator
from eatery_mcp.clients.parser import CloudLLMOrderParser, DeterministicOrderParser


async def _run(args: argparse.Namespace) -> None:
    if args.seed:
        EateryRepository(db_path=args.db_path, seed=True)

    llm_parser = CloudLLMOrderParser.from_env()
    parser = llm_parser if (llm_parser is not None and not args.deterministic) else DeterministicOrderParser()
    parser_name = type(parser).__name__

    orch = EateryOrderOrchestrator(
        menu_pricing_url=args.menu_url,
        payment_url=args.payment_url,
        receipt_url=args.receipt_url,
        parser=parser,
    )

    order_id = args.order_id or f"ORD-{uuid.uuid4().hex[:6].upper()}"
    idem_key = f"idem-{order_id}"

    print(f"Using parser : {parser_name}")
    print(f"Order text   : {args.text}")

    lines, quote = await orch.quote_from_text(
        raw_order_text=args.text,
        happy_hour=args.happy_hour,
        customer_id=args.customer_id,
        requested_points_to_redeem=args.redeem_points,
    )
    print(f"Parsed lines : {lines}")
    print(
        f"Quote        : subtotal=${quote['subtotal_usd']}, "
        f"discount=${quote['discount_usd']} ({quote['discount_rule']}), "
        f"credit=${quote['loyalty_credit_usd']}, "
        f"net=${quote['net_payable_usd']}, earn_pts={quote['points_earned']}"
    )

    intent = await orch.submit_order_async_payment(
        order_id=order_id,
        idempotency_key=idem_key,
        lines=lines,
        customer_id=args.customer_id,
        happy_hour=args.happy_hour,
        requested_points_to_redeem=args.redeem_points,
    )
    print(
        f"Intent       : order={intent['order_id']} status={intent['order_status']} "
        f"payment={intent['payment_id']} ({intent['payment_status']})"
    )

    status_mid = await orch.check_payment_status(order_id)
    print(f"Status check : {status_mid['order_status']}")

    settled = await orch.settle_payment(
        payment_id=intent["payment_id"],
        succeeded=True,
        delay_seconds=args.settle_delay,
    )
    print(f"Settled      : status={settled['order_status']} loyalty_balance={settled['customer_points_balance']}")

    receipt = await orch.fetch_receipt(order_id)
    print("\n" + receipt["receipt_text"])


def main() -> None:
    p = argparse.ArgumentParser(description="Run live eatery order flow against local MCP servers.")
    p.add_argument("--text", required=True, help="Natural language order request")
    p.add_argument("--customer-id", default="CUST-101")
    p.add_argument("--happy-hour", action="store_true")
    p.add_argument("--redeem-points", type=int, default=0)
    p.add_argument("--settle-delay", type=float, default=0.5)
    p.add_argument("--order-id", default=None)
    p.add_argument("--seed", action="store_true", help="Seed DB before running")
    p.add_argument("--deterministic", action="store_true", help="Force deterministic parser")
    p.add_argument("--db-path", default=os.getenv("EATERY_DB_PATH", r"D:\work\eatery-distributed\data\eatery_dev.db"))
    p.add_argument("--menu-url", default="http://127.0.0.1:8001/mcp")
    p.add_argument("--payment-url", default="http://127.0.0.1:8002/mcp")
    p.add_argument("--receipt-url", default="http://127.0.0.1:8003/mcp")
    args = p.parse_args()
    asyncio.run(_run(args))


if __name__ == "__main__":
    main()
