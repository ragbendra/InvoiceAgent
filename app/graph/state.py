"""State carried through the invoice extraction graph."""

from typing import TypedDict

from app.schemas import InvoiceExtraction


class InvoiceGraphState(TypedDict, total=False):
    """Serializable state for one invoice workflow thread."""

    pdf_bytes: bytes
    file_hash: str
    raw_text: str
    tables: list[list[list[str | None]]]
    extraction: InvoiceExtraction | None
    confidence: float | None
    invoice_id: int
    attempt: int
    error_message: str | None
    status: str
