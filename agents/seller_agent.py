"""
SellerAgent — an A2A AgentExecutor backed by a Gemini LLM.

Each seller runs as an independent HTTP server (FastAPI + uvicorn).
The store agent reaches it over the A2A protocol:
  GET  /.well-known/agent.json   → AgentCard (discovery)
  POST /rpc                      → JSON-RPC  (tasks/send)

Incoming message data payload shapes
─────────────────────────────────────
  RFQ:
    { "action": "rfq", "product": "...", "quantity": N }

  OFFER:
    { "action": "offer", "product": "...", "quantity": N,
      "price": F, "round": N }

  ORDER CONFIRM:
    { "action": "confirm", "product": "...", "quantity": N, "price": F }

Outgoing artifact data payload shapes
──────────────────────────────────────
  RFQ response:
    { "can_supply": bool, "quoted_price": F, "message": "..." }

  OFFER response:
    { "decision": "accept"|"counter"|"reject",
      "counter_price": F|null, "message": "..." }

  CONFIRM response:
    { "message": "..." }
"""

import asyncio
import functools
import json
import random

from google import genai
from google.genai import types as gtypes
from a2a import types as t
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events.event_queue import EventQueue
from a2a.server.tasks.task_updater import TaskUpdater

from config import GEMINI_API_KEY, GEMINI_MODEL, BASE_PRICES, SELLER_PROFILES
from utils.prompts import SELLER_PERSONAS


# ── JSON response schemas ─────────────────────────────────────────────────────

_RFQ_SCHEMA = gtypes.Schema(
    type=gtypes.Type.OBJECT,
    properties={
        "message":      gtypes.Schema(type=gtypes.Type.STRING),
        "can_supply":   gtypes.Schema(type=gtypes.Type.BOOLEAN),
        "quoted_price": gtypes.Schema(type=gtypes.Type.NUMBER),
    },
    required=["message", "can_supply"],
)

_OFFER_SCHEMA = gtypes.Schema(
    type=gtypes.Type.OBJECT,
    properties={
        "message":       gtypes.Schema(type=gtypes.Type.STRING),
        "decision":      gtypes.Schema(type=gtypes.Type.STRING,
                             enum=["accept", "counter", "reject"]),
        "counter_price": gtypes.Schema(type=gtypes.Type.NUMBER),
    },
    required=["message", "decision"],
)

_CONFIRM_SCHEMA = gtypes.Schema(
    type=gtypes.Type.OBJECT,
    properties={
        "message": gtypes.Schema(type=gtypes.Type.STRING),
    },
    required=["message"],
)


class SellerAgentExecutor(AgentExecutor):
    """
    A2A AgentExecutor for a seller agent.

    Handles incoming A2A tasks, delegates to Gemini for natural language,
    enforces hard business constraints in Python, and emits the result
    as an artifact on the event queue.
    """

    def __init__(self, seller_id: str, logger):
        self.seller_id = seller_id
        self.profile   = SELLER_PROFILES[seller_id]
        self.logger    = logger

        self._gemini   = genai.Client(api_key=GEMINI_API_KEY)

        # Running stock
        self.stock: dict[str, int] = {
            p: random.randint(10, 25)
            for p in self.profile["available_products"]
        }

        # Conversation history with the store (persists across session)
        self._history: list = []

        # Quoted prices locked per negotiation session: product -> price
        self._session_prices: dict[str, float] = {}

    # ── A2A AgentExecutor interface ───────────────────────────────────

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        updater = TaskUpdater(event_queue, context.task_id, context.context_id)

        try:
            data = self._extract_data(context)
            action = data.get("action", "")

            loop = asyncio.get_running_loop()

            if action == "rfq":
                result = await loop.run_in_executor(
                    None, functools.partial(self._handle_rfq, data))
            elif action == "offer":
                result = await loop.run_in_executor(
                    None, functools.partial(self._handle_offer, data))
            elif action == "confirm":
                result = await loop.run_in_executor(
                    None, functools.partial(self._handle_confirm, data))
            else:
                result = {"error": f"Unknown action: {action}"}

            # Emit result as an artifact raw-bytes part
            payload = json.dumps(result).encode()
            await updater.add_artifact(parts=[t.Part(raw=payload)])
            await updater.complete()

        except Exception as exc:
            error_payload = json.dumps({"error": str(exc)}).encode()
            await updater.add_artifact(parts=[t.Part(raw=error_payload)])
            await updater.complete()

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        pass

    # ── Message extraction ────────────────────────────────────────────

    @staticmethod
    def _extract_data(context: RequestContext) -> dict:
        """Pull the structured payload from the incoming A2A message (raw bytes part)."""
        for part in context.message.parts:
            if part.HasField("raw"):
                try:
                    return json.loads(part.raw.decode())
                except Exception:
                    pass
        return {}

    # ── Action handlers ───────────────────────────────────────────────

    def _handle_rfq(self, data: dict) -> dict:
        product  = data["product"]
        quantity = int(data["quantity"])

        # Hard checks
        if product not in self.profile["available_products"]:
            return {"can_supply": False, "quoted_price": None,
                    "message": f"Sorry, we don't carry {product}."}

        available = self.stock.get(product, 0)
        if available < quantity:
            return {"can_supply": False, "quoted_price": None,
                    "message": (f"We only have {available} units of {product} — "
                                f"can't fulfil {quantity}.")}

        # Compute and lock session price
        price = round(
            BASE_PRICES[product] * self.profile["price_factor"]
            * (1 + random.uniform(-0.03, 0.03)), 2
        )
        self._session_prices[product] = price

        prompt = (
            f"[INCOMING RFQ]\n"
            f"Product  : {product}\n"
            f"Quantity : {quantity} units\n\n"
            f"[YOUR CONTEXT]\n"
            f"Stock available : {available} units\n"
            f"Product rating  : {self.profile['product_ratings'][product]}★\n"
            f"Your price      : ${price:,.2f}/unit\n\n"
            f"Respond with your quote and a brief, in-character pitch."
        )
        result = self._call_llm(prompt, _RFQ_SCHEMA)

        # Anchor price to what we computed
        if not result.get("quoted_price") or \
                abs(result["quoted_price"] - price) / price > 0.05:
            result["quoted_price"] = price

        result.update({
            "can_supply":             True,
            "unit_price":             result["quoted_price"],
            "total_price":            round(result["quoted_price"] * quantity, 2),
            "product_rating":         self.profile["product_ratings"][product],
            "seller_overall_rating":  self.profile["overall_rating"],
            "available_quantity":     available,
            "seller":                 self.seller_id,
            "display_name":           self.profile["display_name"],
            "product":                product,
            "quantity":               quantity,
        })
        return result

    def _handle_offer(self, data: dict) -> dict:
        product   = data["product"]
        quantity  = int(data["quantity"])
        offered   = float(data["price"])
        round_num = int(data["round"])

        quoted = self._session_prices.get(
            product,
            round(BASE_PRICES[product] * self.profile["price_factor"], 2)
        )
        floor = round(quoted * (1 - self.profile["max_discount"]), 2)

        if offered < floor:
            prompt = (
                f"[INCOMING OFFER — Round {round_num}]\n"
                f"Product: {product}  |  Quantity: {quantity}  "
                f"|  Offered: ${offered:,.2f}/unit\n"
                f"This is below your absolute minimum. Reject it firmly but politely."
            )
            result = self._call_llm(prompt, _OFFER_SCHEMA)
            result["decision"]      = "reject"
            result["counter_price"] = None
            return result

        prompt = (
            f"[INCOMING OFFER — Round {round_num}]\n"
            f"Product: {product}  |  Quantity: {quantity}\n"
            f"Offered: ${offered:,.2f}/unit  |  Your quote: ${quoted:,.2f}/unit\n\n"
            f"[PRIVATE — do not reveal]\n"
            f"Your absolute floor: ${floor:,.2f}/unit\n"
            f"Round {round_num} of 6 — in round 4+ be more willing to close.\n\n"
            f"Decide: accept, counter (between ${offered:,.2f} and ${quoted:,.2f}), or reject."
        )
        result = self._call_llm(prompt, _OFFER_SCHEMA)

        decision = result.get("decision", "counter")
        if decision == "counter":
            cp = float(result.get("counter_price") or quoted)
            result["counter_price"] = round(max(floor, min(cp, quoted)), 2)
        elif decision == "accept":
            result["counter_price"] = offered

        result["decision"] = decision
        return result

    def _handle_confirm(self, data: dict) -> dict:
        product  = data["product"]
        quantity = int(data["quantity"])
        price    = float(data["price"])

        self.stock[product] = max(0, self.stock.get(product, 0) - quantity)
        self._session_prices.pop(product, None)

        prompt = (
            f"[ORDER CONFIRMED]\n"
            f"Product: {product}  |  Quantity: {quantity}  "
            f"|  Price: ${price:,.2f}/unit  "
            f"|  Total: ${price * quantity:,.2f}\n\n"
            f"Send a brief professional acknowledgement, in-character."
        )
        return self._call_llm(prompt, _CONFIRM_SCHEMA)

    # ── Gemini call ───────────────────────────────────────────────────

    def _call_llm(self, user_message: str, schema: gtypes.Schema) -> dict:
        self._history.append(
            gtypes.Content(role="user", parts=[gtypes.Part(text=user_message)])
        )
        response = self._gemini.models.generate_content(
            model=GEMINI_MODEL,
            contents=self._history,
            config=gtypes.GenerateContentConfig(
                system_instruction=SELLER_PERSONAS[self.seller_id],
                response_mime_type="application/json",
                response_schema=schema,
            ),
        )
        raw = response.text or "{}"
        self._history.append(
            gtypes.Content(role="model", parts=[gtypes.Part(text=raw)])
        )
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return {"message": raw}
