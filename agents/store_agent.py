import random
from google import genai
from google.genai import types

from config import (
    GEMINI_API_KEY, GEMINI_MODEL, REORDER_QUANTITY,
    SCORING_WEIGHTS, QUALITY_PENALTY_THRESHOLD, QUALITY_PENALTY_MULTIPLIER,
    SELLER_PORTS,
)
from agents.a2a.client import send_message_sync, fetch_card_sync
from utils.prompts import STORE_AGENT_SYSTEM_PROMPT


class StoreAgent:
    def __init__(self, inventory, logger):
        self.inventory = inventory
        self.logger    = logger

        # Discover each seller's AgentCard over A2A (HTTP GET /.well-known/agent.json)
        self._seller_cards = {}
        self._seller_urls  = {}
        for seller_id, port in SELLER_PORTS.items():
            url = f"http://localhost:{port}"
            self.logger.log("Store Agent", seller_id,
                            f"[A2A DISCOVERY] Fetching AgentCard from {url}/.well-known/agent.json")
            card = fetch_card_sync(url)
            self._seller_cards[seller_id] = card
            self._seller_urls[seller_id]  = url
            self.logger.log(seller_id, "Store Agent",
                            f"[A2A DISCOVERY] AgentCard received — \"{card.name}\"  "
                            f"skills: {[s.id for s in card.skills]}")

        self._client = genai.Client(api_key=GEMINI_API_KEY)

        # Tool registry — Gemini will call these by name
        self._tools = {
            "record_sale":           self._record_sale,
            "check_inventory":       self._check_inventory,
            "get_all_inventory":     self._get_all_inventory,
            "request_quotes":        self._request_quotes,
            "evaluate_quotes":       self._evaluate_quotes,
            "negotiate_with_seller": self._negotiate_with_seller,
            "place_order":           self._place_order,
            "flag_shortage":         self._flag_shortage,
        }

        self._tool_declarations = types.Tool(function_declarations=[
            types.FunctionDeclaration(
                name="record_sale",
                description="Record units sold by the store and update inventory.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "product_name":  types.Schema(type=types.Type.STRING,
                            description="Exact product name, e.g. 'Air Conditioner'"),
                        "quantity_sold": types.Schema(type=types.Type.INTEGER,
                            description="Number of units sold"),
                    },
                    required=["product_name", "quantity_sold"],
                ),
            ),
            types.FunctionDeclaration(
                name="check_inventory",
                description="Check current stock level for one product.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "product_name": types.Schema(type=types.Type.STRING,
                            description="Exact product name"),
                    },
                    required=["product_name"],
                ),
            ),
            types.FunctionDeclaration(
                name="get_all_inventory",
                description="Get stock levels for all products.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={},
                ),
            ),
            types.FunctionDeclaration(
                name="request_quotes",
                description="Request price quotes from all three sellers for a product.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "product_name": types.Schema(type=types.Type.STRING,
                            description="Product to quote"),
                        "quantity":     types.Schema(type=types.Type.INTEGER,
                            description="Number of units needed"),
                    },
                    required=["product_name", "quantity"],
                ),
            ),
            types.FunctionDeclaration(
                name="evaluate_quotes",
                description=(
                    "Score and rank a list of quotes using the store's weighted formula "
                    "(price 40%, product quality rating 40%, seller reputation 20%). "
                    "Always call this after request_quotes and before negotiating. "
                    "Returns ranked quotes with composite scores and a recommendation."
                ),
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "quotes": types.Schema(
                            type=types.Type.ARRAY,
                            description="The list of quote dicts returned by request_quotes",
                            items=types.Schema(type=types.Type.OBJECT),
                        ),
                    },
                    required=["quotes"],
                ),
            ),
            types.FunctionDeclaration(
                name="negotiate_with_seller",
                description=(
                    "Run a multi-round price negotiation (up to 6 rounds) with one seller. "
                    "Provide an opening offer and a maximum acceptable price."
                ),
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "seller_name":           types.Schema(type=types.Type.STRING,
                            description="'Seller A', 'Seller B', or 'Seller C'"),
                        "product_name":          types.Schema(type=types.Type.STRING),
                        "quantity":              types.Schema(type=types.Type.INTEGER),
                        "initial_offer_price":   types.Schema(type=types.Type.NUMBER,
                            description="Opening bid per unit (~10-15% below quoted price)"),
                        "max_acceptable_price":  types.Schema(type=types.Type.NUMBER,
                            description="Walk-away price per unit (5-8% below quoted)"),
                    },
                    required=["seller_name", "product_name", "quantity",
                              "initial_offer_price", "max_acceptable_price"],
                ),
            ),
            types.FunctionDeclaration(
                name="place_order",
                description="Finalise an order with a seller and restock inventory.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "seller_name":   types.Schema(type=types.Type.STRING),
                        "product_name":  types.Schema(type=types.Type.STRING),
                        "quantity":      types.Schema(type=types.Type.INTEGER),
                        "agreed_price":  types.Schema(type=types.Type.NUMBER,
                            description="Negotiated price per unit"),
                    },
                    required=["seller_name", "product_name", "quantity", "agreed_price"],
                ),
            ),
            types.FunctionDeclaration(
                name="flag_shortage",
                description="Report that a product cannot be sourced from any seller.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "product_name": types.Schema(type=types.Type.STRING),
                        "reason":       types.Schema(type=types.Type.STRING,
                            description="Why no seller could supply it"),
                    },
                    required=["product_name", "reason"],
                ),
            ),
        ])

        self._history = []

    # ── Manager interface ─────────────────────────────────────────────

    def process(self, message: str) -> str:
        self.logger.log("Store Manager", "Store Agent", message)
        self.logger.section(f"Agent Processing: \"{message}\"")

        self._history.append(types.Content(
            role="user",
            parts=[types.Part(text=message)],
        ))

        config = types.GenerateContentConfig(
            system_instruction=STORE_AGENT_SYSTEM_PROMPT,
            tools=[self._tool_declarations],
        )

        # Agentic loop: keep going until the model produces a text response
        while True:
            response = self._client.models.generate_content(
                model=GEMINI_MODEL,
                contents=self._history,
                config=config,
            )

            candidate = response.candidates[0]
            self._history.append(candidate.content)

            # Collect any function calls in this turn
            fn_calls = [
                p.function_call
                for p in candidate.content.parts
                if p.function_call
            ]

            if not fn_calls:
                # No more tool calls — final text response
                text = response.text or "(no text response)"
                self.logger.log("Store Agent", "Store Manager", text)
                return text

            # Execute each function call and gather responses
            fn_response_parts = []
            for fc in fn_calls:
                self.logger.log(
                    "Store Agent", "SYSTEM",
                    f"Calling tool: {fc.name}({dict(fc.args)})"
                )
                result = self._dispatch(fc.name, dict(fc.args))
                fn_response_parts.append(
                    types.Part(
                        function_response=types.FunctionResponse(
                            name=fc.name,
                            response={"result": result},
                        )
                    )
                )

            self._history.append(types.Content(
                role="user",
                parts=fn_response_parts,
            ))

    # ── Tool dispatcher ───────────────────────────────────────────────

    def _dispatch(self, name: str, args: dict):
        fn = self._tools.get(name)
        if fn:
            return fn(**args)
        return {"error": f"Unknown tool: {name}"}

    # ── Tool implementations ──────────────────────────────────────────

    def _record_sale(self, product_name: str, quantity_sold: int) -> dict:
        ok, msg = self.inventory.sell(product_name, quantity_sold)
        new_stock     = self.inventory.get_stock(product_name)
        needs_reorder = self.inventory.needs_reorder(product_name)

        self.logger.log(
            "Store Agent", "SYSTEM",
            f"Sale recorded — {product_name}: -{quantity_sold} unit(s).  "
            f"New stock: {new_stock}  {'⚠ REORDER NEEDED' if needs_reorder else '✓ OK'}"
        )
        return {
            "product":       product_name,
            "quantity_sold": quantity_sold,
            "new_stock":     new_stock,
            "needs_reorder": needs_reorder,
            "reorder_qty":   REORDER_QUANTITY,
        }

    def _check_inventory(self, product_name: str) -> dict:
        stock = self.inventory.get_stock(product_name)
        needs = self.inventory.needs_reorder(product_name)
        self.logger.log(
            "Store Agent", "SYSTEM",
            f"Inventory — {product_name}: {stock} unit(s)  "
            f"{'⚠ below threshold (5)' if needs else '✓ OK'}"
        )
        return {"product": product_name, "stock": stock, "needs_reorder": needs}

    def _get_all_inventory(self) -> dict:
        stock = self.inventory.get_all_stock()
        lines = [f"  {p}: {q}" for p, q in stock.items()]
        self.logger.log("Store Agent", "SYSTEM", "Full inventory:\n" + "\n".join(lines))
        return stock

    def _request_quotes(self, product_name: str, quantity: int) -> list:
        self.logger.section(f"RFQ: {quantity}× {product_name}")
        quotes = []
        for sid, url in self._seller_urls.items():
            card = self._seller_cards[sid]
            self.logger.log("Store Agent", sid,
                            f"[A2A → {url}/rpc]  RFQ: {quantity}× {product_name}")
            response = send_message_sync(
                url, card,
                text=f"RFQ: Please quote {quantity} units of {product_name}.",
                data={"action": "rfq", "product": product_name, "quantity": quantity},
            )
            if response.get("can_supply"):
                self.logger.log(sid, "Store Agent",
                    f"[A2A ←]  ✓ ${response['unit_price']:,.2f}/unit  "
                    f"| product {response['product_rating']}★  "
                    f"| seller {response['seller_overall_rating']}★\n"
                    f"         \"{response.get('message', '')}\"")
                quotes.append(response)
            else:
                self.logger.log(sid, "Store Agent",
                    f"[A2A ←]  ✗ Cannot supply — {response.get('message', '(no message)')}")
        if not quotes:
            self.logger.log("Store Agent", "SYSTEM",
                            f"No seller can supply {quantity}× {product_name}.")
        return quotes

    def _evaluate_quotes(self, quotes: list) -> dict:
        """Score and rank quotes by price, product rating, and seller rating."""
        if not quotes:
            return {"ranked": [], "recommendation": "No quotes available to evaluate."}

        w_price  = SCORING_WEIGHTS["price"]
        w_prod   = SCORING_WEIGHTS["product_rating"]
        w_seller = SCORING_WEIGHTS["seller_rating"]

        # Normalise prices: cheapest gets price_score=1.0, priciest gets 0.0
        prices = [q["unit_price"] for q in quotes]
        min_p, max_p = min(prices), max(prices)
        price_range = max_p - min_p if max_p != min_p else 1.0

        scored = []
        for q in quotes:
            price_score  = 1.0 - (q["unit_price"] - min_p) / price_range   # [0,1] higher=cheaper
            prod_score   = q["product_rating"] / 5.0                        # [0,1]
            seller_score = q["seller_overall_rating"] / 5.0                 # [0,1]

            composite = (
                w_price  * price_score  +
                w_prod   * prod_score   +
                w_seller * seller_score
            )

            # Apply quality penalty for poor product ratings
            if q["product_rating"] < QUALITY_PENALTY_THRESHOLD:
                composite *= QUALITY_PENALTY_MULTIPLIER
                penalty_note = (f"⚠ Quality penalty applied "
                                f"(product rating {q['product_rating']}★ "
                                f"< threshold {QUALITY_PENALTY_THRESHOLD}★)")
            else:
                penalty_note = None

            scored.append({
                **q,
                "score_breakdown": {
                    "price_score":   round(price_score,  3),
                    "product_score": round(prod_score,   3),
                    "seller_score":  round(seller_score, 3),
                    "weights_used":  SCORING_WEIGHTS,
                },
                "composite_score": round(composite, 4),
                "penalty_note":    penalty_note,
            })

        ranked = sorted(scored, key=lambda x: x["composite_score"], reverse=True)

        # Build human-readable summary for the log
        lines = [
            f"{'Rank':<5} {'Seller':<10} {'Unit Price':>12} {'Prod★':>6} "
            f"{'Seller★':>8} {'Score':>7}  Notes",
            "─" * 72,
        ]
        for i, r in enumerate(ranked, 1):
            note = "⚠ penalty" if r["penalty_note"] else ""
            lines.append(
                f"  #{i}   {r['seller']:<10} ${r['unit_price']:>10,.2f} "
                f"{r['product_rating']:>5}★ {r['seller_overall_rating']:>7}★ "
                f"{r['composite_score']:>7.4f}  {note}"
            )

        recommendation = (
            f"Recommended: {ranked[0]['seller']} "
            f"(score {ranked[0]['composite_score']:.4f})  —  "
            f"${ranked[0]['unit_price']:,.2f}/unit, "
            f"product {ranked[0]['product_rating']}★, "
            f"seller {ranked[0]['seller_overall_rating']}★"
        )
        if len(ranked) > 1:
            gap = ranked[0]["composite_score"] - ranked[1]["composite_score"]
            if gap < 0.05:
                recommendation += (
                    f"  |  Runner-up: {ranked[1]['seller']} "
                    f"(Δ {gap:.4f} — consider negotiating both)"
                )

        lines.append("")
        lines.append(recommendation)
        self.logger.section("Quote Evaluation — Composite Scoring")
        self.logger.log("Store Agent", "SYSTEM", "\n".join(lines))

        return {
            "ranked_quotes":    ranked,
            "weights_used":     SCORING_WEIGHTS,
            "recommendation":   recommendation,
            "penalty_threshold": QUALITY_PENALTY_THRESHOLD,
        }

    def _negotiate_with_seller(
        self,
        seller_name: str,
        product_name: str,
        quantity: int,
        initial_offer_price: float,
        max_acceptable_price: float,
    ) -> dict:
        if seller_name not in self._seller_urls:
            return {"success": False, "reason": f"Unknown seller: {seller_name}"}

        url  = self._seller_urls[seller_name]
        card = self._seller_cards[seller_name]

        self.logger.section(
            f"Negotiation  Store Agent ↔ {seller_name}  —  {quantity}× {product_name}"
        )
        self.logger.log(
            "Store Agent", "SYSTEM",
            f"Opening at ${initial_offer_price:,.2f}/unit  |  ceiling ${max_acceptable_price:,.2f}/unit"
        )

        current_offer = initial_offer_price

        for round_num in range(1, 7):
            self.logger.log("Store Agent", seller_name,
                            f"[A2A → {url}/rpc]  "
                            f"Offer Round {round_num}: ${current_offer:,.2f}/unit "
                            f"for {quantity}× {product_name}")
            resp = send_message_sync(
                url, card,
                text=f"Offer Round {round_num}: ${current_offer:,.2f}/unit for {quantity}× {product_name}",
                data={
                    "action":   "offer",
                    "product":  product_name,
                    "quantity": quantity,
                    "price":    current_offer,
                    "round":    round_num,
                },
            )
            self.logger.log(seller_name, "Store Agent",
                            f"[A2A ←]  [{resp.get('decision','?').upper()}]  "
                            f"{resp.get('message', '—')}")

            decision = resp.get("decision", "reject")
            counter  = resp.get("counter_price")

            if decision == "accept":
                self.logger.log(
                    "Store Agent", "SYSTEM",
                    f"✓ Deal with {seller_name}: ${current_offer:,.2f}/unit × {quantity} "
                    f"= ${current_offer * quantity:,.2f}  ({round_num} round(s))"
                )
                return {
                    "success":      True,
                    "seller":       seller_name,
                    "product":      product_name,
                    "quantity":     quantity,
                    "agreed_price": current_offer,
                    "total_cost":   round(current_offer * quantity, 2),
                    "rounds":       round_num,
                }

            if decision == "reject":
                self.logger.log(
                    "Store Agent", "SYSTEM",
                    f"✗ {seller_name} rejected ${current_offer:,.2f}."
                )
                return {"success": False, "seller": seller_name,
                        "reason": "Offer rejected by seller"}

            # Counter — check against our ceiling, then move 35–50% toward seller
            if counter and counter > max_acceptable_price:
                self.logger.log(
                    "Store Agent", seller_name,
                    f"Counter ${counter:,.2f} exceeds our ceiling ${max_acceptable_price:,.2f}. "
                    f"Walking away."
                )
                return {"success": False, "seller": seller_name,
                        "reason": f"Counter ${counter:,.2f} exceeds max ${max_acceptable_price:,.2f}"}

            if counter:
                move          = (counter - current_offer) * random.uniform(0.35, 0.50)
                current_offer = round(min(current_offer + move, max_acceptable_price), 2)
                self.logger.log(
                    "Store Agent", seller_name,
                    f"[Round {round_num + 1}] Revised offer: ${current_offer:,.2f}/unit"
                )

        return {"success": False, "seller": seller_name,
                "reason": "Max 6 negotiation rounds reached without agreement"}

    def _place_order(
        self,
        seller_name: str,
        product_name: str,
        quantity: int,
        agreed_price: float,
    ) -> dict:
        if seller_name not in self._seller_urls:
            return {"success": False, "reason": f"Unknown seller: {seller_name}"}

        url  = self._seller_urls[seller_name]
        card = self._seller_cards[seller_name]
        self.logger.log("Store Agent", seller_name,
                        f"[A2A → {url}/rpc]  ORDER CONFIRM: "
                        f"{quantity}× {product_name} @ ${agreed_price:,.2f}/unit")
        ack = send_message_sync(
            url, card,
            text=f"Order confirmed: {quantity}× {product_name} @ ${agreed_price:,.2f}/unit",
            data={"action": "confirm", "product": product_name,
                  "quantity": quantity, "price": agreed_price},
        )
        self.logger.log(seller_name, "Store Agent",
                        f"[A2A ←]  {ack.get('message', 'Order acknowledged.')}")
        self.inventory.restock(product_name, quantity)
        new_stock  = self.inventory.get_stock(product_name)
        total_cost = round(agreed_price * quantity, 2)
        order_id   = f"ORD-{random.randint(10000, 99999)}"

        display_name = self._seller_cards[seller_name].name
        self.logger.section(f"ORDER PLACED ✓  {order_id}")
        self.logger.log(
            "Store Agent", "Store Manager",
            f"Order {order_id} — {display_name} ({seller_name})\n"
            f"  Product   : {product_name}\n"
            f"  Quantity  : {quantity} units\n"
            f"  Unit price: ${agreed_price:,.2f}\n"
            f"  Total cost: ${total_cost:,.2f}\n"
            f"  New stock : {new_stock} units"
        )
        return {
            "success":         True,
            "order_id":        order_id,
            "seller":          seller_name,
            "product":         product_name,
            "quantity":        quantity,
            "unit_price":      agreed_price,
            "total_cost":      total_cost,
            "new_stock_level": new_stock,
        }

    def _flag_shortage(self, product_name: str, reason: str) -> dict:
        current_stock = self.inventory.get_stock(product_name)
        self.logger.shortage_alert(product_name, reason)
        self.logger.log(
            "Store Agent", "Store Manager",
            f"SHORTAGE — {product_name}\n"
            f"  Current stock: {current_stock} units\n"
            f"  Reason       : {reason}\n"
            f"  Action needed: Manual procurement required."
        )
        return {"shortage": True, "product": product_name,
                "current_stock": current_stock, "reason": reason}
