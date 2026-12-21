import tempfile
from contextlib import asynccontextmanager
from decimal import Decimal
from pathlib import Path

import pymupdf as fitz
from fastapi import Depends, FastAPI, Header, HTTPException, Query, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

from invoice_buddy.agent import answer_question
from invoice_buddy.conversations import ConversationId, Conversations, Forget
from invoice_buddy.database import SessionLocal, init_db
from invoice_buddy.db_models import InvoiceChunk, InvoiceDB
from invoice_buddy.mappers import invoice_from_db
from invoice_buddy.monitoring import monitor_invoices
from invoice_buddy.pdf_import_service import DuplicateInvoice
from invoice_buddy.pdf_ingestion import pdf_lock
from invoice_buddy.providers import ProviderError
from invoice_buddy.reports import filters, record, report
from invoice_buddy.security import require_api_key, validate_filename, validate_question


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if request.url.path == "/invoices/upload" and request.method == "POST":
            try:
                authenticate(request.headers.get("x-api-key"))
                size = request.headers.get("content-length", "")
                if not size.isdecimal():
                    raise HTTPException(411, "Send a PDF with Content-Length.")
                if int(size) > MAX_UPLOAD_SIZE + 65536:
                    raise HTTPException(
                        413, "PDF file is too large. Maximum size is 10 MB."
                    )
            except HTTPException as exc:
                return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
            "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
            "img-src 'self' data: https://fastapi.tiangolo.com; connect-src 'self'; "
            "font-src 'self' https://cdn.jsdelivr.net; object-src 'none'; frame-ancestors 'none';"
        )
        response.headers["Cache-Control"] = "no-store"
        if request.url.path not in {"/docs", "/redoc", "/docs/oauth2-redirect"}:
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; "
                "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
            )
        return response


@asynccontextmanager
async def lifespan(app):
    init_db()
    app.state.chats = Conversations()
    yield


STATIC = Path(__file__).with_name("static")
app = FastAPI(
    lifespan=lifespan,
    title="Invoice Buddy",
    description="AI-powered invoice processing assistant",
    version="0.3.0",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-API-Key"],
)
app.add_middleware(SecurityHeadersMiddleware)


def authenticate(x_api_key: str | None = Header(default=None)):
    try:
        require_api_key(x_api_key)
    except RuntimeError as exc:
        raise HTTPException(
            status_code=500, detail="API authentication is not configured."
        ) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/", include_in_schema=False)
def dashboard_ui():
    return FileResponse(STATIC / "index.html")


def encode(value):
    return jsonable_encoder(value, custom_encoder={Decimal: str})


MAX_UPLOAD_SIZE = 10 * 1024 * 1024
MAX_PDF_PAGES = 100
DEFAULT_PAGE_SIZE = 50
MAX_PAGE_SIZE = 100


class QuestionRequest(BaseModel):
    remember: bool = False
    conversation_id: ConversationId | None = None
    model_config = ConfigDict(extra="forbid")
    year: int | None = Field(None, ge=1, le=9999)
    currency: str | None = Field(None, pattern="^[A-Z]{3}$")
    vendor: str | None = Field(None, min_length=1, max_length=255)
    question: str = Field(min_length=1, max_length=2000)


@app.get("/health")
def health():
    return {"status": "ok", "service": "invoice-buddy"}


@app.get("/dashboard")
def dashboard(
    _: None = Depends(authenticate),
    year: int | None = Query(None, ge=1, le=9999),
    currency: str | None = Query(None, pattern="^[A-Z]{3}$"),
    vendor: str | None = Query(None, max_length=255),
):
    with SessionLocal() as session:
        session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
        years = session.scalars(
            select(func.extract("year", InvoiceDB.invoice_date))
            .distinct()
            .order_by(func.extract("year", InvoiceDB.invoice_date).desc())
        ).all()
        currencies = session.scalars(
            select(InvoiceDB.currency).distinct().order_by(InvoiceDB.currency)
        ).all()
        groups = report(session, currency=currency, year=year, vendor=vendor)
        return encode(
            {
                "years": [int(y) for y in years],
                "currencies": currencies,
                "groups": groups,
            }
        )


@app.get("/invoices")
def get_invoices(
    _: None = Depends(authenticate),
    limit: int = Query(DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    offset: int = Query(0, ge=0),
    year: int | None = Query(None, ge=1, le=9999),
    currency: str | None = Query(None, pattern="^[A-Z]{3}$"),
    vendor: str | None = Query(None, max_length=255),
    q: str | None = Query(None, max_length=255),
    sort: str = Query("id", pattern="^(id|recent|highest|oldest)$"),
):
    order = {
        "id": InvoiceDB.id,
        "recent": InvoiceDB.invoice_date.desc(),
        "highest": InvoiceDB.total.desc(),
        "oldest": InvoiceDB.invoice_date,
    }
    criteria = filters(currency=currency, year=year, vendor=vendor, q=q)
    with SessionLocal() as session:
        count = session.scalar(select(func.count(InvoiceDB.id)).where(*criteria))
        invoices = session.scalars(
            select(InvoiceDB)
            .where(*criteria)
            .order_by(order[sort], InvoiceDB.id.desc())
            .limit(limit)
            .offset(offset)
        )
        items = [record(inv) for inv in invoices]
        return encode(
            {
                "items": items,
                "count": len(items),
                "total_count": count,
                "limit": limit,
                "offset": offset,
            }
        )


@app.get("/invoices/{invoice_id:int}")
def invoice_details(invoice_id: int, _: None = Depends(authenticate)):
    with SessionLocal() as session:
        invoice = session.get(InvoiceDB, invoice_id)
        if not invoice:
            raise HTTPException(404, "Invoice not found.")
        chunks = session.execute(
            select(InvoiceChunk.page, InvoiceChunk.content)
            .where(InvoiceChunk.invoice_id == invoice_id)
            .order_by(InvoiceChunk.chunk_index)
        )
        return {
            **invoice_from_db(invoice).model_dump(mode="json"),
            "chunks": [{"page": page, "content": content} for page, content in chunks],
        }


@app.post("/ask/forget", status_code=204)
def forget_chat(request: Forget, _: None = Depends(authenticate)):
    app.state.chats.forget(request.conversation_id)


@app.post("/ask")
def ask_invoice_buddy(request: QuestionRequest, _: None = Depends(authenticate)):
    try:
        question = validate_question(request.question)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    filters = request.model_dump(
        exclude={"question", "conversation_id", "remember"}, exclude_none=True
    )
    chats = app.state.chats
    chat = chats.read(request.conversation_id, tuple(sorted(filters.items())))
    with SessionLocal() as session:
        try:
            response = answer_question(session, question, chat=chat, **filters)
        except ProviderError as exc:
            raise HTTPException(503, str(exc)) from exc
        if request.remember or chat.key:
            response["conversation_id"] = (
                chats.save(chat, question, response["answer"])
                if response.get("provider")
                else chat.key
            )
        return encode({"question": question, **response})


@app.post("/monitor")
def monitor(_: None = Depends(authenticate)):
    with SessionLocal() as session:
        return monitor_invoices(session)


@app.get("/anomalies")
def get_anomalies(_: None = Depends(authenticate)):
    from invoice_buddy.anomaly_repository import list_unresolved_anomalies

    with SessionLocal() as session:
        anomalies = list_unresolved_anomalies(session)
        return [
            {
                "id": anomaly.id,
                "invoice_id": anomaly.invoice_id,
                "anomaly_type": anomaly.anomaly_type,
                "severity": anomaly.severity,
                "message": anomaly.message,
                "detected_at": anomaly.detected_at.isoformat(),
                "resolved": anomaly.resolved,
            }
            for anomaly in anomalies
        ]


@app.post("/invoices/upload")
def upload_invoice(file: UploadFile, _: None = Depends(authenticate)):
    """Upload a bounded PDF, validate its structure, then import its invoice data."""
    try:
        filename = validate_filename(file.filename or "")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if Path(filename).suffix.lower() != ".pdf":
        raise HTTPException(status_code=400, detail="Only PDF files are supported.")

    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as temporary_file:
            temporary_path = Path(temporary_file.name)
            total_size = 0
            while True:
                chunk = file.file.read(1024 * 1024)
                if not chunk:
                    break
                total_size += len(chunk)
                if total_size > MAX_UPLOAD_SIZE:
                    raise HTTPException(
                        status_code=413,
                        detail="PDF file is too large. Maximum size is 10 MB.",
                    )
                temporary_file.write(chunk)

        # A filename and content-type are client-controlled; inspect the actual file.
        with temporary_path.open("rb") as uploaded:
            if uploaded.read(5) != b"%PDF-":
                raise HTTPException(
                    status_code=400, detail="Uploaded content is not a PDF."
                )

        try:
            with pdf_lock, fitz.open(temporary_path) as document:
                if document.page_count < 1:
                    raise HTTPException(
                        status_code=400, detail="PDF contains no pages."
                    )
                if document.page_count > MAX_PDF_PAGES:
                    raise HTTPException(
                        status_code=413,
                        detail=f"PDF exceeds the {MAX_PDF_PAGES}-page limit.",
                    )
        except HTTPException:
            raise
        except (fitz.FileDataError, RuntimeError, ValueError) as exc:
            raise HTTPException(
                status_code=400, detail="PDF is invalid or unreadable."
            ) from exc

        from invoice_buddy.pdf_import_service import import_invoice_from_pdf

        with SessionLocal() as session:
            try:
                invoice = import_invoice_from_pdf(session, temporary_path)
            except ProviderError as exc:
                raise HTTPException(503, str(exc)) from exc
            except DuplicateInvoice as exc:
                raise HTTPException(409, str(exc)) from exc
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

        return {
            "status": "imported",
            "filename": filename,
            "invoice": {
                "invoice_number": invoice.invoice_number,
                "vendor": invoice.vendor,
                "invoice_date": invoice.invoice_date.isoformat(),
                "due_date": invoice.due_date.isoformat() if invoice.due_date else None,
                "currency": invoice.currency,
                "subtotal": str(invoice.subtotal),
                "tax": str(invoice.tax),
                "total": str(invoice.total),
                "line_items": [
                    {
                        "description": item.description,
                        "quantity": str(item.quantity),
                        "unit_price": str(item.unit_price),
                        "amount": str(item.amount),
                    }
                    for item in invoice.line_items
                ],
            },
        }
    finally:
        file.file.close()
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
