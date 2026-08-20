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

## Generated fixtures

The `fixtures/` directory contains synthetic documents for local development:

- `sample_invoice_acme.pdf`: text-layer invoice with line items.
- `sample_receipt_globex.pdf`: text-layer receipt with line items.
- `image_only_invoice.pdf`: textless document for local extraction handling.
