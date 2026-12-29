# Invoice Extraction Agent

A FastAPI service that turns text-based invoice and receipt PDFs into structured records. Gemini reads the document, deterministic code decides whether the result can be trusted, and uncertain results pause for a human. n8n handles intake and status notifications.

**Live demo:** [ADD_YOUR_RENDER_URL](https://invoiceagent-dc8d.onrender.com) (click **Enter demo**; the free server can take about a minute to wake)

![Sign-in screen](docs/screenshots/sign-in.png)

## Features

- **PDF upload API** that returns immediately (`202`) and processes in the background.
- **Text and table extraction** with `pdfplumber`.
- **Schema-constrained LLM extraction** with Gemini, validated by Pydantic, with one retry that includes the validation error.
- **Rule-based confidence score** computed in code, not self-reported by the model.
- **Human-in-the-loop review** using a LangGraph `interrupt()` checkpointed in PostgreSQL, so a paused review survives a restart.
- **Deduplication** by SHA-256 of the file, cached in Redis and enforced by a unique constraint in PostgreSQL.
- **Audit data**: node runs with latency and errors, and field-level review corrections.
- **Spend summary** of approved invoices by vendor and month.
- **Web interface** for upload, review, invoice records and spending.
- **Demo sign-in** with a signed session cookie, optional.
- **n8n workflows** for webhook intake and status callbacks.

### Not supported

- Scanned or image-only PDFs (no OCR or vision input). They end as `extraction_failed`.
- Image files such as JPG or PNG.
- User accounts, sign-up, roles or multi-user separation.
- Editing approved invoices.

## Web interface

Open `http://localhost:8000`. The screens are static HTML from a Stitch design, bound to the API by `app/static/app.js`. There is no build step. Tailwind and fonts load from public CDNs, so the interface needs internet access, and a real deployment should compile the CSS.

The screenshots use demo data with a stubbed extraction model.

### Upload

Drop one or more PDFs. The sheet fills in and is stamped with the result.

![Upload screen](docs/screenshots/upload.png)

### Review

Correct flagged fields and line items, then approve. `Ctrl+Enter` also approves.

![Review screen](docs/screenshots/review.png)

### Invoices

Filter by status or exact vendor name and open any record.

![Invoices screen](docs/screenshots/invoices.png)

### Approved record

A read-only record with correction history, processing log and file details.

![Approved record screen](docs/screenshots/record.png)

### Failed record

Shows why extraction failed.

![Failed record screen](docs/screenshots/record-failed.png)

### Processing record

Refreshes itself until processing finishes.

![Processing record screen](docs/screenshots/record-processing.png)

### Spending

Approved totals by month and vendor. Click a vendor to see its invoices.

![Spending screen](docs/screenshots/spending.png)

## Sign-in

Set `DEMO_PASSWORD` to require a session. Leave it empty and the app is open, which is the local default.

| Way in | How |
|---|---|
| **Enter demo** | One click, no credentials |
| **Sign in** | Username `demo` and the value of `DEMO_PASSWORD` |

Both set an HMAC-signed, `HttpOnly`, `SameSite=Lax` cookie that lasts 12 hours. Changing the password ends all sessions. There is no sign-up: the app has no user accounts.

**Enter demo lets anyone with the link in.** The sign-in page is an entry screen for a public demo, not protection for real data. There is no rate limiting.

## Deployment (free tiers)

| Part | Service |
|---|---|
| App | Render web service, Docker |
| PostgreSQL | Neon |
| Redis | Render Key Value |

1. Create a Neon project and copy its connection string.
2. Create a Render Key Value instance and copy its internal URL.
3. Create a Render web service from this repository, with runtime **Docker**, the same region and health check path `/health`.
4. Set these variables:

| Variable | Value |
|---|---|
| `DATABASE_URL` | the Neon connection string, unchanged |
| `REDIS_URL` | the internal Key Value URL |
| `GEMINI_API_KEY` | a free-tier key |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` |
| `VERIFY_INFRA_ON_STARTUP` | `true` |
| `DEMO_PASSWORD` | a password |

The container runs the migrations on start and listens on `$PORT`. Free web services sleep when idle. n8n is not part of this deployment.

## Architecture

```mermaid
flowchart LR
    C[Client] -->|PDF| N[n8n]
    C -->|PDF| A[FastAPI]
    N -->|POST /invoices| A
    A --> G[LangGraph]
    G --> L[Gemini API]
    G --> M[(PostgreSQL)]
    A --> R[(Redis)]
    A -->|status callback| N
```

| Component | Responsibility |
|---|---|
| FastAPI | Validation, deduplication, task launch, review and reporting endpoints |
| LangGraph | Extraction pipeline, routing, pause and resume |
| Gemini | Interpreting document text into the schema |
| PostgreSQL | Invoices, line items, corrections, run records, graph checkpoints |
| Redis 7 | File hash to invoice ID cache (7-day TTL) |
| n8n | Intake webhook and notification routing |

## How it works

<p align="center">
  <img src="invoice_agent_langgraph_workflow.png" alt="Invoice extraction graph" width="600">
</p>

1. `POST /invoices` checks the PDF header, hashes the file and creates a `pending` record with a LangGraph thread ID.
2. `extract_text` reads the embedded text and tables.
3. `llm_extract` asks Gemini for JSON matching `InvoiceExtraction`.
4. `score_confidence` starts at 1.0 and subtracts penalties:

   | Condition | Penalty |
   |---|---|
   | No invoice number | 0.15 |
   | No invoice date | 0.15 |
   | No line items | 0.20 |
   | Line totals differ from the invoice total by more than 0.05 | 0.30 |

5. A score of **0.85 or higher** is approved automatically. Note that an invoice missing only its number, or only its date, scores exactly 0.85 and is approved.
6. Lower scores call `interrupt()` and wait in `needs_review`. Submitted corrections resume the same thread and the invoice is approved.

The score checks completeness and arithmetic. It does not verify that values are correct. Tax, shipping or discounts listed outside the line items will cause a mismatch and send the invoice to review.

### Statuses

| Status | Meaning |
|---|---|
| `pending` | Processing |
| `needs_review` | Waiting for corrections |
| `approved` | Stored |
| `extraction_failed` | Unreadable PDF, invalid model output or provider error |

## Tech stack

Python 3.12, FastAPI, LangGraph with `langgraph-checkpoint-postgres`, `google-genai`, `pdfplumber`, SQLAlchemy 2, Alembic, psycopg 3, PostgreSQL, Redis 7, n8n 2.49.9, Docker Compose, pytest.

## Data model

| Table | Contents |
|---|---|
| `invoices` | File hash, filename, thread ID, status, header fields, confidence score |
| `invoice_line_items` | Description, quantity, unit price, line total |
| `extraction_corrections` | Field, original value, corrected value, time |
| `extraction_runs` | Node name, latency, success, error message |

LangGraph creates its own checkpoint tables in the same database. The `tokens_used` column exists but is not populated.

## Project structure

```text
app/
  main.py            app startup and shutdown
  routes.py          HTTP endpoints
  notifications.py   n8n status callback
  auth.py            demo sign-in and session cookie
  static/            web interface (HTML pages, app.js, motion.css)
  pdf_extractor.py   text and table extraction
  llm_client.py      Gemini call and retry
  confidence.py      scoring rules
  cache.py           Redis deduplication
  graph/             LangGraph state, nodes, builder
  db/                SQLAlchemy models and session
alembic/             database migrations
n8n/                 importable workflows
fixtures/            synthetic sample PDFs
tests/               pytest suite
docs/screenshots/    images used in this README
eval/                accuracy script and labels
```

## Run with Docker

Requirements: Docker with Compose, and a Gemini API key. Ports 8000, 6379 and 5678 must be free.

The commands below are for PowerShell. On macOS or Linux use `cp` instead of `Copy-Item` and `curl` instead of `curl.exe`.

**1. Configure**

```powershell
git clone https://github.com/ragbendra/InvoiceAgent.git
cd InvoiceAgent
Copy-Item .env.example .env
```

Set `GEMINI_API_KEY` in `.env`. Set `APP_PORT` if port 8000 is taken.

**2. Start** (migrations run automatically)

```powershell
docker compose up --build -d
curl.exe http://localhost:8000/health
```

The health check returns `{"status":"ok"}`. Interactive API docs are at `http://localhost:8000/docs`.

**3. Set up n8n (once)**

```powershell
docker compose exec n8n n8n import:workflow --separate --input=/workflows
docker compose exec n8n n8n publish:workflow --id=invoiceIngest001
docker compose exec n8n n8n publish:workflow --id=invoiceStatus001
docker compose restart n8n
```

Open `http://localhost:5678` to create the owner account.

**4. Process a sample**

```powershell
curl.exe -F "file=@fixtures/sample_invoice_acme.pdf" http://localhost:5678/webhook/invoice
curl.exe http://localhost:8000/invoices/1
```

To skip n8n, post the same file to `http://localhost:8000/invoices`.

**Stop**

```powershell
docker compose down
```

Add `-v` to also delete the database, cache and n8n data.

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | none | Gemini access |
| `GEMINI_MODEL` | `gemini-2.5-flash` | Model name |
| `DATABASE_URL` | `postgresql+psycopg://invoice:invoice@postgres:5432/invoices` | PostgreSQL connection; `postgresql://` URLs also work |
| `REDIS_URL` | `redis://redis:6379/0` | Redis connection |
| `VERIFY_INFRA_ON_STARTUP` | `false` | Must be `true` to process invoices. Compose sets it |
| `N8N_CALLBACK_URL` | none | Status callback. Empty disables it. Compose sets it |
| `N8N_VERSION` | `2.49.9` | n8n image tag |
| `DEMO_PASSWORD` | none | Requires this password (user `demo`) on everything but `/health` |
| `APP_PORT` | `8000` | Host port under Docker Compose |

## API

| Method | Path | Description |
|---|---|---|
| `GET` | `/login` | Sign-in page |
| `POST` | `/auth/demo`, `/auth/login`, `/auth/logout` | Start or end a session |
| `GET` | `/health` | Liveness check (does not check dependencies) |
| `POST` | `/invoices` | Upload a PDF as form field `file` |
| `GET` | `/invoices` | List. Query: `status`, `vendor`, `limit` (1-100), `offset` |
| `GET` | `/invoices/{id}` | One invoice with line items |
| `GET` | `/invoices/{id}/history` | Review corrections and pipeline runs |
| `POST` | `/invoices/{id}/review` | Submit corrections |
| `GET` | `/invoices/summary` | Approved totals by vendor and month. Query: `vendor` |

With `DEMO_PASSWORD` set, API calls without a session return `401`.

Errors: `400` not a PDF or empty correction, `404` unknown invoice, `409` not awaiting review, `422` unknown field or bad request, `503` graph runtime unavailable.

### Reviewing an invoice

```powershell
curl.exe "http://localhost:8000/invoices?status=needs_review"
```

Send only the fields to change. `line_items` replaces the whole list.

```powershell
$body = @{ invoice_number = "INV-1042"; total_amount = 118.50 } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri http://localhost:8000/invoices/2/review -ContentType "application/json" -Body $body
```

```bash
curl -X POST http://localhost:8000/invoices/2/review \
  -H "Content-Type: application/json" \
  -d '{"invoice_number": "INV-1042", "total_amount": 118.50}'
```

Editable fields: `vendor_name`, `invoice_number`, `invoice_date`, `due_date`, `currency`, `total_amount`, `line_items`. Use `YYYY-MM-DD` for dates.

A review is final: the invoice is approved even if the corrected data would still score below the threshold.

## n8n workflows

| Workflow | Path | Action |
|---|---|---|
| Invoice ingest | `POST /webhook/invoice` | Forwards the PDF to the API and returns its response |
| Invoice status | `POST /webhook/invoice-status` | Keeps `needs_review` and `extraction_failed` |

The status workflow ends in a placeholder node. Replace it with a Slack, email or other node to receive alerts.

The callback body contains `invoice_id`, `status`, `filename`, `vendor_name`, `total_amount`, `currency` and `confidence_score`. It is sent after a graph run or review, with three attempts.

## Testing

```bash
pip install -r requirements.txt pytest-cov
python -m pytest --cov=app --cov-report=term
```

**10 tests pass. Line coverage is 46%** (356 of 770 statements), measured on 27 December 2026 with Python 3.12.

| Module | Coverage |
|---|---|
| `auth.py` | 98% |
| `notifications.py` | 55% |
| `main.py` | 48% |
| `graph/build.py` | 37% |
| `pdf_extractor.py` | 33% |
| `cache.py`, `llm_client.py` | 30% |
| `routes.py` | 23% |
| `confidence.py` | 21% |
| `graph/nodes.py` | 18% |

The tests cover the health endpoint, static file serving, sign-in, database URL handling and callback failures. Extraction, routing, review and persistence have no automated tests, and neither does the JavaScript.

### Manual end-to-end check

Run once with real PostgreSQL and Redis, with the Gemini call replaced by a stub. It tests the pipeline, not extraction quality, and did not use Docker.

| Case | Result |
|---|---|
| Consistent totals | `approved` |
| Mismatched totals | `needs_review`, then `approved` after review |
| Image-only PDF | `extraction_failed` |
| Same file uploaded twice | Existing record returned |

## Evaluation

**Smoke test only:** both synthetic sample PDFs were extracted correctly with `gemini-3.5-flash-lite`.

| Metric | Result |
|---|---|
| Documents extracted | 2/2 |
| Field accuracy (exact match, 6 fields per document) | 12/12 |
| Auto-approved | 2/2, none wrong |
| Mean latency per document (text extraction and Gemini call) | 3.89 s |

Two clean synthetic documents do not show how accurate the system is on real invoices.

To reproduce, or to run it on your own labelled PDFs:

```powershell
docker compose run --rm -v "${PWD}/eval:/app/eval" -v "${PWD}/fixtures:/app/fixtures" app python -m eval.evaluate
```

The script calls the real Gemini API and uses the model set in `GEMINI_MODEL`.

For a meaningful figure, add at least 20 varied real-world layouts to `eval/labels.json` and report the sample size and model with the score.

Per-node latency from real runs is stored in the database:

```sql
SELECT node_name, COUNT(*) AS runs, AVG(latency_ms) AS avg_ms, AVG(succeeded::int) AS success_rate
FROM extraction_runs
GROUP BY node_name;
```

For reviewed invoices this measures code execution, not the time spent waiting for the reviewer. Load and throughput have not been tested.

## Sample files

| File | Purpose |
|---|---|
| `fixtures/sample_invoice_acme.pdf` | Text invoice with line items |
| `fixtures/sample_receipt_globex.pdf` | Text receipt with line items |
| `fixtures/image_only_invoice.pdf` | No text layer, demonstrates the failure path |

All are synthetic.

## Known limitations

- **A missing invoice number or date alone does not trigger review.** The score is exactly 0.85, which passes.
- **Oversized values fail the invoice.** An amount or text too long for its column shows the raw database error.
- **Jobs run in-process.** A restart leaves running invoices in `pending`.
- **Failed invoices cannot be retried.** Uploading the same file returns the failed record.
- **Summaries add amounts across currencies.**
- **Dates** are parsed as `YYYY-MM-DD`, `MM/DD/YYYY` or `DD/MM/YYYY`. Ambiguous values are read month first, and other formats are stored empty.
- **Weak access control.** The demo entry is open to anyone, there is no rate limiting and n8n webhooks have no authentication. Compose publishes the app and Redis ports on all interfaces. Upload sample invoices only.
- **Data leaves your machine.** Document text is sent to Google's Gemini API.
- **No meaningful accuracy benchmark.** Only two synthetic documents have been evaluated.
- **Low test coverage.** Routing, review and persistence have no automated tests.

## License

[MIT](LICENSE)
