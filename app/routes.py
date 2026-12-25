"""FastAPI routes for invoice processing and reporting."""

import asyncio
import json
import logging
import uuid
from typing import Any

from pydantic import ValidationError
from fastapi import APIRouter, BackgroundTasks, Body, File, HTTPException, Query, Request, UploadFile, status
from langgraph.types import Command
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from app.api_schemas import InvoiceResponse
from app.cache import (
    compute_file_hash,
    create_redis_client,
    find_invoice_id_by_hash,
)
from app.db.models import ExtractionCorrection, ExtractionRun, Invoice, InvoiceStatus
from app.db.session import SessionLocal
from app.graph.build import GraphRuntime
from app.notifications import notify_status
from app.schemas import InvoiceExtraction


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/invoices", tags=["invoices"])


def _load_invoice(session, invoice_id: int) -> Invoice | None:
    """Load an invoice and its child line items for response serialization."""

    return session.scalar(
        select(Invoice)
        .options(selectinload(Invoice.line_items))
        .where(Invoice.id == invoice_id)
    )


def _serialize_invoice(invoice: Invoice) -> InvoiceResponse:
    """Convert an ORM invoice into the public response schema."""

    return InvoiceResponse.model_validate(invoice)


def _runtime_or_503(request: Request) -> GraphRuntime:
    """Require the graph runtime initialized by the application lifespan."""

    runtime = getattr(request.app.state, "graph_runtime", None)
    if runtime is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="graph runtime is unavailable; start MySQL and Redis first",
        )
    return runtime


def _mark_graph_failed(invoice_id: int, error: Exception) -> None:
    """Protect the API status contract when an unexpected graph error escapes."""

    logger.error("Invoice graph failed for invoice %s: %s", invoice_id, error)
    with SessionLocal() as session:
        invoice = session.get(Invoice, invoice_id)
        if invoice is not None and invoice.status in {
            InvoiceStatus.PENDING,
            InvoiceStatus.NEEDS_REVIEW,
        }:
            invoice.status = InvoiceStatus.EXTRACTION_FAILED
            session.commit()


async def _run_graph(
    runtime: GraphRuntime,
    invoice_id: int,
    thread_id: str,
    pdf_bytes: bytes,
    file_hash: str,
) -> None:
    """Run one graph in an in-process task while preserving its thread ID."""

    try:
        await runtime.graph.ainvoke(
            {
                "pdf_bytes": pdf_bytes,
                "file_hash": file_hash,
                "invoice_id": invoice_id,
                "attempt": 0,
            },
            config={"configurable": {"thread_id": thread_id}},
        )
    except Exception as exc:
        _mark_graph_failed(invoice_id, exc)
    await notify_status(invoice_id)


@router.post("", response_model=InvoiceResponse, status_code=status.HTTP_202_ACCEPTED)
async def upload_invoice(request: Request, file: UploadFile = File(...)) -> InvoiceResponse:
    """Accept a PDF, deduplicate it, and start its graph run."""

    runtime = _runtime_or_503(request)
    if file.content_type not in {None, "application/pdf"}:
        raise HTTPException(status_code=400, detail="only PDF uploads are supported")

    pdf_bytes = await file.read()
    if not pdf_bytes.startswith(b"%PDF-"):
        raise HTTPException(status_code=400, detail="uploaded file is not a valid PDF")

    file_hash = compute_file_hash(pdf_bytes)
    redis_client = getattr(request.app.state, "redis_client", None)
    if redis_client is None:
        redis_client = create_redis_client()

    try:
        with SessionLocal() as session:
            existing_id = find_invoice_id_by_hash(redis_client, session, file_hash)
            existing = _load_invoice(session, existing_id) if existing_id else None
            if existing is not None:
                return _serialize_invoice(existing)

            thread_id = uuid.uuid4().hex
            invoice = Invoice(
                file_hash=file_hash,
                filename=file.filename or "invoice.pdf",
                thread_id=thread_id,
                status=InvoiceStatus.PENDING,
            )
            session.add(invoice)
            try:
                session.commit()
            except IntegrityError:
                session.rollback()
                duplicate_id = session.scalar(
                    select(Invoice.id).where(Invoice.file_hash == file_hash)
                )
                duplicate = _load_invoice(session, duplicate_id) if duplicate_id else None
                if duplicate is None:
                    raise
                return _serialize_invoice(duplicate)

            invoice_id = invoice.id

        task = asyncio.create_task(
            _run_graph(runtime, invoice_id, thread_id, pdf_bytes, file_hash)
        )
        tasks = getattr(request.app.state, "graph_tasks", None)
        if tasks is None:
            tasks = set()
            request.app.state.graph_tasks = tasks
        tasks.add(task)
        task.add_done_callback(tasks.discard)

        with SessionLocal() as session:
            created = _load_invoice(session, invoice_id)
            if created is None:
                raise HTTPException(status_code=500, detail="invoice was not created")
            return _serialize_invoice(created)
    finally:
        if getattr(request.app.state, "redis_client", None) is None:
            redis_client.close()


@router.get("/summary")
async def invoice_summary(
    vendor: str | None = Query(default=None),
) -> dict[str, list[dict[str, Any]]]:
    """Return approved spend grouped by vendor and calendar month."""

    with SessionLocal() as session:
        filters = [Invoice.status == InvoiceStatus.APPROVED]
        if vendor:
            filters.append(Invoice.vendor_name == vendor)

        vendor_rows = session.execute(
            select(
                Invoice.vendor_name,
                func.sum(Invoice.total_amount).label("total_amount"),
                func.count(Invoice.id).label("invoice_count"),
            )
            .where(*filters)
            .group_by(Invoice.vendor_name)
        ).all()

        month_rows = session.execute(
            select(
                func.date_format(Invoice.invoice_date, "%Y-%m").label("month"),
                func.sum(Invoice.total_amount).label("total_amount"),
                func.count(Invoice.id).label("invoice_count"),
            )
            .where(*filters)
            .group_by(func.date_format(Invoice.invoice_date, "%Y-%m"))
            .order_by(func.date_format(Invoice.invoice_date, "%Y-%m"))
        ).all()

    return {
        "by_vendor": [
            {
                "vendor_name": row.vendor_name,
                "total_amount": row.total_amount,
                "invoice_count": row.invoice_count,
            }
            for row in vendor_rows
        ],
        "by_month": [
            {
                "month": row.month,
                "total_amount": row.total_amount,
                "invoice_count": row.invoice_count,
            }
            for row in month_rows
        ],
    }


@router.get("", response_model=list[InvoiceResponse])
async def list_invoices(
    status_filter: InvoiceStatus | None = Query(default=None, alias="status"),
    vendor: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> list[InvoiceResponse]:
    """List invoices with optional lifecycle and vendor filters."""

    with SessionLocal() as session:
        query = (
            select(Invoice)
            .options(selectinload(Invoice.line_items))
            .order_by(Invoice.created_at.desc())
            .offset(offset)
            .limit(limit)
        )
        if status_filter is not None:
            query = query.where(Invoice.status == status_filter)
        if vendor:
            query = query.where(Invoice.vendor_name == vendor)
        invoices = session.scalars(query).all()
        return [_serialize_invoice(invoice) for invoice in invoices]


@router.get("/{invoice_id}", response_model=InvoiceResponse)
async def get_invoice(invoice_id: int) -> InvoiceResponse:
    """Return the current invoice status and extracted fields."""

    with SessionLocal() as session:
        invoice = _load_invoice(session, invoice_id)
        if invoice is None:
            raise HTTPException(status_code=404, detail="invoice not found")
        return _serialize_invoice(invoice)


@router.post("/{invoice_id}/review", response_model=InvoiceResponse)
async def review_invoice(
    request: Request,
    invoice_id: int,
    background_tasks: BackgroundTasks,
    corrected_fields: dict[str, Any] = Body(...),
) -> InvoiceResponse:
    """Resume a review checkpoint with corrected extraction fields."""

    runtime = _runtime_or_503(request)
    if not corrected_fields:
        raise HTTPException(status_code=400, detail="corrected_fields cannot be empty")

    with SessionLocal() as session:
        invoice = session.get(Invoice, invoice_id)
        if invoice is None:
            raise HTTPException(status_code=404, detail="invoice not found")
        if invoice.status != InvoiceStatus.NEEDS_REVIEW:
            raise HTTPException(
                status_code=409,
                detail="invoice is not waiting for human review",
            )
        thread_id = invoice.thread_id

    config = {"configurable": {"thread_id": thread_id}}
    snapshot = await runtime.graph.aget_state(config)
    current_extraction = snapshot.values.get("extraction")
    if current_extraction is None:
        raise HTTPException(status_code=409, detail="review checkpoint is unavailable")
    if not isinstance(current_extraction, InvoiceExtraction):
        current_extraction = InvoiceExtraction.model_validate(current_extraction)

    original_values = current_extraction.model_dump(mode="json")
    unknown_fields = set(corrected_fields) - set(original_values)
    if unknown_fields:
        raise HTTPException(
            status_code=422,
            detail=f"unknown corrected fields: {', '.join(sorted(unknown_fields))}",
        )

    # Validate before resuming: a bad resume value is replayed from the checkpoint.
    try:
        InvoiceExtraction.model_validate({**original_values, **corrected_fields})
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=f"invalid corrections: {exc}") from exc

    await runtime.graph.ainvoke(
        Command(resume=corrected_fields),
        config=config,
    )

    with SessionLocal() as session:
        for field_name, corrected_value in corrected_fields.items():
            original_value = original_values.get(field_name)
            if original_value == corrected_value:
                continue
            session.add(
                ExtractionCorrection(
                    invoice_id=invoice_id,
                    field_name=field_name,
                    original_value=json.dumps(original_value, default=str),
                    corrected_value=json.dumps(corrected_value, default=str),
                )
            )
        session.commit()

        updated = _load_invoice(session, invoice_id)
        if updated is None:
            raise HTTPException(status_code=404, detail="invoice not found")
        background_tasks.add_task(notify_status, invoice_id)
        return _serialize_invoice(updated)


@router.get("/{invoice_id}/history")
async def invoice_history(invoice_id: int) -> dict[str, list[dict[str, Any]]]:
    """Return review corrections and pipeline runs for one invoice."""

    with SessionLocal() as session:
        if session.get(Invoice, invoice_id) is None:
            raise HTTPException(status_code=404, detail="invoice not found")

        def rows(model, *fields: str) -> list[dict[str, Any]]:
            query = select(model).where(model.invoice_id == invoice_id).order_by(model.id)
            return [{name: getattr(row, name) for name in fields} for row in session.scalars(query)]

        return {
            "corrections": rows(
                ExtractionCorrection,
                "field_name", "original_value", "corrected_value", "corrected_at",
            ),
            "runs": rows(
                ExtractionRun, "node_name", "latency_ms", "succeeded", "error_message"
            ),
        }
