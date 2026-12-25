"""Best-effort invoice status callbacks to an automation webhook (n8n)."""

import asyncio
import logging

import httpx

from app.config import settings
from app.db.models import Invoice
from app.db.session import SessionLocal


logger = logging.getLogger(__name__)
MAX_ATTEMPTS = 3


async def notify_status(invoice_id: int) -> None:
    """POST the persisted invoice status; never fail the calling workflow."""

    url = settings.n8n_callback_url
    if not url:
        return

    try:
        with SessionLocal() as session:
            invoice = session.get(Invoice, invoice_id)
            if invoice is None:
                return
            payload = {
                "invoice_id": invoice.id,
                "status": invoice.status.value,
                "filename": invoice.filename,
                "vendor_name": invoice.vendor_name,
                "total_amount": (
                    None if invoice.total_amount is None else str(invoice.total_amount)
                ),
                "currency": invoice.currency,
                "confidence_score": invoice.confidence_score,
            }

        async with httpx.AsyncClient(timeout=5) as client:
            for attempt in range(1, MAX_ATTEMPTS + 1):
                try:
                    (await client.post(url, json=payload)).raise_for_status()
                    return
                except httpx.HTTPError:
                    if attempt == MAX_ATTEMPTS:
                        raise
                    await asyncio.sleep(attempt)
    except Exception as exc:
        logger.warning("Status callback failed for invoice %s: %s", invoice_id, exc)
