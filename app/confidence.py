"""Deterministic confidence scoring for extracted invoices."""

from app.schemas import InvoiceExtraction


CONFIDENCE_THRESHOLD = 0.85


def score_confidence(extraction: InvoiceExtraction) -> float:
    """Calculate an explainable confidence score without calling an LLM.

    Penalties are intentionally tied to observable extraction gaps:
    missing identifiers, missing dates, missing line items, and totals that do not
    reconcile with the extracted line totals.
    """

    score = 1.0

    if not extraction.invoice_number:
        score -= 0.15
    if not extraction.invoice_date:
        score -= 0.15
    if not extraction.line_items:
        score -= 0.20

    line_sum = sum(item.line_total or 0.0 for item in extraction.line_items)
    if extraction.line_items and abs(line_sum - extraction.total_amount) > 0.05:
        score -= 0.30

    return max(score, 0.0)
