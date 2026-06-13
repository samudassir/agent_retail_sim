"""
A2A client helpers — REST transport.

send_message_sync()   — send one A2A message over HTTP, return artifact dict
fetch_card_sync()     — discover a seller's AgentCard from /.well-known/agent-card.json
"""

import asyncio
import json
import uuid
import httpx

from a2a import types as t
from a2a.client.transports.rest import RestTransport
from a2a.client.client import ClientCallContext
from a2a.utils.constants import VERSION_HEADER, PROTOCOL_VERSION_CURRENT
from google.protobuf import json_format


async def _fetch_card(base_url: str) -> t.AgentCard:
    url = base_url.rstrip("/") + "/.well-known/agent-card.json"
    async with httpx.AsyncClient() as http:
        resp = await http.get(url, timeout=10)
        resp.raise_for_status()
        return json_format.Parse(resp.text, t.AgentCard())


async def _send_and_collect(
    base_url: str,
    card: t.AgentCard,
    text: str,
    data: dict,
) -> dict:
    """
    POST one A2A SendMessageRequest to /message:send and return the
    first raw-part payload (JSON bytes) from the response artifact.
    """
    message = t.Message(
        message_id=str(uuid.uuid4()),
        role=t.Role.ROLE_USER,
        parts=[
            t.Part(text=text),
            t.Part(raw=json.dumps(data).encode()),  # structured payload as raw bytes
        ],
    )
    request = t.SendMessageRequest()
    request.message.CopyFrom(message)

    async with httpx.AsyncClient(timeout=120) as http:
        transport = RestTransport(
            httpx_client=http,
            agent_card=card,
            url=base_url.rstrip("/"),
        )
        # Pass the A2A-Version header so the server validates the correct protocol version
        ctx = ClientCallContext(service_parameters={VERSION_HEADER: PROTOCOL_VERSION_CURRENT})
        response = await transport.send_message(request, context=ctx)

    # response is a SendMessageResponse — holds a task or a message
    result: dict = {}

    def _extract_from_parts(parts):
        for part in parts:
            if part.HasField("raw"):
                try:
                    return json.loads(part.raw.decode())
                except Exception:
                    pass
            elif part.HasField("text"):
                try:
                    return json.loads(part.text)
                except Exception:
                    return {"message": part.text}
        return None

    if response.HasField("task"):
        task: t.Task = response.task
        for artifact in task.artifacts:
            parsed = _extract_from_parts(artifact.parts)
            if parsed is not None:
                return parsed

    elif response.HasField("message"):
        parsed = _extract_from_parts(response.message.parts)
        if parsed is not None:
            return parsed

    return result


def send_message_sync(base_url: str, card: t.AgentCard, text: str, data: dict) -> dict:
    """Synchronous wrapper — safe to call from non-async store-agent tool callbacks."""
    return asyncio.run(_send_and_collect(base_url, card, text, data))


def fetch_card_sync(base_url: str) -> t.AgentCard:
    """Synchronous wrapper for AgentCard discovery."""
    return asyncio.run(_fetch_card(base_url))
