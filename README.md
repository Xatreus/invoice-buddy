# Invoice Buddy

Import searchable PDF invoices, inspect spending by currency and vendor, and ask questions with the ledger and PDF pages alongside the answer. The FastAPI service serves the dashboard at `/` and the API reference at `/docs`.

## Start with Docker Compose

1. Copy `.env.example` to `.env`. For example, run `cp .env.example .env`.
2. Set `INVOICE_BUDDY_API_KEY` and `POSTGRES_PASSWORD` to **different random hex strings**. Generate each with `python -c "import secrets; print(secrets.token_hex(32))"`. Keep this file private.
3. Configure at least one model for chat and general invoice layouts. For the default route, set `OPENROUTER_API_KEY`. To keep documents local, set `LLM_PROVIDERS=ollama`, start Ollama, load the configured model and set `OLLAMA_BASE_URL=http://host.docker.internal:11434/v1` on Docker Desktop. The model server must be reachable from the container.
4. Run `docker compose up --build`. The first build downloads a checksum-verified MiniLM model. Open [the workspace](http://127.0.0.1:8000/) and enter the **workspace key**. Provider keys stay on the server.

Compose binds the app to loopback and stores PostgreSQL data in `postgres_data`. The database has no published port. Keep backup copies of the source PDFs. For a first trial, use the synthetic template in `data/real_invoice.pdf` or generate it with `python scripts/create_test_invoice.py`. A model is optional for that exact labeled format.

### Moving from the earlier version

This version requires a fresh PostgreSQL database with pgvector. Stop writers, back up your original database and documents, then import the original PDFs into the new workspace. Compare counts, duplicate reports and totals **per currency** before retiring the old store. Existing volumes are left alone. There is no automatic conversion of legacy database files, old vectors, user edits or anomaly history. Re-import rebuilds embeddings and generates new internal IDs. See [migration and operating notes](docs/portfolio-readiness-remediation.md).

## Use the workspace

- **Import PDFs** accepts 1–1,000 files in one selection. Three workers send individual requests. Pause new work, inspect failures and duplicates, and retry failed files. Keep the tab open until the queue finishes. Re-selecting the same files skips previously committed documents.
- **Overview** shows the full selected currency and year. Switch between monthly counts and spend, open the largest invoice, or select a vendor to inspect its invoices. When several currencies exist, select each separately. The chart shows the last 12 recorded months in the selection.
- **Invoices** supports paging, sorting, vendor and number search, amounts, line items and page excerpts. Dates are issue dates unless marked due. A passed due date alone does not establish payment status.
- **Ask Buddy** uses the selected currency and year. Try “What was our yearly cost?”, “What was the largest invoice?”, “Estimate the month after the last invoice”, “How much did we spend on hosting line items?” or “What payment terms appear on INV-001?” Expand the ledger figures and retrieved pages to check the response. Each question stands alone.
- **Review** runs checks across the workspace. It flags amounts over 100,000 in their currency and values over twice the preceding vendor average in the same currency.

For larger folders, run `python scripts/import_folder.py /path/to/invoices` from the installed project with the local API running. The importer reads one PDF at a time and reports each file. It stops on authentication or provider outages. Rerun the same command to resume.

### Input and calculation rules

Use one searchable, unlocked invoice per PDF, up to 10 MiB and 100 pages. Image-only PDFs need OCR first. Text is bounded at 250,000 characters per file and 60,000 for model extraction. The labeled parser runs first. Other layouts use a model to produce JSON. Validation covers invoice number, vendor, currency code, dates, line amounts, subtotal, tax and total. Model-extracted numbers and totals must have source evidence. Use nonnegative amounts and two decimal places for money. Credits, discounts outside the line items, and amounts with unsupported precision may require manual review.

Totals use PostgreSQL decimal amounts including tax. Yearly totals group by invoice date. Item spending sums matching descriptions before tax. The next-month estimate is the arithmetic mean of the last two or three **consecutive recorded months** ending at the latest selected month, rounded to cents. With less history, no estimate is shown. Gaps are unknown. A partial month can bias this baseline. This is an estimate of invoiced amounts, not a prediction of bank cash flow.

## Provider routing

Set a comma-separated allowlist in `LLM_PROVIDERS`. `CHAT_PROVIDERS` and `EXTRACTION_PROVIDERS` override it independently. The older single `LLM_PROVIDER` setting remains a fallback when no list is set. For example, this keeps extraction on local models and permits a hosted chat fallback.

```dotenv
EXTRACTION_PROVIDERS=ollama,lmstudio
CHAT_PROVIDERS=ollama,groq,openrouter
```

| Route | Configuration | Access |
|---|---|---|
| `openrouter` | `OPENROUTER_API_KEY`, `OPENROUTER_MODEL` | [Free model router](https://openrouter.ai/openrouter/free) |
| `groq` | `GROQ_API_KEY`, `GROQ_MODEL` | [Free plan limits](https://console.groq.com/docs/rate-limits) |
| `cloudflare` | `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_KEY` with Workers AI access, `CLOUDFLARE_MODEL` | [Daily allocation and pricing](https://developers.cloudflare.com/workers-ai/platform/pricing/) |
| `ollama` | `OLLAMA_BASE_URL`, `OLLAMA_MODEL` | [Local inference](https://docs.ollama.com/api/openai-compatibility) with a downloaded model |
| `lmstudio` | `LMSTUDIO_BASE_URL`, `LMSTUDIO_MODEL`, optional `LMSTUDIO_API_KEY` | [Local server](https://lmstudio.ai/docs/developer/openai-compat) with a loaded model. Replace `local-model` with its identifier |
| `gemini` | `GEMINI_API_KEY`, `GEMINI_MODEL` | [Google AI Studio pricing](https://aistudio.google.com/docs/pricing) |

Hosted quotas, eligible models, terms and data retention can change. Confirm availability for your account. Paid accounts may incur charges. Local inference needs your own hardware and appropriate model licenses. No free plan guarantees 500 requests in one window. The server skips missing hosted credentials, uses a 45-second client timeout and moves to the next configured provider on API failures or unusable outputs. Unsupported tool or JSON-mode requests can retry without the unsupported option. Exhausted provider routes return an error without exposing provider responses.

**Privacy** — Extraction can send the entire extracted text to each provider in the extraction route. Chat can send the question, recent chat history, financial summaries, matching tools' results and page excerpts to each provider in the chat route. Only configure providers approved for that data. A free router may choose downstream providers. The API key grants access to a single shared workspace. There is no per-user or tenant isolation. Review access controls and provider retention before using confidential records. Never commit keys, real invoices or database files.

## How retrieval works

1. PyMuPDF extracts text while retaining page boundaries. SHA-256 identifies repeated PDF bytes. Vendor plus invoice number is unique ignoring case. A failed index rolls back the invoice and its line items.
2. Page chunks use up to 240 WordPiece tokens and 40 tokens of overlap. A pinned [MiniLM model](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) runs locally with ONNX Runtime, masked mean pooling and normalization. Each chunk stores a 384-dimensional vector and a PostgreSQL text-search column.
3. Retrieval combines pgvector cosine neighbors, full-text results and exact invoice identifiers using reciprocal rank fusion. HNSW and GIN indexes support search. Filtered searches use exact cosine sorting to avoid dropping scoped matches. Results include invoice IDs, page numbers and excerpts.
4. SQL calculates totals across the selection independently of the retrieved pages. The model receives precomputed evidence and can request additional read-only tools. The server limits tool steps and result counts. The UI displays the actual evidence alongside model text. Check it before using an answer for accounting decisions.

## HTTP API

Except for health and public frontend assets and docs, send `X-API-Key`. For uploads use multipart form data with `Content-Length`.

| Method | Path | Operation |
|---|---|---|
| GET | `/health` | Process liveness |
| GET | `/dashboard` | Grouped totals, vendors, monthly and yearly series, largest and forecast |
| GET | `/invoices` | Page with `items`, `count`, `total_count`, `limit` (1–100) and `offset`. Supports `q` and `sort=id,recent,oldest,highest` |
| GET | `/invoices/{id}` | Fields, items and searchable PDF excerpts |
| POST | `/invoices/upload` | Multipart `file`. A duplicate returns 409 |
| POST | `/ask` | JSON with `question`, returning answer, sources and ledger evidence |
| POST | `/monitor` | Run anomaly checks |
| GET | `/anomalies` | List open alerts |

Use optional `currency`, `year` or `vendor` filters in dashboard and invoice query parameters or the question JSON body.

```bash
curl http://127.0.0.1:8000/ask -H "X-API-Key: $INVOICE_BUDDY_API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"question":"What is our maximum cost and who billed it?","year":2026}'
```

## Native Python and checks

Use Python 3.14 and PostgreSQL 17 with the `vector` extension installed. The app role must be able to create tables. Have a database administrator install `vector` first if the role cannot. Configure `DATABASE_URL` in the local `.env`. The initial schema is created at startup.

```bash
python -m venv .venv
source .venv/bin/activate  # Windows PowerShell uses .venv\Scripts\Activate.ps1
python -m pip install -e . pytest ruff pip-audit
python -m invoice_buddy.embeddings
python -m uvicorn invoice_buddy.api:app
```

The model cache defaults to `.cache/minilm`. Set `EMBEDDING_DIR` to relocate it. For tests, set `TEST_DATABASE_URL` in the shell to a dedicated PostgreSQL database whose name ends in `_test`. Tests create and remove their own random schema. Never use a live database.

```bash
export TEST_DATABASE_URL=postgresql+psycopg://invoice@localhost/invoice_test
ruff check src tests scripts
node --check src/invoice_buddy/static/app.js
pytest -q --durations=5
pip-audit --skip-editable
```

The integration suite sends 500 generated PDFs through the upload handler, checks the full ledger, searches real embeddings, and verifies duplicate handling. Hosted model responses are mocked. No deployment job is configured.

[MIT license](LICENSE).

## Follow-up questions

**Invoice chat** keeps up to four successful exchanges for the same workspace, year, currency and vendor filters. The application supplies the same recent context to each configured AI attempt, including backups. Earlier answers help interpret a question. Current sources remain authoritative. New imports and filter changes reset the dashboard chat. Current ledger and page evidence are retrieved again. Tool calls, failed outputs and intermediate results stay within their provider attempt. The workspace key is shared. Keep conversation IDs private.

The web interface enables follow-ups automatically. Choose **New chat** to forget the current conversation. For `POST /ask`, add `"remember": true` to start and send the returned `conversation_id` with later questions. Omit both fields for an independent request. To forget, POST `{"conversation_id":"<id>"}` to `/ask/forget`. A missing, expired, out-of-scope or concurrently modified chat returns 409. Start fresh without the ID.

History is kept in server memory, capped at 4,000 characters total with up to 600 per question and 900 per answer. It expires after 30 minutes of inactivity and can be evicted earlier under load. Restarting the process clears it. Use one worker or sticky sessions when using follow-ups. Any selected AI provider may receive prior questions and answers. Only enable providers approved for this data.
