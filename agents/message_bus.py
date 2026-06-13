"""
MessageBus — central message router for all agent-to-agent communication.

Every message between agents flows through here, so the log captures the
full inter-agent conversation in one place. No agent calls another agent
directly; they all go through send_rfq / send_offer / send_confirmation.
"""


class MessageBus:
    def __init__(self, logger):
        self.logger  = logger
        self._agents = {}          # agent_id -> agent instance

    # ── Registration ──────────────────────────────────────────────────

    def register(self, agent_id: str, agent):
        self._agents[agent_id] = agent
        self.logger.log("SYSTEM", agent_id, f"Agent registered on message bus.")

    # ── Message types ─────────────────────────────────────────────────

    def send_rfq(
        self,
        from_id:    str,
        to_id:      str,
        product:    str,
        quantity:   int,
    ) -> dict:
        """
        Request For Quote.  Returns the seller's response dict:
          { can_supply, quoted_price, message, ... }
        or None if the agent is unknown.
        """
        self.logger.log(
            from_id, to_id,
            f"[RFQ] Please quote {quantity}× {product}.",
        )

        agent = self._agents.get(to_id)
        if not agent:
            return {"can_supply": False, "message": f"Agent {to_id} not found."}

        response = agent.receive_rfq(product, quantity)

        self.logger.log(
            to_id, from_id,
            f"[QUOTE] {response.get('message', '—')}",
        )
        return response

    def send_offer(
        self,
        from_id:    str,
        to_id:      str,
        product:    str,
        quantity:   int,
        price:      float,
        round_num:  int,
    ) -> dict:
        """
        Send a price offer during negotiation.  Returns:
          { decision: accept|counter|reject, counter_price?, message }
        """
        self.logger.log(
            from_id, to_id,
            f"[OFFER Round {round_num}] ${price:,.2f}/unit for {quantity}× {product}",
        )

        agent = self._agents.get(to_id)
        if not agent:
            return {"decision": "reject", "message": f"Agent {to_id} not found."}

        response = agent.receive_offer(product, quantity, price, round_num)

        icon = {"accept": "✓ ACCEPT", "counter": "↔ COUNTER", "reject": "✗ REJECT"}.get(
            response.get("decision", ""), "?"
        )
        self.logger.log(
            to_id, from_id,
            f"[{icon}] {response.get('message', '—')}",
        )
        return response

    def send_order_confirmation(
        self,
        from_id:  str,
        to_id:    str,
        product:  str,
        quantity: int,
        price:    float,
    ):
        """Notify the seller that the order has been finalised."""
        self.logger.log(
            from_id, to_id,
            f"[ORDER] Confirming purchase of {quantity}× {product} @ ${price:,.2f}/unit. "
            f"Total: ${price * quantity:,.2f}",
        )
        agent = self._agents.get(to_id)
        if agent:
            agent.confirm_order(product, quantity, price)
