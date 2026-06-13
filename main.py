"""
Retail Store Agent Simulation — A2A edition.

Start-up sequence:
  1. Launch Seller A, B, C each as an independent A2A HTTP server
     (FastAPI + uvicorn, background daemon threads, ports 8101-8103)
  2. Wait until all three are healthy (GET /.well-known/agent.json)
  3. Store Agent discovers each seller via AgentCard over HTTP
  4. Interactive CLI loop — manager types commands, store agent acts
"""

import sys
import time
import threading
import httpx
import uvicorn
from fastapi import FastAPI

from config import PRODUCTS, REORDER_THRESHOLD, SELLER_PORTS, SELLER_PROFILES
from models.inventory import Inventory
from agents.seller_agent import SellerAgentExecutor
from agents.store_agent import StoreAgent
from agents.a2a.server import build_app
from utils.logger import ConversationLogger
from a2a import types as t

BANNER = """
╔══════════════════════════════════════════════════════════╗
║     RETAIL STORE AGENT SIMULATION  —  A2A Edition        ║
║     Powered by Gemini 2.5 Flash  ×  A2A Protocol         ║
╚══════════════════════════════════════════════════════════╝
"""

HELP_TEXT = """
Commands:
  sold <n> <product>   — e.g.  sold 7 ACs  |  sold 3 refrigerators
  inventory            — show current stock levels
  help                 — show this message
  quit / exit          — end simulation

All conversations (including A2A HTTP messages) → conversations.log
"""


def build_seller_card(seller_id: str) -> t.AgentCard:
    profile = SELLER_PROFILES[seller_id]
    port    = SELLER_PORTS[seller_id]
    return t.AgentCard(
        name=profile["display_name"],
        description=(
            f"{profile['display_name']} — overall rating {profile['overall_rating']}★.  "
            f"Stocks {len(profile['available_products'])}/10 product types."
        ),
        version="1.0",
        skills=[
            t.AgentSkill(id="rfq",      name="Request For Quote",
                         description="Quote a product and quantity"),
            t.AgentSkill(id="offer",    name="Negotiate Offer",
                         description="Accept, counter, or reject a price offer"),
            t.AgentSkill(id="confirm",  name="Order Confirmation",
                         description="Acknowledge a confirmed purchase order"),
        ],
    )


def start_seller_server(seller_id: str, logger) -> None:
    """Launch one seller's A2A HTTP server in a daemon thread."""
    port     = SELLER_PORTS[seller_id]
    executor = SellerAgentExecutor(seller_id, logger)
    card     = build_seller_card(seller_id)
    app      = build_app(executor, card)

    config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=port,
        log_level="error",    # suppress uvicorn access logs
        access_log=False,
    )
    server = uvicorn.Server(config)

    thread = threading.Thread(target=server.run, daemon=True, name=f"seller-{seller_id}")
    thread.start()


def wait_for_sellers(timeout: int = 20) -> bool:
    """Poll each seller's health endpoint until all respond or timeout."""
    deadline = time.time() + timeout
    pending  = set(SELLER_PORTS.keys())

    while pending and time.time() < deadline:
        for sid in list(pending):
            port = SELLER_PORTS[sid]
            try:
                r = httpx.get(f"http://localhost:{port}/.well-known/agent-card.json", timeout=1)
                if r.status_code == 200:
                    pending.discard(sid)
            except Exception:
                pass
        if pending:
            time.sleep(0.3)

    return len(pending) == 0


def print_inventory(inventory: Inventory):
    stock = inventory.get_all_stock()
    print(f"\n  {'Product':<28}  {'Stock':>5}  Level")
    print(f"  {'─'*28}  {'─'*5}  {'─'*12}")
    for product, qty in stock.items():
        filled  = "█" * qty
        empty   = "░" * (10 - qty)
        warning = " ⚠" if qty < REORDER_THRESHOLD else ""
        print(f"  {product:<28}  {qty:>5}  {filled}{empty}{warning}")
    print()


def main():
    print(BANNER)

    logger    = ConversationLogger("conversations.log")
    inventory = Inventory()

    # ── 1. Start seller A2A servers ───────────────────────────────────
    print("Starting seller A2A servers …")
    for sid in SELLER_PORTS:
        start_seller_server(sid, logger)
        print(f"  {sid} → http://localhost:{SELLER_PORTS[sid]}")

    print("\nWaiting for sellers to come online ", end="", flush=True)
    ok = wait_for_sellers(timeout=20)
    print()

    if not ok:
        print("ERROR: Seller servers did not start in time. Exiting.")
        sys.exit(1)

    print("All sellers online ✓\n")

    # ── 2. Store agent discovers sellers via A2A ──────────────────────
    store_agent = StoreAgent(inventory, logger)

    print("Store initialised — 10 units of each product in stock.")
    print("Conversations logged to: conversations.log")
    print(HELP_TEXT)

    # ── 3. Interactive loop ───────────────────────────────────────────
    while True:
        try:
            raw = input("Store Manager > ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nExiting simulation.")
            break

        if not raw:
            continue
        cmd = raw.lower()

        if cmd in ("quit", "exit", "q"):
            print("\nSimulation ended. Full log saved to conversations.log")
            break

        if cmd == "inventory":
            print_inventory(inventory)
            continue

        if cmd == "help":
            print(HELP_TEXT)
            continue

        response = store_agent.process(raw)
        print(f"\n\033[1m\033[94m{'─'*62}")
        print("  Store Agent Summary")
        print(f"{'─'*62}\033[0m")
        for line in response.splitlines():
            print(f"  {line}")
        print()


if __name__ == "__main__":
    main()
