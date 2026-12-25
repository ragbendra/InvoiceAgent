"""LangGraph nodes for invoice extraction and human review."""

from datetime import date, datetime
from decimal import Decimal
from time import perf_counter
from typing import Any

from langgraph.types import interrupt

from app.cache import cache_persisted_invoice, compute_file_hash
from app.confidence import CONFIDENCE_THRESHOLD, score_confidence
from app.db.models import (
    ExtractionRun,
    Invoice,
    InvoiceLineItem,
    InvoiceStatus,
)
from app.db.session import SessionLocal
from app.llm_client import LLMExtractionError, extract_invoice
from app.pdf_extractor import PDFExtractionError, extract_pdf
from app.schemas import InvoiceExtraction
from app.graph.state import InvoiceGraphState


def _record_run(
    invoice_id: int | None,
    node_name: str,
    started_at: float,
    succeeded: bool,
    error_message: str | None = None,
) -> None:
    """Write a best-effort observability record for one graph node."""

    if invoice_id is None:
        return

    with SessionLocal() as session:
        session.add(
            ExtractionRun(
                invoice_id=invoice_id,
                node_name=node_name,
                latency_ms=max(0, int((perf_counter() - started_at) * 1000)),
                succeeded=succeeded,
                error_message=error_message,
            )
        )
        session.commit()


def _set_invoice_status(invoice_id: int | None, status: InvoiceStatus) -> None:
    """Update a pre-created invoice's lifecycle status."""

    if invoice_id is None:
        return

    with SessionLocal() as session:
        invoice = session.get(Invoice, invoice_id)
        if invoice is None:
            raise ValueError(f"invoice {invoice_id} does not exist")
        invoice.status = status
        session.commit()


def _mark_failed(state: InvoiceGraphState) -> None:
    """Move a failed pre-created invoice into its terminal failure state."""

    _set_invoice_status(state.get("invoice_id"), InvoiceStatus.EXTRACTION_FAILED)


def _parse_date(value: str | None) -> date | None:
    """Parse common printed date formats without making persistence fail."""

    if not value:
        return None

    for format_string in ("%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(value.strip(), format_string).date()
        except ValueError:
            continue
    return None


def _to_decimal(value: float | None) -> Decimal | None:
    """Convert model floats to exact database decimals at the persistence boundary."""

    return Decimal(str(value)) if value is not None else None


def _write_extraction(session, invoice, extraction, confidence) -> None:
    """Copy extracted values and line items onto an invoice row."""

    invoice.vendor_name = extraction.vendor_name
    invoice.invoice_number = extraction.invoice_number
    invoice.invoice_date = _parse_date(extraction.invoice_date)
    invoice.due_date = _parse_date(extraction.due_date)
    invoice.total_amount = _to_decimal(extraction.total_amount)
    invoice.currency = extraction.currency
    invoice.confidence_score = confidence

    session.query(InvoiceLineItem).filter(
        InvoiceLineItem.invoice_id == invoice.id
    ).delete(synchronize_session=False)

    session.add_all(
        [
            InvoiceLineItem(
                invoice_id=invoice.id,
                description=item.description,
                quantity=_to_decimal(item.quantity),
                unit_price=_to_decimal(item.unit_price),
                line_total=_to_decimal(item.line_total),
            )
            for item in extraction.line_items
        ]
    )


def extract_text_node(state: InvoiceGraphState) -> dict[str, Any]:
    """Extract embedded text and tables from the uploaded PDF."""

    started_at = perf_counter()
    try:
        extracted = extract_pdf(state["pdf_bytes"])
        _record_run(state.get("invoice_id"), "extract_text", started_at, True)
        return {
            "raw_text": extracted.raw_text,
            "tables": extracted.tables,
        }
    except PDFExtractionError as exc:
        _mark_failed(state)
        _record_run(
            state.get("invoice_id"),
            "extract_text",
            started_at,
            False,
            str(exc),
        )
        raise


async def llm_extract_node(state: InvoiceGraphState) -> dict[str, Any]:
    """Extract structured invoice data using Gemini."""

    started_at = perf_counter()
    attempt = state.get("attempt", 0) + 1
    try:
        extraction = await extract_invoice(
            state["raw_text"],
            state.get("tables", []),
        )
        _record_run(state.get("invoice_id"), "llm_extract", started_at, True)
        return {"extraction": extraction, "attempt": attempt}
    except LLMExtractionError as exc:
        _mark_failed(state)
        _record_run(
            state.get("invoice_id"),
            "llm_extract",
            started_at,
            False,
            str(exc),
        )
        raise


def score_confidence_node(state: InvoiceGraphState) -> dict[str, Any]:
    """Apply the deterministic confidence policy to the model output."""

    started_at = perf_counter()
    extraction = state.get("extraction")
    if extraction is None:
        error = "cannot score confidence without an invoice extraction"
        _mark_failed(state)
        _record_run(state.get("invoice_id"), "score_confidence", started_at, False, error)
        raise ValueError(error)

    confidence = score_confidence(extraction)
    _record_run(state.get("invoice_id"), "score_confidence", started_at, True)
    return {"confidence": confidence}


def route_after_confidence(state: InvoiceGraphState) -> str:
    """Choose automatic persistence or human review."""

    confidence = state.get("confidence")
    if confidence is None:
        raise ValueError("confidence must be calculated before routing")
    return "persist" if confidence >= CONFIDENCE_THRESHOLD else "await_review"


def await_review_node(state: InvoiceGraphState) -> dict[str, Any]:
    """Pause for human corrections and merge the resumed values into the extraction."""

    started_at = perf_counter()
    extraction = state.get("extraction")
    if extraction is None:
        raise ValueError("cannot request review without an invoice extraction")

    invoice_id = state.get("invoice_id")
    _set_invoice_status(invoice_id, InvoiceStatus.NEEDS_REVIEW)
    # Save the draft so the reviewer can see what was extracted.
    if invoice_id is not None:
        with SessionLocal() as session:
            invoice = session.get(Invoice, invoice_id)
            _write_extraction(session, invoice, extraction, state.get("confidence"))
            session.commit()

    # This side effect is intentionally idempotent because LangGraph restarts this
    # node from the beginning when a Command(resume=...) is received.
    review_payload = interrupt(
        {
            "invoice_id": invoice_id,
            "status": InvoiceStatus.NEEDS_REVIEW.value,
            "confidence": state.get("confidence"),
            "extraction": extraction.model_dump(mode="json"),
            "instruction": "Return corrected extraction fields as a JSON object.",
        }
    )

    if not isinstance(review_payload, dict):
        raise ValueError("review response must be a JSON object of corrected fields")

    merged = extraction.model_dump()
    unknown_fields = set(review_payload) - set(merged)
    if unknown_fields:
        raise ValueError(
            "review response contains unknown fields: "
            + ", ".join(sorted(unknown_fields))
        )

    merged.update(review_payload)
    corrected_extraction = InvoiceExtraction.model_validate(merged)
    corrected_confidence = score_confidence(corrected_extraction)
    _record_run(invoice_id, "await_review", started_at, True)
    return {
        "extraction": corrected_extraction,
        "confidence": corrected_confidence,
    }


def persist_node(state: InvoiceGraphState) -> dict[str, Any]:
    """Persist the approved extraction and its line items transactionally."""

    started_at = perf_counter()
    invoice_id = state.get("invoice_id")
    extraction = state.get("extraction")
    if invoice_id is None or extraction is None:
        raise ValueError("invoice_id and extraction are required before persistence")

    try:
        with SessionLocal() as session:
            invoice = session.get(Invoice, invoice_id)
            if invoice is None:
                raise ValueError(f"invoice {invoice_id} does not exist")

            invoice.status = InvoiceStatus.APPROVED
            _write_extraction(session, invoice, extraction, state.get("confidence"))
            session.add(
                ExtractionRun(
                    invoice_id=invoice_id,
                    node_name="persist",
                    latency_ms=max(0, int((perf_counter() - started_at) * 1000)),
                    succeeded=True,
                )
            )
            session.commit()

        file_hash = state.get("file_hash")
        if not file_hash and state.get("pdf_bytes"):
            file_hash = compute_file_hash(state["pdf_bytes"])
        if file_hash:
            cache_persisted_invoice(file_hash, invoice_id)
    except Exception as exc:
        _record_run(invoice_id, "persist", started_at, False, str(exc))
        raise

    return {"status": InvoiceStatus.APPROVED.value}
