"""FastAPI application entry point."""

from fastapi import FastAPI


app = FastAPI(
    title="Invoice Extraction Agent",
    description="Structured invoice extraction with human review support.",
    version="0.1.0",
)


@app.get("/health", tags=["system"])
async def health_check() -> dict[str, str]:
    """Return a lightweight liveness response."""

    return {"status": "ok"}
