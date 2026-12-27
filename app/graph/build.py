"""Construction and lifecycle management for the invoice LangGraph."""

from contextlib import AsyncExitStack
from typing import Any


from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool
from langgraph.graph import END, START, StateGraph

from app.config import settings
from app.graph.nodes import (
    await_review_node,
    extract_text_node,
    llm_extract_node,
    persist_node,
    route_after_confidence,
    score_confidence_node,
)
from app.graph.state import InvoiceGraphState


def build_graph(checkpointer: Any):
    """Build a compiled graph from a caller-owned checkpointer."""

    builder = StateGraph(InvoiceGraphState)
    builder.add_node("extract_text", extract_text_node)
    builder.add_node("llm_extract", llm_extract_node)
    builder.add_node("score_confidence", score_confidence_node)
    builder.add_node("await_review", await_review_node)
    builder.add_node("persist", persist_node)

    builder.add_edge(START, "extract_text")
    builder.add_edge("extract_text", "llm_extract")
    builder.add_edge("llm_extract", "score_confidence")
    builder.add_conditional_edges(
        "score_confidence",
        route_after_confidence,
        {
            "persist": "persist",
            "await_review": "await_review",
        },
    )
    builder.add_edge("await_review", "persist")
    builder.add_edge("persist", END)
    return builder.compile(checkpointer=checkpointer)


class GraphRuntime:
    """Own an async PostgreSQL checkpointer for the lifetime of a compiled graph."""

    def __init__(self, graph: Any, resources: AsyncExitStack) -> None:
        self.graph = graph
        self._resources = resources

    @classmethod
    async def create(cls) -> "GraphRuntime":
        """Open the community PostgreSQL checkpointer and initialize its tables."""

        resources = AsyncExitStack()
        await resources.__aenter__()
        try:
            # A serverless database drops idle connections, so test each one before use.
            pool = await resources.enter_async_context(
                AsyncConnectionPool(
                    conninfo=settings.database_url.replace("+psycopg", ""),
                    min_size=1,
                    max_size=5,
                    max_idle=240,
                    check=AsyncConnectionPool.check_connection,
                    kwargs={"autocommit": True, "prepare_threshold": None, "row_factory": dict_row},
                    open=False,
                )
            )
            checkpointer = AsyncPostgresSaver(pool)
            await checkpointer.setup()
            return cls(build_graph(checkpointer), resources)
        except Exception:
            await resources.aclose()
            raise

    async def aclose(self) -> None:
        """Close the checkpointer connection owned by this graph runtime."""

        await self._resources.aclose()
