# Invoice Extraction Agent

Upload an invoice or receipt PDF, extract structured financial data with Gemini, route
uncertain results to human review, and store approved data with an audit trail.

## What it does

The backend workflow is:

```text
PDF upload
  -> PDF text/table extraction
  -> Gemini structured extraction
  -> Pydantic validation and one correction retry
  -> deterministic confidence scoring
  -> approved persistence OR human review interrupt
  -> MySQL invoice, line-item, correction, and run records
```

This is a stateful backend workflow, not a free-form LLM wrapper. Gemini interprets
semi-structured document text; normal application code owns validation, confidence,
business rules, persistence, deduplication, and human approval.

## Workflow diagram

<p align="center">
  <img src="invoice_agent_langgraph_workflow.png" alt="Invoice extraction workflow" width="700">
</p>

## Stack

- FastAPI
- LangGraph with a MySQL checkpoint saver
- Google Gemini via the official `google-genai` SDK
- `pdfplumber` for embedded PDF text and tables
- MySQL 8 for business data and audit records
- Redis for SHA-256 upload deduplication
- Docker Compose for the app, MySQL, and Redis services

## Quick start

Prerequisites: Docker Desktop with its Linux engine running.

```powershell
Copy-Item .env.example .env
```

Set `GEMINI_API_KEY` in `.env`, then start the services:

```powershell
docker compose up --build
```

Initialize the business tables:

```powershell
docker compose exec app alembic upgrade head
```

Check the service:

```powershell
curl.exe http://localhost:8000/health
```

Expected response:

```json
{"status":"ok"}
```

## API examples

Upload a generated sample invoice:

```powershell
curl.exe -F "file=@fixtures/sample_invoice_acme.pdf" http://localhost:8000/invoices
```

Poll the returned invoice ID:

```powershell
curl.exe http://localhost:8000/invoices/{invoice_id}
```

List invoices needing review:

```powershell
curl.exe "http://localhost:8000/invoices?status=needs_review"
```

Review corrections are sent as JSON fields to:

```text
POST /invoices/{invoice_id}/review
```

Approved spending summaries are available at:

```text
GET /invoices/summary
GET /invoices/summary?vendor=ACME%20Office%20Supplies
```

## Data and reliability decisions

- `file_hash` is unique in MySQL; Redis is only a fast cache.
- Money is stored as fixed-point `DECIMAL`, not floating point.
- Gemini output is constrained by a Pydantic schema and validated again locally.
- Confidence is calculated in Python from explainable checks, not requested from Gemini.
- Low-confidence extraction pauses with LangGraph `interrupt()` and resumes using the
  same checkpoint thread ID.
- Corrections are stored separately from the original extraction.
- Extraction node latency, success, errors, and token usage fields are available for
  observability.

## Generated fixtures

The `fixtures/` directory contains synthetic documents for local development:

- `sample_invoice_acme.pdf`: text-layer invoice with line items.
- `sample_receipt_globex.pdf`: text-layer receipt with line items.
- `image_only_invoice.pdf`: textless document that demonstrates the OCR failure path.

## Known limitations

- Scanned PDFs do not have OCR support yet.
- Confidence penalties and the `0.85` threshold are hand-tuned, not calibrated against
  a labeled production dataset.
- The MySQL LangGraph checkpointer is community-maintained.
- Authentication, authorization, upload quotas, and production deployment configuration
  are not included in this learning/demo version.
- SSE streaming was intentionally skipped; clients can poll the status endpoint.
- The pytest suite was intentionally skipped for this version.
- Runtime verification requires Python dependencies, Docker services, and a Gemini API
  key; static implementation checks were completed in this workspace.

## Building similar AI systems

Keep the model behind a small interface. Constrain its output. Validate outside the
model. Make uncertainty a first-class state. Use deterministic business checks for
high-impact decisions. Persist workflow state before human review. Treat caches as
optional accelerators and databases as the source of truth. Record enough telemetry to
explain failures, latency, cost, and human corrections.

See `invoice-agent-interview-guide.md` for the interview explanation, reusable design
principles, failure modes, and module-by-module implementation notes.

## AI development disclosure

This project was developed collaboratively with an AI coding assistant. The architecture,
trade-offs, implementation decisions, limitations, and verification status are documented
so the code can be reviewed and explained rather than presented as unexplained generated
output.
