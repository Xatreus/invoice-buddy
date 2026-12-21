from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pymupdf
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from invoice_buddy import providers, security
from invoice_buddy.api import app
from invoice_buddy.db_models import InvoiceChunk, InvoiceDB
from invoice_buddy.rag import search_invoice_text


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(security, "API_KEY", "test-workspace")
    with TestClient(app, headers={"X-API-Key": "test-workspace"}) as client:
        yield client


def pdf(
    number,
    *,
    date="2026-01-01",
    total="10.00",
    vendor="Paper Mill",
    currency="USD",
    note="",
):
    with pymupdf.open() as doc:
        doc.new_page().insert_text(
            (72, 72),
            f"Invoice Number: {number}\nVendor: {vendor}\nInvoice Date: {date}\n"
            f"Due Date: 2027-01-01\nCurrency: {currency}\nSubtotal: {total}\nTax: 0.00\n"
            f"Total: {total}\nItem: Paper\nQuantity: 1\nUnit Price: {total}\nAmount: {total}",
        )
        if note:
            doc.new_page().insert_text((72, 72), note)
        return doc.tobytes()


def send(client, content):
    return client.post(
        "/invoices/upload", files={"file": ("sample.pdf", content, "application/pdf")}
    )


def test_reporting_and_scope(client, monkeypatch):
    for month, amount in [(10, "11.50"), (11, "15.00"), (12, "23.50")]:
        assert send(
            client, pdf(f"A-{month}", date=f"2026-{month}-01", total=amount)
        ).is_success
    assert send(client, pdf("A-12", vendor="Other", currency="GBP")).is_success
    assert send(client, pdf("A-12", vendor="paper mill")).status_code == 409
    assert send(client, pdf("A-01", date="2025-12-31", total="100")).is_success
    data = client.get("/dashboard?currency=USD&year=2026").json()
    assert data["years"] == [2026, 2025]
    assert data["currencies"] == ["GBP", "USD"]
    (group,) = data["groups"]
    assert group["yearly"] == {"2026": "50.00"}
    assert group["count"] == 3
    assert group["largest"]["invoice_number"] == "A-12"
    assert group["forecast"]["period"] == "2027-01"
    assert group["forecast"]["estimate"] == "16.67"
    page = client.get(
        "/invoices?currency=USD&year=2026&q=mill&limit=1&sort=highest"
    ).json()
    assert page["total_count"] == 3
    assert page["items"][0]["total"] == "23.50"
    assert (
        client.get(f"/invoices/{group['largest']['id']}").json()["line_items"][0][
            "description"
        ]
        == "Paper"
    )

    def create(**kwargs):
        evidence = kwargs["messages"][1]["content"]
        assert "50.00" in evidence and "16.67" in evidence and "A-12" in evidence
        assert "GBP" not in evidence and "A-01" not in evidence
        return response("Recorded cost was USD 50.00.")

    mock_provider(monkeypatch, create)
    reply = client.post(
        "/ask", json={"question": "Yearly cost?", "year": 2026, "currency": "USD"}
    ).json()
    assert "50.00" in reply["answer"]
    assert reply["sources"][0]["page"] == 1
    assert reply["provider"] == "openrouter"


def mock_provider(monkeypatch, create):
    monkeypatch.setattr(
        providers.Provider,
        "client",
        lambda self: SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=create))
        ),
    )


def response(message):
    return SimpleNamespace(
        choices=[
            SimpleNamespace(message=SimpleNamespace(content=message, tool_calls=None))
        ]
    )


def test_fallback_for_chat_and_extraction(client, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-only")
    monkeypatch.setenv("EXTRACTION_PROVIDERS", "openrouter,groq")
    monkeypatch.setenv("CHAT_PROVIDERS", "openrouter,groq")
    models = []

    def create(**options):
        models.append(options["model"])
        if options["model"] == "openrouter/free":
            if "tools" in options:
                raise TimeoutError("private provider error")
            return response("invalid JSON")
        if "tools" in options:
            return response("Terms are Net 45 [B-42, p. 1].")
        return response(
            '{"invoice_number":"B-42","vendor":"Blue","invoice_date":"2026-01-01",'
            '"due_date":null,"currency":"USD","subtotal":"12","tax":"0","total":"12","line_items":[]}'
        )

    mock_provider(monkeypatch, create)
    with pymupdf.open() as doc:
        doc.new_page().insert_text((72, 72), "Blue B-42 2026-01-01 USD 12.00 Net 45")
        assert send(client, doc.tobytes()).is_success
    result = client.post("/ask", json={"question": "Terms for B-42?"}).json()
    assert result["provider"] == "groq" and "Net 45" in result["sources"][0]["excerpt"]
    assert models == ["openrouter/free", "openai/gpt-oss-120b"] * 2


def test_gaps_and_empty_state(client):
    assert client.get("/dashboard").json()["groups"] == []
    assert client.post("/ask", json={"question": "Spend?"}).json()["ledger"] == []
    for i in (1, 3):
        assert send(client, pdf(str(i), date=f"2026-0{i}-01")).is_success
    assert client.get("/dashboard").json()["groups"][0]["forecast"] is None


def test_new_endpoints_protected():
    with TestClient(app) as client:
        for path in ("/dashboard", "/invoices", "/invoices/1", "/anomalies"):
            assert client.get(path).status_code == 401


def test_500_pdf_workspace(client, db):
    # No remote inference, real PDFs, HTTP handlers, CPU MiniLM, pgvector and SQL.
    files = [
        pdf(
            f"REF-{i:04}",
            date=f"2026-{i % 12 + 1:02}-01",
            total=f"{i + 1}.00",
            vendor=f"Studio {i % 10}",
            note="Freight surcharge reference Zephyr" if i == 417 else "",
        )
        for i in range(500)
    ]
    with ThreadPoolExecutor(max_workers=3) as pool:
        statuses = list(pool.map(lambda item: send(client, item).status_code, files))
    assert statuses.count(200) == 500
    assert db.scalar(select(func.count(InvoiceDB.id))) == 500
    assert db.scalar(select(func.count(InvoiceChunk.id))) == 501
    summary = client.get("/dashboard").json()["groups"][0]
    assert summary["count"] == 500 and summary["yearly"]["2026"] == "125250.00"
    assert summary["largest"]["total"] == "500.00"
    assert len(summary["vendors"]) == 10
    assert client.get("/invoices?offset=490").json()["count"] == 10
    match = search_invoice_text("Zephyr freight surcharge", session=db)[0]["metadata"]
    assert match["invoice_number"] == "REF-0417" and match["page"] == 2
    assert send(client, files[0]).status_code == 409


def test_scoped_history_survives_failed_turn_and_provider_change(client, monkeypatch):
    assert send(client, pdf("A-44")).is_success
    calls = []

    def create(**options):
        import json

        context = json.loads(options["messages"][1]["content"])
        calls.append(context)
        if len(calls) in (2, 3):
            raise TimeoutError("private upstream exception")
        return response("The vendor is Paper Mill.")

    mock_provider(monkeypatch, create)
    question = {"question": "Who billed us?", "currency": "USD", "remember": True}
    key = client.post("/ask", json=question).json()["conversation_id"]
    assert key and "history" not in calls[0]
    follow = question | {"conversation_id": key, "question": "How much did they bill?"}
    assert client.post("/ask", json=follow | {"currency": "GBP"}).status_code == 409
    assert client.post("/ask", json=follow | {"year": 2025}).status_code == 409
    assert client.post("/ask", json=follow | {"vendor": "Other"}).status_code == 409
    assert client.post("/ask", json=follow).status_code == 503
    monkeypatch.setenv("GROQ_API_KEY", "test-only")
    monkeypatch.setenv("CHAT_PROVIDERS", "openrouter,groq")
    result = client.post("/ask", json=follow).json()
    assert result["provider"] == "groq" and result["conversation_id"] == key
    assert calls[1] == calls[2] == calls[3]
    assert calls[3]["history"] == [
        {"question": "Who billed us?", "answer": "The vendor is Paper Mill."}
    ]
    assert calls[3]["filters"] == {"currency": "USD"}
    assert client.post("/ask/forget", json={"conversation_id": key}).status_code == 204
    assert client.post("/ask", json=follow).status_code == 409
