"""FastAPI application entry point."""

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from redis import Redis
from sqlalchemy import create_engine, text

from app.auth import require_session
from app.auth import router as auth_router
from app.config import settings
from app.graph.build import GraphRuntime
from app.routes import router as invoice_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Optionally verify infrastructure dependencies when the app starts."""

    database_engine = None
    redis_client = None
    graph_runtime = None

    if settings.verify_infra_on_startup:
        database_engine = create_engine(settings.database_url, pool_pre_ping=True)
        redis_client = Redis.from_url(settings.redis_url, decode_responses=True)

        try:
            with database_engine.connect() as connection:
                connection.execute(text("SELECT 1"))
            redis_client.ping()
            graph_runtime = await GraphRuntime.create()
        except Exception:
            redis_client.close()
            database_engine.dispose()
            raise

        app.state.database_engine = database_engine
        app.state.redis_client = redis_client
        app.state.graph_runtime = graph_runtime
        app.state.graph_tasks = set()

    try:
        yield
    finally:
        tasks = getattr(app.state, "graph_tasks", set())
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        if graph_runtime is not None:
            await graph_runtime.aclose()
        if redis_client is not None:
            redis_client.close()
        if database_engine is not None:
            database_engine.dispose()


app = FastAPI(
    title="Invoice Extraction Agent",
    description="Structured invoice extraction with human review support.",
    version="0.1.0",
    lifespan=lifespan,
)


@app.get("/health", tags=["system"])
async def health_check() -> dict[str, str]:
    """Return a lightweight liveness response."""

    return {"status": "ok"}


app.middleware("http")(require_session)
app.include_router(auth_router)

STATIC_DIR = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/login", include_in_schema=False)
async def login_page() -> FileResponse:
    return FileResponse(STATIC_DIR / "login.html")


@app.get("/", include_in_schema=False)
async def frontend() -> FileResponse:
    """Serve the single-page audit desk."""

    return FileResponse(STATIC_DIR / "upload.html")


app.include_router(invoice_router)
