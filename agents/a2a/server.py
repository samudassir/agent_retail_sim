"""
A2A server factory.

Builds a FastAPI app wired to the official a2a-sdk server stack:
  GET  /.well-known/agent.json   → AgentCard (discovery)
  POST /rpc                      → JSON-RPC task handler

Each seller calls build_seller_app(executor, card) to get an app,
then runs it with uvicorn in a background thread.
"""

import asyncio
from fastapi import FastAPI
from a2a import types as t
from a2a.server.agent_execution import AgentExecutor
from a2a.server.events.in_memory_queue_manager import InMemoryQueueManager
from a2a.server.tasks.inmemory_task_store import InMemoryTaskStore
from a2a.server.request_handlers.default_request_handler_v2 import DefaultRequestHandlerV2
from a2a.server.routes.rest_routes import create_rest_routes
from a2a.server.routes.agent_card_routes import create_agent_card_routes
from starlette.routing import Route


def build_app(executor: AgentExecutor, card: t.AgentCard) -> FastAPI:
    """
    Wire up a complete A2A FastAPI application using REST transport.

    Routes:
      GET  /.well-known/agent.json   — AgentCard discovery
      POST /messages/send            — A2A REST send-message endpoint

    Args:
        executor : The AgentExecutor that processes incoming tasks.
        card     : The AgentCard describing this agent.
    """
    task_store    = InMemoryTaskStore()
    queue_manager = InMemoryQueueManager()

    handler = DefaultRequestHandlerV2(
        agent_executor=executor,
        task_store=task_store,
        agent_card=card,
        queue_manager=queue_manager,
    )

    app = FastAPI(title=card.name, docs_url=None, redoc_url=None)

    # create_agent_card_routes takes the card directly (not the handler)
    # create_rest_routes takes the handler
    for route in create_agent_card_routes(card) + create_rest_routes(handler):
        app.router.routes.append(route)

    return app
