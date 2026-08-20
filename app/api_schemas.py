"""Pydantic response schemas for the invoice API."""

from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from app.db.models import InvoiceStatus


class LineItemResponse(BaseModel):
    """API representation of a persisted line item."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    description: str
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    line_total: Decimal | None = None


class InvoiceResponse(BaseModel):
    """API representation of an invoice and its extracted values."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    file_hash: str
    filename: str
    thread_id: str
    status: InvoiceStatus
    vendor_name: str | None = None
    invoice_number: str | None = None
    invoice_date: date | None = None
    due_date: date | None = None
    total_amount: Decimal | None = None
    currency: str | None = None
    confidence_score: float | None = None
    created_at: datetime
    line_items: list[LineItemResponse] = Field(default_factory=list)
