"""Pydantic schemas for structured invoice extraction."""

from pydantic import BaseModel, Field


class LineItem(BaseModel):
    """A single invoice or receipt line item."""

    description: str = Field(description="The purchased item or service description.")
    quantity: float | None = Field(
        default=None,
        description="The quantity purchased, if present.",
    )
    unit_price: float | None = Field(
        default=None,
        description="The price per unit, if present.",
    )
    line_total: float | None = Field(
        default=None,
        description="The total for this line, if present.",
    )


class InvoiceExtraction(BaseModel):
    """The constrained output expected from Gemini."""

    vendor_name: str = Field(description="The vendor or seller name.")
    invoice_number: str | None = Field(
        default=None,
        description="The invoice or receipt number, if present.",
    )
    invoice_date: str | None = Field(
        default=None,
        description="The invoice date as printed on the document.",
    )
    due_date: str | None = Field(
        default=None,
        description="The payment due date, if present.",
    )
    currency: str | None = Field(
        default=None,
        description="The currency code or symbol, if present.",
    )
    total_amount: float = Field(description="The final invoice total.")
    line_items: list[LineItem] = Field(
        default_factory=list,
        description="The invoice line items; use an empty list when none are visible.",
    )
